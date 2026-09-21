"""Production Status Dashboard — independent of press_machine_dashboard.

Reuses the same machine registry, event deduplication, and production-hour
calculation as `daily_dashboard.py` / `machine_board.py` so the chart and
machine table always reflect the same source of truth.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required
from core.views.pressmachine.daily_dashboard import (
    _latest_production_events,
    _load_machine_registry,
    _match_machine_key,
    to_seconds,
)
from core.views.pressmachine.machine_board import IST, infer_status
from core.views.pressmachine.wo_utils import (
    QUERY_MAX_TIME_MS,
    WO_COL,
    calendar_today,
    date_range_bounds,
    event_in_window,
    get_ms_stroke_map,
    num,
    wo_window_match,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _month_range(when: date) -> tuple[date, date]:
    first = when.replace(day=1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return first, last


def _resolve_date_range(date_key: str, custom_from=None, custom_to=None):
    today = calendar_today()
    if date_key == "previous_month":
        first_this, _ = _month_range(today)
        last_prev = first_this - timedelta(days=1)
        return _month_range(last_prev)
    if date_key == "custom" and custom_from and custom_to:
        return custom_from, custom_to
    return _month_range(today)


def _fmt_duration(secs: float) -> str:
    total = max(0, int(round(secs or 0)))
    hours, rem = divmod(total, 3600)
    mins = rem // 60
    if hours > 0:
        return f"{hours}h {mins:02d}m"
    return f"{mins}m"


def _fmt_ts(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    text = str(value)
    if len(text) >= 16:
        return text[:16]
    return text


def _fmt_duration(secs: float) -> str:
    total = max(0, int(round(secs or 0)))
    hours, rem = divmod(total, 3600)
    mins = rem // 60
    if hours > 0:
        return f"{hours}h {mins:02d}m"
    return f"{mins}m"


def _build_production_payload(db, plant_code: str, f: dict[str, Any]) -> dict[str, Any]:
    registry = _load_machine_registry(db)
    now = datetime.now(IST)

    match = wo_window_match(f["start"], f["end"])
    projection = {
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
        "work_duration": 1,
        "timestamp": 1,
        "work_start_time": 1,
        "work_end_time": 1,
        "reference_id": 1,
        "reference": 1,
    }
    wo_rows = list(db[WO_COL].find(match, projection).max_time_ms(QUERY_MAX_TIME_MS))

    wo_rows = [
        row
        for row in wo_rows
        if event_in_window(
            row.get("timestamp") or row.get("work_start_time"),
            f["start"],
            f["end"],
        )
    ]
    wo_rows = _latest_production_events(wo_rows)

    by_machine: dict[str, dict[str, Any]] = {}
    for row in wo_rows:
        mid, label = _match_machine_key(row, registry)
        if not mid:
            continue
        bucket = by_machine.setdefault(
            mid,
            {
                "machine_id": mid,
                "machine_name": label,
                "production_count": 0,
                "target_qty": 0,
                "shift_qty": 0,
                "shift_target": 0,
                "running_sec": 0.0,
                "idle_sec": 0.0,
                "down_sec": 0.0,
                "work_sec": 0.0,
                "stroke_count": 0,
                "orders": 0,
                "last_update": None,
                "work_type": "",
                "operator_id": "",
                "operator_name": "",
                "work_order": "",
            },
        )
        bucket["production_count"] += num(row.get("work_order_count"))
        bucket["target_qty"] = max(
            bucket["target_qty"],
            num(row.get("planned_qty") or row.get("target_qty")),
        )
        bucket["shift_qty"] += num(
            row.get("shift_qty") or row.get("work_order_count") or 0
        )
        bucket["shift_target"] = max(
            bucket["shift_target"],
            num(row.get("shift_target") or bucket["target_qty"]),
        )
        running_value = to_seconds(row.get("running_duration"))

        bucket["running_sec"] += running_value
        bucket["idle_sec"] += to_seconds(row.get("idle_duration"))
        bucket["down_sec"] += to_seconds(row.get("downtime_duration"))
        bucket["work_sec"] += to_seconds(row.get("work_duration"))
        bucket["stroke_count"] += num(row.get("stroke_count"))
        bucket["orders"] += 1
        bucket["work_type"] = str(row.get("work_type") or "")
        bucket["work_end_time"] = row.get("work_end_time")
        bucket["operator_id"] = str(row.get("operator_id") or "").strip()
        bucket["operator_name"] = str(
            row.get("operator_name") or row.get("employee_name") or ""
        ).strip()
        bucket["work_order"] = str(row.get("work_order") or "").strip()

        ts = row.get("timestamp") or row.get("work_start_time")
        if ts and bucket["last_update"] is None:
            bucket["last_update"] = ts

    # Override stroke_count from machine_status (primary source, fallback: WO_COL)
    ms_strokes = get_ms_stroke_map(db, f["start"], f["end"], f.get("machine"))
    for mkey, bucket in by_machine.items():
        mname = bucket.get("machine_name") or mkey
        if mname in ms_strokes:
            bucket["stroke_count"] = ms_strokes[mname]

    machines = []
    total_planned = 0.0
    total_actual = 0.0
    seen: set[str] = set()

    for item in registry:
        key = item["key"]
        if key in by_machine:
            m = by_machine[key]
            status_doc = {
                "work_type": m.get("work_type", ""),
                "work_end_time": m.get("work_end_time"),
                "running_duration": m.get("running_sec", 0),
                "idle_duration": m.get("idle_sec", 0),
                "downtime_duration": m.get("down_sec", 0),
                "timestamp": m.get("last_update"),
                "work_start_time": m.get("last_update"),
            }
            status = infer_status(status_doc, now)

            target = m["target_qty"] or m["shift_target"]
            achieved = m["production_count"] or m["shift_qty"]
            achievement_pct = round((achieved / target * 100), 1) if target > 0 else 0.0

            planned_hours = round(m["work_sec"] / 3600.0, 2)
            actual_hours = round(m["running_sec"] / 3600.0, 2)
            total_planned += planned_hours
            total_actual += actual_hours

            machines.append(
                {
                    "machine_id": m["machine_id"],
                    "machine_name": m["machine_name"],
                    "status": status,
                    "production_count": achieved,
                    "target_qty": target,
                    "achievement_pct": achievement_pct,
                    "planned_hours": planned_hours,
                    "actual_hours": actual_hours,
                    "running_sec": round(m["running_sec"], 2),
                    "idle_sec": round(m["idle_sec"], 2),
                    "down_sec": round(m["down_sec"], 2),
                    "stroke_count": m["stroke_count"],
                    "orders": m["orders"],
                    "last_update": _fmt_ts(m["last_update"]),
                    "operator_id": m["operator_id"],
                    "operator_name": m["operator_name"],
                    "work_order": m["work_order"],
                }
            )
            seen.add(key)

    for key, m in by_machine.items():
        if key not in seen:
            status_doc = {
                "work_type": m.get("work_type", ""),
                "work_end_time": m.get("work_end_time"),
                "running_duration": m.get("running_sec", 0),
                "idle_duration": m.get("idle_sec", 0),
                "downtime_duration": m.get("down_sec", 0),
                "timestamp": m.get("last_update"),
                "work_start_time": m.get("last_update"),
            }
            status = infer_status(status_doc, now)
            target = m["target_qty"] or m["shift_target"]
            achieved = m["production_count"] or m["shift_qty"]
            achievement_pct = round((achieved / target * 100), 1) if target > 0 else 0.0
            planned_hours = round(m["work_sec"] / 3600.0, 2)
            actual_hours = round(m["running_sec"] / 3600.0, 2)
            total_planned += planned_hours
            total_actual += actual_hours

            machines.append(
                {
                    "machine_id": m["machine_id"],
                    "machine_name": m["machine_name"],
                    "status": status,
                    "production_count": achieved,
                    "target_qty": target,
                    "achievement_pct": achievement_pct,
                    "planned_hours": planned_hours,
                    "actual_hours": actual_hours,
                    "running_sec": round(m["running_sec"], 2),
                    "idle_sec": round(m["idle_sec"], 2),
                    "down_sec": round(m["down_sec"], 2),
                    "stroke_count": m["stroke_count"],
                    "orders": m["orders"],
                    "last_update": _fmt_ts(m["last_update"]),
                    "operator_id": m["operator_id"],
                    "operator_name": m["operator_name"],
                    "work_order": m["work_order"],
                }
            )

    return {
        "ok": True,
        "generated_at": now.isoformat(timespec="seconds"),
        "filters": {
            "date": f["date_key"],
            "from": f["from"].strftime("%Y-%m-%d"),
            "to": f["to"].strftime("%Y-%m-%d"),
            "machine_group": f.get("machine_group", "default"),
        },
        "total_planned_hours": round(total_planned, 2),
        "total_actual_hours": round(total_actual, 2),
        "machines": machines,
    }


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


@mongo_login_required
@require_GET
def production_status_dashboard_api(request):
    """Lightweight JSON API for the Production Status Dashboard."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"ok": False, "error": "no plant"}, status=401)

    date_key = request.GET.get("date", "this_month")
    custom_from = request.GET.get("custom_from")
    custom_to = request.GET.get("custom_to")
    machine_group = request.GET.get("machine_group", "default")

    from_d, to_d = _resolve_date_range(date_key, custom_from, custom_to)
    start, end = date_range_bounds(from_d, to_d, "ALL", plant_code=plant_code)

    print(
        f"API request for plant_code={plant_code}, date_key={date_key}, from={from_d}, to={to_d}, machine_group={machine_group}"
    )

    f = {
        "date_key": date_key,
        "from": from_d,
        "to": to_d,
        "start": start,
        "end": end,
        "machine_group": machine_group,
    }

    try:
        db = get_db_connection_machine(plant_code)
    except Exception:
        return JsonResponse({"ok": False, "error": "db unavailable"}, status=500)

    return JsonResponse(_build_production_payload(db, plant_code, f))


@mongo_login_required
@require_GET
def production_status_dashboard_page(request):
    """Render the Production Status Dashboard page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    today = calendar_today().strftime("%Y-%m-%d")
    return render(
        request,
        "pressmachine/production_status.html",
        {"default_date": today, "plant_code": plant_code},
    )
