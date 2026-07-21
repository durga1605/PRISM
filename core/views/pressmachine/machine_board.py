"""Press Machine Board — live machine status cards from work_order_entry."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required
from core.views.pressmachine.wo_utils import (WO_COL, naive_bounds, num,
                                              production_day, shift_window,
                                              to_seconds, wo_time_match)

IST = timezone(timedelta(hours=5, minutes=30))
QUERY_MAX_TIME_MS = 25000
STALE_MINUTES = 30


def _parse_date(value: str | None) -> date:
    if value:
        try:
            return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
        except ValueError:
            pass
    return production_day()


def _fmt_clock(secs: float) -> str:
    total = max(0, int(round(secs or 0)))
    hours, rem = divmod(total, 3600)
    mins, _ = divmod(rem, 60)
    return f"{hours:02d}:{mins:02d}"


def _fmt_ts(value: Any) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        else:
            dt = dt.astimezone(IST)
        return dt.strftime("%d-%m-%Y %H:%M:%S")
    return str(value)[:19]


def _machine_label(doc: dict[str, Any]) -> str:
    return str(doc.get("machine_name") or doc.get("machine_id") or "").strip() or "—"


def _infer_board_status(doc: dict[str, Any], now: datetime) -> str:
    """Map WO row → Interlock / Running / Idle / Offline."""
    work_type = str(doc.get("work_type") or "").lower()
    end = doc.get("work_end_time")
    run_s = to_seconds(doc.get("running_duration"))
    idle_s = to_seconds(doc.get("idle_duration"))
    down_s = to_seconds(doc.get("downtime_duration"))

    ts = doc.get("timestamp") or doc.get("work_start_time")
    if isinstance(ts, datetime):
        ts_cmp = ts.replace(tzinfo=IST) if ts.tzinfo is None else ts.astimezone(IST)
        age_min = (now - ts_cmp).total_seconds() / 60.0
        if age_min > STALE_MINUTES and end not in (None, "", False):
            return "Offline"

    if "interlock" in work_type or "stop" in work_type:
        return "Interlock"

    open_order = end in (None, "", False)
    if not open_order:
        # Closed order today still counts Offline unless recent
        if isinstance(ts, datetime):
            ts_cmp = ts.replace(tzinfo=IST) if ts.tzinfo is None else ts.astimezone(IST)
            if (now - ts_cmp).total_seconds() / 60.0 > STALE_MINUTES:
                return "Offline"

    if down_s > 0 and down_s >= idle_s and down_s >= run_s:
        return "Interlock"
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


def _status_duration_secs(doc: dict[str, Any], status: str) -> float:
    if status == "Running":
        return to_seconds(doc.get("running_duration"))
    if status == "Idle":
        return to_seconds(doc.get("idle_duration"))
    if status == "Interlock":
        return to_seconds(doc.get("downtime_duration"))
    return 0.0


def _build_payload(db, selected: date) -> dict[str, Any]:
    start, end = shift_window(selected, "ALL")
    start_n, end_n = naive_bounds(start, end)
    match = wo_time_match(start_n, end_n)
    now = datetime.now(IST)

    # Latest row per machine
    pipeline = [
        {"$match": match},
        {"$sort": {"timestamp": -1, "work_start_time": -1}},
        {
            "$group": {
                "_id": {"$ifNull": ["$machine_id", "$machine_name"]},
                "doc": {"$first": "$$ROOT"},
                "stroke_sum": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "run_sum": {"$sum": {"$ifNull": ["$running_duration", 0]}},
                "idle_sum": {"$sum": {"$ifNull": ["$idle_duration", 0]}},
                "down_sum": {"$sum": {"$ifNull": ["$downtime_duration", 0]}},
            }
        },
        {"$sort": {"_id": 1}},
    ]
    grouped = list(
        db[WO_COL].aggregate(pipeline, allowDiskUse=True, maxTimeMS=QUERY_MAX_TIME_MS)
    )

    machines = []
    counts = {"Interlock": 0, "Running": 0, "Idle": 0, "Offline": 0}
    summary_chips: dict[str, list[dict[str, Any]]] = {
        "Interlock": [],
        "Running": [],
        "Idle": [],
        "Offline": [],
    }

    for row in grouped:
        mid = str(row.get("_id") or "").strip()
        if not mid:
            continue
        doc = row.get("doc") or {}
        label = _machine_label(doc) if doc else mid
        status = _infer_board_status(doc, now)
        counts[status] = counts.get(status, 0) + 1

        run_s = to_seconds(row.get("run_sum") or doc.get("running_duration"))
        idle_s = to_seconds(row.get("idle_sum") or doc.get("idle_duration"))
        down_s = to_seconds(row.get("down_sum") or doc.get("downtime_duration"))
        # Offline slice for donut: remainder of shift window not tracked → use 0 unless all zero
        offline_s = 0.0
        if status == "Offline" and (run_s + idle_s + down_s) <= 0:
            offline_s = 60.0

        strokes = int(num(row.get("stroke_sum")))
        planned = int(num(doc.get("planned_qty") or doc.get("target_qty") or 0))
        shift_qty = int(num(doc.get("shift_qty") or strokes))
        shift_target = int(num(doc.get("shift_target") or planned or 0))
        operator_id = str(doc.get("operator_id") or "—").strip() or "—"
        operator_name = str(
            doc.get("operator_name") or doc.get("employee_name") or operator_id
        ).strip()
        part_no = str(
            doc.get("part_number")
            or doc.get("part_no")
            or doc.get("process_name")
            or "—"
        ).strip()
        work_order = str(doc.get("work_order") or "—").strip() or "—"
        status_dur = _status_duration_secs(
            {
                "running_duration": run_s,
                "idle_duration": idle_s,
                "downtime_duration": down_s,
            },
            status,
        )

        card = {
            "machine_id": mid,
            "machine_name": label,
            "status": status,
            "status_duration": _fmt_clock(status_dur),
            "operator_id": operator_id,
            "operator_name": operator_name,
            "part_number": part_no,
            "work_order": work_order,
            "total_qty": strokes,
            "total_target": planned,
            "shift_qty": shift_qty,
            "shift_target": shift_target,
            "timestamp": _fmt_ts(doc.get("timestamp") or doc.get("work_start_time")),
            "running": _fmt_clock(run_s),
            "idle": _fmt_clock(idle_s),
            "downtime": _fmt_clock(down_s),
            "connected": status != "Offline",
            "donut": {
                "running": round(run_s / 60.0, 1),
                "idle": round(idle_s / 60.0, 1),
                "interlock": round(down_s / 60.0, 1),
                "offline": round(offline_s / 60.0, 1),
            },
        }
        machines.append(card)
        summary_chips[status].append(
            {
                "machine_name": label,
                "part_number": part_no,
                "shift_qty": (
                    f"{shift_qty}/{shift_target}" if shift_target else str(shift_qty)
                ),
            }
        )

    return {
        "date": selected.strftime("%d-%m-%Y"),
        "iso_date": selected.strftime("%Y-%m-%d"),
        "group_name": "Default",
        "counts": counts,
        "summary": summary_chips,
        "machines": machines,
        "total": len(machines),
    }


@mongo_login_required
def machine_board_page(request):
    """Render live Machine Dashboard board."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    selected = _parse_date(None)
    return render(
        request,
        "pressmachine/machine_board.html",
        {
            "default_date": selected.strftime("%Y-%m-%d"),
            "display_date": selected.strftime("%d-%m-%Y"),
            "plant_code": plant_code,
        },
    )


@mongo_login_required
@require_GET
def machine_board_api(request):
    """JSON for Machine Dashboard board cards."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)
    selected = _parse_date(request.GET.get("date"))
    try:
        db = get_db_connection_machine(plant_code)
        payload = _build_payload(db, selected)
        payload["plant_code"] = plant_code
        return JsonResponse(payload)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)
