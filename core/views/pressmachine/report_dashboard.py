"""Report Dashboard — date-range charts from work_order_entry + downtime."""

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
    date_range_bounds,
    naive_bounds,
    num,
    production_day,
    production_day_key,
    to_seconds,
    wo_time_match,
    get_shift_options,
)

IST = timezone(timedelta(hours=5, minutes=30))
DT_COL = "PMS_unplanneddowntime"
QUERY_MAX_TIME_MS = 30000

REASON_COLORS = [
    "#f97316",
    "#22c55e",
    "#a855f7",
    "#06b6d4",
    "#ef4444",
    "#84cc16",
    "#eab308",
    "#14b8a6",
    "#6366f1",
    "#ec4899",
    "#8b5cf6",
    "#64748b",
    "#0ea5e9",
    "#f43f5e",
    "#10b981",
    "#78716c",
    "#0891b2",
    "#4f46e5",
    "#db2777",
]


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _default_range() -> tuple[date, date]:
    today = production_day()
    return today.replace(day=1), today


def _fmt_hm_from_mins(mins: float) -> str:
    total = max(0, int(round(mins or 0)))
    hours, rem = divmod(total, 60)
    return f"{hours}h {rem}m"


def _fmt_hhmm_hrs_from_mins(mins: float) -> str:
    total = max(0, int(round(mins or 0)))
    hours, rem = divmod(total, 60)
    return f"{hours}:{rem:02d} hrs"


def _day_key(value: Any) -> str | None:
    """Bucket timestamps into production day (08:00 → next 08:00)."""
    return production_day_key(value)


def _build_payload(
    db, from_date: date, to_date: date, plant_code: str = ""
) -> dict[str, Any]:
    if to_date < from_date:
        from_date, to_date = to_date, from_date

    start, end = date_range_bounds(from_date, to_date, "ALL", plant_code=plant_code)
    start_n, end_n = naive_bounds(start, end)
    match = wo_time_match(start_n, end_n)
    range_label = f"{from_date.strftime('%d-%m-%Y')} to {to_date.strftime('%d-%m-%Y')}"

    wo_rows = list(
        db[WO_COL]
        .find(
            match,
            {
                "timestamp": 1,
                "work_start_time": 1,
                "stroke_count": 1,
                "work_order_count": 1,
                "downtime_duration": 1,
                "running_duration": 1,
                "idle_duration": 1,
                "operator_id": 1,
                "unplanned_downtime": 1,
            },
        )
        .max_time_ms(QUERY_MAX_TIME_MS)
    )

    prod_by_day: dict[str, float] = defaultdict(float)
    stroke_by_day: dict[str, float] = defaultdict(float)
    down_by_day: dict[str, float] = defaultdict(float)  # minutes

    # production_day_key needs plant_code for correct boundary
    for row in wo_rows:
        day = production_day_key(
            row.get("work_start_time") or row.get("timestamp"), plant_code=plant_code
        )
        if not day:
            continue
        prod_by_day[day] += num(row.get("work_order_count"))
        stroke_by_day[day] += num(row.get("stroke_count"))
        down_by_day[day] += to_seconds(row.get("downtime_duration")) / 60.0

    # Unplanned downtime collection (date field YYYY-MM-DD)
    from_s = from_date.strftime("%Y-%m-%d")
    to_s = to_date.strftime("%Y-%m-%d")
    dt_docs = list(
        db[DT_COL]
        .find({"date": {"$gte": from_s, "$lte": to_s}})
        .max_time_ms(QUERY_MAX_TIME_MS)
    )

    emp_by_op: dict[str, float] = defaultdict(float)
    reason_by_day: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    unplanned_by_day: dict[str, float] = defaultdict(float)
    all_reasons: set[str] = set()

    for doc in dt_docs:
        day = str(doc.get("date") or "").strip()
        if not day:
            continue
        op = (
            str(doc.get("operator_id") or doc.get("employee_name") or "Unknown").strip()
            or "Unknown"
        )
        for item in doc.get("unplanned_downtime") or []:
            mins = num(item.get("minutes"))
            if mins <= 0:
                continue
            reason = (
                item.get("short_text")
                or item.get("code_group")
                or item.get("code")
                or "Others"
            )
            reason = str(reason).strip() or "Others"
            unplanned_by_day[day] += mins
            emp_by_op[op] += mins
            reason_by_day[day][reason] += mins
            all_reasons.add(reason)

    # Prefer PMS_unplanneddowntime for day downtime comparison
    for day, mins in unplanned_by_day.items():
        if mins > 0:
            down_by_day[day] = mins

    # Fallback: WO downtime by operator when PMS empty
    if not emp_by_op:
        for row in wo_rows:
            op = str(row.get("operator_id") or "").strip() or "Unknown"
            emp_by_op[op] += to_seconds(row.get("downtime_duration")) / 60.0

    # If no PMS days, keep WO down_by_day (already filled)
    prod_days = sorted(prod_by_day.keys(), reverse=True)
    prod_vals = [int(round(prod_by_day[d])) for d in prod_days]
    prod_total = sum(prod_vals)

    stroke_days = sorted(stroke_by_day.keys(), reverse=True)
    stroke_vals = [int(round(stroke_by_day[d])) for d in stroke_days]
    stroke_total = sum(stroke_vals)

    down_days = sorted(down_by_day.keys(), reverse=True)
    down_vals = [int(round(down_by_day[d])) for d in down_days]
    down_labels = [_fmt_hm_from_mins(v) for v in down_vals]
    down_total = _fmt_hhmm_hrs_from_mins(sum(down_vals))

    emp_sorted = sorted(emp_by_op.items(), key=lambda x: (-x[1], x[0].lower()))
    emp_cats = [k for k, _ in emp_sorted]
    emp_vals = [int(round(v)) for _, v in emp_sorted]
    emp_labels = [_fmt_hm_from_mins(v) for v in emp_vals]
    emp_total = _fmt_hhmm_hrs_from_mins(sum(emp_vals))

    reason_days = sorted(reason_by_day.keys(), reverse=True)
    reasons_sorted = sorted(all_reasons)
    reason_series = []
    for idx, reason in enumerate(reasons_sorted):
        data = [int(round(reason_by_day[d].get(reason, 0))) for d in reason_days]
        reason_series.append(
            {
                "name": reason,
                "color": REASON_COLORS[idx % len(REASON_COLORS)],
                "data": data,
                "labels": [_fmt_hm_from_mins(v) if v else "" for v in data],
            }
        )
    reason_total_mins = sum(sum(reasons.values()) for reasons in reason_by_day.values())

    return {
        "range_label": range_label,
        "from_date": from_date.strftime("%Y-%m-%d"),
        "to_date": to_date.strftime("%Y-%m-%d"),
        "production": {
            "total": prod_total,
            "categories": prod_days,
            "values": prod_vals,
        },
        "strokes_per_day": {
            "total": stroke_total,
            "categories": stroke_days,
            "values": stroke_vals,
        },
        "downtime_comparison": {
            "total_label": down_total,
            "categories": down_days,
            "values_minutes": down_vals,
            "labels": down_labels,
        },
        "downtime_employee": {
            "total_label": emp_total,
            "categories": emp_cats,
            "values_minutes": emp_vals,
            "labels": emp_labels,
        },
        "downtime_reason": {
            "total_label": _fmt_hhmm_hrs_from_mins(reason_total_mins),
            "categories": reason_days,
            "series": reason_series,
        },
    }


@mongo_login_required
def report_dashboard_page(request):
    """Render Report Dashboard page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    from_date, to_date = _default_range()
    return render(
        request,
        "pressmachine/report_dashboard.html",
        {
            "default_from": from_date.strftime("%Y-%m-%d"),
            "default_to": to_date.strftime("%Y-%m-%d"),
            "range_label": (
                f"{from_date.strftime('%d-%m-%Y')} to {to_date.strftime('%d-%m-%Y')}"
            ),
            "plant_code": plant_code,
        },
    )


@mongo_login_required
@require_GET
def report_dashboard_api(request):
    """JSON payload for Report Dashboard charts."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    default_from, default_to = _default_range()
    from_date = _parse_date(request.GET.get("from")) or default_from
    to_date = _parse_date(request.GET.get("to")) or default_to
    try:
        db = get_db_connection_machine(plant_code)
        payload = _build_payload(db, from_date, to_date, plant_code=plant_code)
        payload["plant_code"] = plant_code
        payload["shift_options"] = get_shift_options(plant_code)
        return JsonResponse(payload)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)
