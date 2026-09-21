"""Press Machine Board — live machine status cards from work_order_entry + PMS_unplanneddowntime."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required
from core.views.pressmachine.wo_utils import (
    WO_COL,
    calendar_today,
    event_matches_dashboard,
    get_ms_stroke_map,
    get_shift_options,
    num,
    parse_event_ts,
    production_event_key,
    shift_window,
    to_seconds,
    wo_calendar_day_match,
)

IST = timezone(timedelta(hours=5, minutes=30))
DT_COL = "PMS_unplanneddowntime"
QUERY_MAX_TIME_MS = 25000
STALE_MINUTES = 30


def _parse_machine(value: str | None) -> str:
    raw = str(value or "").strip()
    if raw.lower() in ("", "all", "none", "-"):
        return ""
    return raw


def _load_unplanned_mins(db, date_str: str, machine: str = "") -> dict[str, float]:
    """Sum PMS_unplanneddowntime minutes; key by process_name / machine_name / machine_id."""
    by_key: dict[str, float] = defaultdict(float)
    query: dict[str, Any] = {"date": date_str}
    if machine:
        query["$or"] = [
            {"process_name": machine},
            {"machine_name": machine},
            {"machine_id": machine},
        ]
    for doc in db[DT_COL].find(query).max_time_ms(QUERY_MAX_TIME_MS):
        mins = 0.0
        for item in doc.get("unplanned_downtime") or []:
            mins += num(item.get("minutes"))
        if mins <= 0:
            continue
        keys = {
            str(doc.get("process_name") or "").strip(),
            str(doc.get("machine_name") or "").strip(),
            str(doc.get("machine_id") or "").strip(),
        }
        keys.discard("")
        for key in keys:
            by_key[key] += mins
    return by_key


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


def build_payload(
    db,
    selected: date,
    machine: str = "",
    *,
    plant_code: str = "",
    shift: str = "ALL",
) -> dict[str, Any]:
    """Build board JSON: all machines from work_order_entry, with today's WO data merged in."""
    now = datetime.now(IST)
    start, end = shift_window(selected, shift, plant_code=plant_code)
    match: dict[str, Any] = wo_calendar_day_match(selected)
    if machine:
        match = {
            "$and": [
                match,
                {
                    "$or": [
                        {"machine_name": machine},
                        {"machine_id": machine},
                    ]
                },
            ]
        }

    # Step 1 — master machine list (unique machine_name in work_order_entry)
    machine_names: list[str] = []
    seen: set[str] = set()
    for row in db[WO_COL].aggregate(
        [
            {
                "$match": {
                    "machine_name": {"$exists": True, "$nin": [None, "", "-", "None"]}
                }
            },
            {"$group": {"_id": "$machine_name"}},
            {"$sort": {"_id": 1}},
        ],
        allowDiskUse=True,
    ):
        name = str(row.get("_id") or "").strip()
        if name and name not in seen:
            seen.add(name)
            machine_names.append(name)

    # Step 2 — today's data: calendar fetch → shift filter → unique event → machine totals
    day_data: dict[str, dict] = {}
    raw_rows = list(
        db[WO_COL]
        .find(
            match,
            {
                "machine_id": 1,
                "machine_name": 1,
                "operator_id": 1,
                "operator_name": 1,
                "employee_name": 1,
                "work_order": 1,
                "work_type": 1,
                "stroke_count": 1,
                "work_order_count": 1,
                "planned_qty": 1,
                "target_qty": 1,
                "shift_target": 1,
                "shift_qty": 1,
                "running_duration": 1,
                "idle_duration": 1,
                "downtime_duration": 1,
                "timestamp": 1,
                "work_start_time": 1,
                "work_end_time": 1,
                "reference_id": 1,
                "reference": 1,
            },
        )
        .max_time_ms(QUERY_MAX_TIME_MS)
    )
    raw_rows = [
        row
        for row in raw_rows
        if event_matches_dashboard(
            row.get("timestamp") or row.get("work_start_time"),
            selected,
            start,
            end,
            shift,
        )
    ]
    latest_by_event: dict[Any, dict] = {}
    for row in raw_rows:
        key = production_event_key(row)
        prev = latest_by_event.get(key)
        ts = parse_event_ts(row.get("timestamp") or row.get("work_start_time"))
        prev_ts = (
            parse_event_ts(prev.get("timestamp") or prev.get("work_start_time"))
            if prev
            else None
        )
        if prev is None or (ts or datetime.min) >= (prev_ts or datetime.min):
            latest_by_event[key] = row

    for row in latest_by_event.values():
        name = str(row.get("machine_name") or "").strip()
        if not name:
            continue
        bucket = day_data.setdefault(
            name,
            {
                "doc": row,
                "stroke_sum": 0,
                "prod_sum": 0,
                "run_sum": 0.0,
                "idle_sum": 0.0,
                "down_sum": 0.0,
            },
        )
        bucket["doc"] = row
        bucket["stroke_sum"] += int(num(row.get("stroke_count")))
        bucket["prod_sum"] += int(num(row.get("work_order_count")))
        bucket["run_sum"] += to_seconds(row.get("running_duration"))
        bucket["idle_sum"] += to_seconds(row.get("idle_duration"))
        bucket["down_sum"] += to_seconds(row.get("downtime_duration"))
        if name not in seen:
            seen.add(name)
            machine_names.append(name)

    machine_names.sort(key=str.lower)
    machine_options = machine_names[:]
    if machine:
        machine_names = [n for n in machine_names if n == machine]

    # Stroke counts from machine_status collection (per unique machine)
    ms_strokes = get_ms_stroke_map(db, start, end, machine)

    # Step 3 — unplanned downtime from PMS_unplanneddowntime (minutes → seconds)
    date_str = selected.strftime("%Y-%m-%d")
    unplanned_mins = _load_unplanned_mins(db, date_str, machine)

    # Step 4 — one card per machine (zeros / Offline when no data for selected date)
    machines: list[dict[str, Any]] = []
    counts = {"Interlock": 0, "Running": 0, "Idle": 0, "Offline": 0}
    summary: dict[str, list] = {k: [] for k in counts}

    for name in machine_names:
        row = day_data.get(name)
        doc = (row or {}).get("doc") or {}

        run_s = to_seconds((row or {}).get("run_sum") or doc.get("running_duration"))
        idle_s = to_seconds((row or {}).get("idle_sum") or doc.get("idle_duration"))
        mid = str(doc.get("machine_id") or "").strip()
        pms_mins = unplanned_mins.get(name, 0.0)
        if pms_mins <= 0 and mid:
            pms_mins = unplanned_mins.get(mid, 0.0)
        if pms_mins > 0:
            down_s = pms_mins * 60.0
        else:
            down_s = to_seconds(
                (row or {}).get("down_sum") or doc.get("downtime_duration")
            )
        strokes = ms_strokes.get(name, int(num((row or {}).get("stroke_sum"))))
        production = int(num((row or {}).get("prod_sum")))
        planned = int(num(doc.get("planned_qty") or doc.get("target_qty")))
        shift_target = int(num(doc.get("shift_target") or planned))
        shift_qty = int(num(doc.get("shift_qty") or production))

        status_doc = {
            **doc,
            "running_duration": run_s,
            "idle_duration": idle_s,
            "downtime_duration": down_s,
        }
        status = infer_status(status_doc if doc else None, now)
        counts[status] += 1

        operator_id = str(doc.get("operator_id") or "—").strip() or "—"
        op_name = str(
            doc.get("operator_name") or doc.get("employee_name") or ""
        ).strip()
        if operator_id != "—" and op_name:
            operator_line = f"{operator_id} ({op_name})"
        elif operator_id != "—":
            operator_line = operator_id
        else:
            operator_line = op_name or "—"

        part_no = str(
            doc.get("part_number")
            or doc.get("part_no")
            or doc.get("process_name")
            or "—"
        ).strip()
        work_order = str(doc.get("work_order") or "—").strip() or "—"

        offline_slice = 0.0
        if status == "Offline" and (run_s + idle_s + down_s) <= 0:
            offline_slice = 1.0

        last_ts = doc.get("timestamp") or doc.get("work_start_time")
        card = {
            "machine_name": name,
            "status": status,
            "interlock_duration": fmt_clock(down_s) if status == "Interlock" else "",
            "operator_line": operator_line,
            "part_number": part_no,
            "work_order": work_order,
            "total_qty": production,
            "total_target": planned,
            "shift_qty": shift_qty,
            "shift_target": shift_target,
            "work_duration": fmt_ts(last_ts),
            "last_seen": fmt_ts(last_ts) if status == "Offline" else "",
            "running": fmt_clock(run_s),
            "idle": fmt_clock(idle_s),
            "downtime": fmt_clock(down_s),
            "connected": status != "Offline",
            "donut": {
                "running": round(run_s / 60.0, 1),
                "idle": round(idle_s / 60.0, 1),
                "interlock": round(down_s / 60.0, 1),
                "offline": offline_slice,
            },
        }
        machines.append(card)

        shift_label = f"{shift_qty}/{shift_target}" if shift_target else str(shift_qty)
        summary[status].append(
            {
                "machine_name": name,
                "part_number": part_no,
                "shift_qty": shift_label,
            }
        )

    return {
        "date": selected.strftime("%d-%m-%Y"),
        "iso_date": selected.strftime("%Y-%m-%d"),
        "group_name": "Default",
        "counts": counts,
        "summary": summary,
        "machines": machines,
        "machine_options": machine_options,
        "selected_machine": machine,
        "total": len(machines),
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
def machine_board_api(request):
    """API endpoint for machine board data."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    raw_date = request.GET.get("date")
    if raw_date:
        try:
            selected = datetime.strptime(str(raw_date).strip()[:10], "%Y-%m-%d").date()
        except ValueError:
            selected = calendar_today()
    else:
        selected = calendar_today()

    machine = _parse_machine(request.GET.get("machine"))
    shift = (request.GET.get("shift") or "ALL").strip()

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
        return JsonResponse({"error": str(exc)}, status=500)
