"""Press Machine Board — date-scoped machine status cards."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required
from core.views.pressmachine.wo_utils import (
    calendar_today,
    get_shift_options,
    mongo_field_bounds,
    num,
    shift_window,
    to_seconds,
)

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))
QUERY_MAX_TIME_MS = 25000
STALE_MINUTES = 30


def _parse_machine(value: str | None) -> str:
    raw = str(value or "").strip()
    if raw.lower() in ("", "all", "none", "-"):
        return ""
    return raw


def _parse_selected_date(value: str | None) -> date:
    if not value:
        return calendar_today()
    text = str(value).strip()
    for date_format in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text[:10], date_format).date()
        except ValueError:
            continue
    return calendar_today()


def fmt_clock(secs: float) -> str:
    """Format seconds as HH:MM."""
    total = max(0, int(round(secs or 0)))
    hours, rem = divmod(total, 3600)
    mins, _ = divmod(rem, 60)
    return f"{hours:02d}:{mins:02d}"


def fmt_ts(value: Any) -> str:
    """Format datetime as DD-MM-YY HH:MM:SS."""
    if not value:
        return "—"
    if isinstance(value, datetime):
        dt = (
            value.replace(tzinfo=IST) if value.tzinfo is None else value.astimezone(IST)
        )
        return dt.strftime("%d-%m-%y %H:%M:%S")
    return str(value)[:19]


def _load_known_machine_names(db) -> list[str]:
    """Load configured dashboard machine names from the machine master."""
    names = db["machine_status"].distinct("machine_name")

    return sorted(
        {
            str(name).strip()
            for name in names
            if name and str(name).strip() not in ("-", "None")
        },
        key=str.lower,
    )


def infer_status(doc: dict | None, now: datetime) -> str:
    """Map a work-order row to Interlock / Running / Idle / Offline."""
    if not doc:
        return "Offline"

    work_type = str(doc.get("work_type") or "").lower()
    end = doc.get("work_end_time")
    run_s = to_seconds(doc.get("running_duration"))
    idle_s = to_seconds(doc.get("idle_duration"))
    down_s = to_seconds(doc.get("downtime_duration"))
    ts = doc.get("timestamp") or doc.get("work_start_time")

    if isinstance(ts, datetime):
        ts_ist = ts.replace(tzinfo=IST) if ts.tzinfo is None else ts.astimezone(IST)
        if (now - ts_ist).total_seconds() / 60.0 > STALE_MINUTES and end not in (
            None,
            "",
            False,
        ):
            return "Offline"

    if "interlock" in work_type or "stop" in work_type:
        return "Interlock"
    if down_s > 0 and down_s >= idle_s and down_s >= run_s:
        return "Interlock"

    open_order = end in (None, "", False)

    if not open_order and isinstance(ts, datetime):
        ts_ist = ts.replace(tzinfo=IST) if ts.tzinfo is None else ts.astimezone(IST)
        if (now - ts_ist).total_seconds() / 60.0 > STALE_MINUTES:
            return "Offline"

    if open_order:
        if idle_s > 0 and idle_s >= run_s:
            return "Idle"
        if run_s > 0:
            return "Running"
        return "Idle"
    if run_s > idle_s and run_s > down_s:
        return "Running"
    if idle_s > 0:
        return "Idle"
    return "Offline"


def _load_machine_status(
    db,
    machine: str = "",
    selected_date: date | None = None,
    *,
    shift: str = "ALL",
    plant_code: str = "",
    known_machine_names: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Overlay selected-date status records on the configured machine list."""
    if known_machine_names is None:
        known_machine_names = _load_known_machine_names(db)
    dashboard_names = known_machine_names
    if machine:
        dashboard_names = [name for name in known_machine_names if name == machine]

    match: dict[str, Any] = {"machine_name": {"$in": dashboard_names}}

    range_start = range_end = None
    if selected_date is not None:
        range_start, range_end = shift_window(
            selected_date, shift, plant_code=plant_code
        )
        match = {
            "$and": [
                match,
                mongo_field_bounds(range_start, range_end, "start_time"),
            ]
        }

    selected_label = selected_date.isoformat() if selected_date else None
    print("[MACHINE DEBUG] selected_date =", selected_label)
    print("[MACHINE DEBUG] range_start =", range_start)
    print("[MACHINE DEBUG] range_end =", range_end)
    print("[MACHINE DEBUG] machine_status query =", match)

    records_by_machine: dict[str, list[dict]] = defaultdict(list)
    records = list(
        db["machine_status"].aggregate(
            [
                {"$match": match},
                {"$sort": {"machine_name": 1, "start_time": 1, "end_time": 1}},
            ],
            allowDiskUse=True,
            maxTimeMS=QUERY_MAX_TIME_MS,
        )
    )
    print("[MACHINE DEBUG] machine_status count =", len(records))
    print(
        "[MACHINE DEBUG] machine_names =",
        sorted({doc.get("machine_name") for doc in records if doc.get("machine_name")}),
    )
    for record in records:
        machine_name = str(record.get("machine_name") or "").strip()
        if machine_name:
            records_by_machine[machine_name].append(record)

    statuses: dict[str, dict[str, Any]] = {}
    for machine_name, records in records_by_machine.items():
        status = "OFFLINE"
        zero_since = None
        zero_records = 0
        latest = None

        for record in records:
            latest = record
            stroke_count = num(record.get("stroke_count"))
            start_time = record.get("start_time")
            end_time = record.get("end_time")

            if stroke_count > 0:
                status = "RUNNING"
                zero_since = None
                zero_records = 0
            elif stroke_count == 0:
                status = "IDLE"
                if zero_since is None:
                    zero_since = (
                        start_time
                        if isinstance(start_time, datetime)
                        else end_time if isinstance(end_time, datetime) else None
                    )
                    zero_records = 1
                else:
                    zero_records += 1

                zero_end = (
                    end_time
                    if isinstance(end_time, datetime)
                    else start_time if isinstance(start_time, datetime) else None
                )
                if (
                    zero_records > 1
                    and isinstance(zero_since, datetime)
                    and isinstance(zero_end, datetime)
                    and (zero_end - zero_since).total_seconds() > 120.0
                ):
                    status = "INTERLOCK"

        latest_start = latest.get("start_time") if latest else None
        latest_end = latest.get("end_time") if latest else None
        duration = 0.0
        if isinstance(latest_start, datetime) and isinstance(latest_end, datetime):
            duration = max(0.0, (latest_end - latest_start).total_seconds())

        statuses[machine_name] = {
            "machine_name": machine_name,
            "stroke_count": int(num(latest.get("stroke_count"))) if latest else 0,
            "start_time": latest_start,
            "end_time": latest_end,
            "duration_seconds": round(duration, 2),
            "machine_status": status,
        }

    for machine_name in dashboard_names:
        statuses.setdefault(
            machine_name,
            {
                "machine_name": machine_name,
                "stroke_count": 0,
                "start_time": None,
                "end_time": None,
                "duration_seconds": 0.0,
                "machine_status": "OFFLINE",
            },
        )
    return statuses


def build_payload(
    db,
    selected: date,
    machine: str = "",
    *,
    plant_code: str = "",
    shift: str = "ALL",
) -> dict[str, Any]:
    """Build the dashboard exclusively from date-scoped machine_status records."""
    machine_options = _load_known_machine_names(db)
    statuses = _load_machine_status(
        db,
        machine,
        selected,
        shift=shift,
        plant_code=plant_code,
        known_machine_names=machine_options,
    )
    machines: list[dict[str, Any]] = []
    counts = {"Interlock": 0, "Running": 0, "Idle": 0, "Offline": 0}
    summary: dict[str, list] = {key: [] for key in counts}

    for name in machine_options:
        status = statuses[name]
        status_name = status["machine_status"].title()
        counts[status_name] += 1
        summary[status_name].append({"machine_name": name})
        duration = status["duration_seconds"]
        run_s = duration if status_name == "Running" else 0
        idle_s = duration if status_name == "Idle" else 0
        down_s = duration if status_name == "Interlock" else 0
        machines.append(
            {
                "machine_name": name,
                "machine_status": status["machine_status"],
                "stroke_count": status["stroke_count"],
                "operator_line": "—",
                "part_number": "—",
                "work_order": "—",
                "total_qty": 0,
                "total_target": 0,
                "shift_qty": 0,
                "shift_target": 0,
                "work_duration": fmt_ts(status["end_time"] or status["start_time"]),
                "running": fmt_clock(run_s),
                "idle": fmt_clock(idle_s),
                "downtime": fmt_clock(down_s),
                "donut": {
                    "running": round(run_s / 60.0, 1),
                    "idle": round(idle_s / 60.0, 1),
                    "interlock": round(down_s / 60.0, 1),
                },
            }
        )

    return {
        "date": selected.strftime("%d-%m-%Y"),
        "iso_date": selected.strftime("%Y-%m-%d"),
        "group_name": "Default",
        "machines": machines,
        "machine_options": machine_options,
        "selected_machine": machine,
        "total": len(machines),
        "counts": counts,
        "summary": summary,
    }


@mongo_login_required
def machine_board_page(request):
    """Render the machine board page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    selected = calendar_today()
    return render(
        request,
        "pressmachine/machine_board.html",
        {
            "default_date": selected.strftime("%Y-%m-%d"),
            "display_date": selected.strftime("%d-%m-%Y"),
            "plant_code": plant_code,
            "shift_options": get_shift_options(plant_code),
        },
    )


@mongo_login_required
@require_GET
def machine_status_api(request):
    """Compact machine status from the machine_status collection."""
    plant_code = request.session.get("plant_code")

    if not plant_code:
        logger.debug("machine_status_api rejected: missing plant_code")
        return JsonResponse({"error": "Session expired"}, status=401)

    machine = _parse_machine(request.GET.get("machine"))
    selected = _parse_selected_date(request.GET.get("date"))
    shift = (request.GET.get("shift") or "ALL").strip()

    db = get_db_connection_machine(plant_code)
    if db is None:
        return JsonResponse({"error": "db unavailable"}, status=500)

    machines = []
    counts = {"Interlock": 0, "Running": 0, "Idle": 0, "Offline": 0}
    summary: dict[str, list] = {key: [] for key in counts}
    known_machine_names = _load_known_machine_names(db)
    statuses = _load_machine_status(
        db,
        machine,
        selected,
        shift=shift,
        plant_code=plant_code,
        known_machine_names=known_machine_names,
    )
    for status in statuses.values():
        status_name = status["machine_status"].title()
        counts[status_name] += 1
        summary[status_name].append({"machine_name": status["machine_name"]})
        machines.append(
            {
                **status,
                "start_time": (
                    status["start_time"].strftime("%Y-%m-%dT%H:%M:%S")
                    if isinstance(status["start_time"], datetime)
                    else ""
                ),
                "end_time": (
                    status["end_time"].strftime("%Y-%m-%dT%H:%M:%S")
                    if isinstance(status["end_time"], datetime)
                    else ""
                ),
            }
        )

    return JsonResponse(
        {
            "date": selected.isoformat(),
            "machines": machines,
            "counts": counts,
            "summary": summary,
        }
    )


@mongo_login_required
@require_GET
def machine_board_api(request):
    """API endpoint for machine board data."""
    plant_code = request.session.get("plant_code")
    raw_date = request.GET.get("date")
    machine = _parse_machine(request.GET.get("machine"))
    shift = (request.GET.get("shift") or "ALL").strip()

    if not plant_code:

        return JsonResponse({"error": "Session expired"}, status=401)

    selected = _parse_selected_date(raw_date)

    try:
        db = get_db_connection_machine(plant_code)
        payload = build_payload(
            db, selected, machine, plant_code=plant_code, shift=shift
        )
        payload["plant_code"] = plant_code
        payload["selected_shift"] = shift
        payload["shift_options"] = get_shift_options(plant_code)

        return JsonResponse(payload)
    except Exception as exc:
        logger.debug("machine_board_api error: %s", exc)
        return JsonResponse({"error": str(exc)}, status=500)
