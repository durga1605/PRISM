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
    IST,
    WO_COL,
    calendar_today,
    date_range_bounds,
    get_ms_stroke_daily,
    get_shift_options,
    mongo_field_bounds,
    num,
)

IST = timezone(timedelta(hours=5, minutes=30))
DT_COL = "PMS_unplanneddowntime"
QUERY_MAX_TIME_MS = 15000
MAX_RANGE_DAYS = 31


def _shift1_start_minutes(plant_code: str) -> int:
    """Minutes from midnight for Shift 1 start (business-day boundary)."""
    from core.views.pressmachine.wo_utils import _get_shifts

    shifts = _get_shifts(plant_code)
    if shifts:
        h, m = (int(x) for x in str(shifts[0]["start_time"]).split(":"))
        return h * 60 + m
    return 8 * 60


def _mongo_business_day(ts_field: str, start_minutes: int) -> dict:
    """Mongo expression → YYYY-MM-DD business day from a datetime field."""
    mins_expr = {
        "$add": [
            {"$multiply": [{"$hour": ts_field}, 60]},
            {"$minute": ts_field},
        ]
    }
    day_date = {
        "$cond": {
            "if": {"$gte": [mins_expr, start_minutes]},
            "then": ts_field,
            "else": {
                "$dateSubtract": {"startDate": ts_field, "unit": "day", "amount": 1}
            },
        }
    }
    return {"$dateToString": {"format": "%Y-%m-%d", "date": day_date}}


def _num_field(field: str) -> dict:
    return {
        "$convert": {
            "input": {"$ifNull": [field, 0]},
            "to": "double",
            "onError": 0,
            "onNull": 0,
        }
    }


def _agg(col, pipeline: list[dict]) -> list[dict]:
    try:
        return list(
            col.aggregate(
                pipeline,
                allowDiskUse=True,
                maxTimeMS=QUERY_MAX_TIME_MS,
            )
        )
    except Exception:
        return []


def _clamp_range(from_date: date, to_date: date) -> tuple[date, date]:
    if to_date < from_date:
        from_date, to_date = to_date, from_date
    if (to_date - from_date).days > MAX_RANGE_DAYS:
        from_date = to_date - timedelta(days=MAX_RANGE_DAYS)
    return from_date, to_date


def _parse_machine(value: str | None) -> str:
    raw = str(value or "").strip()
    if raw.lower() in ("", "all", "none", "-"):
        return ""
    return raw


def _machine_names(db) -> list[str]:
    """Distinct machine_name values for the filter dropdown."""
    names: list[str] = []
    seen: set[str] = set()
    try:
        rows = db[WO_COL].aggregate(
            [
                {
                    "$match": {
                        "machine_name": {
                            "$exists": True,
                            "$nin": [None, "", "-", "None"],
                        }
                    }
                },
                {"$group": {"_id": "$machine_name"}},
                {"$sort": {"_id": 1}},
            ],
            allowDiskUse=True,
            maxTimeMS=QUERY_MAX_TIME_MS,
        )
    except Exception:
        return []
    for row in rows:
        name = str(row.get("_id") or "").strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


def _with_machine(match: dict, machine: str) -> dict:
    if not machine:
        return match
    return {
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


def _wo_time_match(start, end) -> dict:
    """Match timestamp/work_start across IST-naive and UTC BSON storage."""
    return mongo_field_bounds(start, end, "timestamp", "work_start_time")


def _wo_daily_totals(db, start, end, plant_code: str, machine: str = "") -> list[dict]:
    """Aggregate production/downtime by business day (single DB pass)."""
    start_mins = _shift1_start_minutes(plant_code)
    return _agg(
        db[WO_COL],
        [
            {"$match": _with_machine(_wo_time_match(start, end), machine)},
            {"$sort": {"timestamp": 1, "work_start_time": 1}},
            {
                "$group": {
                    "_id": {
                        "$ifNull": [
                            "$reference_id",
                            {"$ifNull": ["$reference", "$_id"]},
                        ]
                    },
                    "ts": {"$last": {"$ifNull": ["$work_start_time", "$timestamp"]}},
                    "work_order_count": {"$last": "$work_order_count"},
                    "stroke_count": {"$last": "$stroke_count"},
                    "downtime_duration": {"$last": "$downtime_duration"},
                }
            },
            {"$addFields": {"biz_day": _mongo_business_day("$ts", start_mins)}},
            {
                "$group": {
                    "_id": "$biz_day",
                    "production": {"$sum": _num_field("$work_order_count")},
                    "strokes": {"$sum": _num_field("$stroke_count")},
                    "downtime_secs": {"$sum": _num_field("$downtime_duration")},
                }
            },
            {"$sort": {"_id": 1}},
        ],
    )


def _ms_daily_stroke_totals(
    db, from_s: str, to_s: str, machine: str = ""
) -> dict[str, int]:
    """Daily stroke totals from machine_status (IST date of created_at)."""
    from_dt = (
        datetime.strptime(from_s, "%Y-%m-%d").replace(tzinfo=IST)
        if isinstance(from_s, str)
        else from_s
    )
    to_dt = (
        (datetime.strptime(to_s, "%Y-%m-%d") + timedelta(days=1)).replace(tzinfo=IST)
        if isinstance(to_s, str)
        else to_s
    )
    cat, vals = get_ms_stroke_daily(db, from_dt, to_dt, machine or None)
    return {d: v for d, v in zip(cat, vals)}


def _wo_emp_downtime(db, start, end, machine: str = "") -> list[dict]:
    """Fallback employee downtime from work_order_entry when PMS empty."""
    return _agg(
        db[WO_COL],
        [
            {"$match": _with_machine(_wo_time_match(start, end), machine)},
            {
                "$group": {
                    "_id": {
                        "$ifNull": [
                            {"$toString": "$operator_id"},
                            "Unknown",
                        ]
                    },
                    "secs": {"$sum": _num_field("$downtime_duration")},
                }
            },
            {"$sort": {"secs": -1}},
            {"$limit": 50},
        ],
    )


def _dt_facets(db, from_s: str, to_s: str, machine: str = "") -> dict:
    """Single pass over PMS_unplanneddowntime for day/emp/reason rollups."""
    dt_match: dict[str, Any] = {"date": {"$gte": from_s, "$lte": to_s}}
    if machine:
        dt_match = {
            "$and": [
                dt_match,
                {
                    "$or": [
                        {"process_name": machine},
                        {"machine_name": machine},
                        {"machine_id": machine},
                    ]
                },
            ]
        }
    rows = _agg(
        db[DT_COL],
        [
            {"$match": dt_match},
            {
                "$unwind": {
                    "path": "$unplanned_downtime",
                    "preserveNullAndEmptyArrays": False,
                }
            },
            {
                "$match": {
                    "unplanned_downtime.minutes": {"$gt": 0},
                }
            },
            {
                "$addFields": {
                    "reason": {
                        "$ifNull": [
                            "$unplanned_downtime.short_text",
                            {
                                "$ifNull": [
                                    "$unplanned_downtime.code_group",
                                    {
                                        "$ifNull": [
                                            "$unplanned_downtime.code",
                                            "Others",
                                        ]
                                    },
                                ]
                            },
                        ]
                    },
                    "op": {
                        "$ifNull": [
                            {"$toString": "$operator_id"},
                            {
                                "$ifNull": [
                                    "$employee_name",
                                    "Unknown",
                                ]
                            },
                        ]
                    },
                    "mins": _num_field("$unplanned_downtime.minutes"),
                }
            },
            {
                "$facet": {
                    "by_day": [
                        {"$group": {"_id": "$date", "mins": {"$sum": "$mins"}}},
                        {"$sort": {"_id": 1}},
                    ],
                    "by_emp": [
                        {"$group": {"_id": "$op", "mins": {"$sum": "$mins"}}},
                        {"$sort": {"mins": -1}},
                        {"$limit": 50},
                    ],
                    "by_reason": [
                        {
                            "$group": {
                                "_id": {"day": "$date", "reason": "$reason"},
                                "mins": {"$sum": "$mins"},
                            }
                        },
                    ],
                }
            },
        ],
    )
    if rows:
        return rows[0]
    return {"by_day": [], "by_emp": [], "by_reason": []}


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


def _default_range(plant_code: str = "") -> tuple[date, date]:
    today = calendar_today()
    return today - timedelta(days=6), today


def _fmt_hm_from_mins(mins: float) -> str:
    total = max(0, int(round(mins or 0)))
    hours, rem = divmod(total, 60)
    return f"{hours}h {rem}m"


def _fmt_hhmm_hrs_from_mins(mins: float) -> str:
    total = max(0, int(round(mins or 0)))
    hours, rem = divmod(total, 60)
    return f"{hours}:{rem:02d} hrs"


def _build_payload(
    db,
    from_date: date,
    to_date: date,
    plant_code: str = "",
    shift: str = "ALL",
    machine: str = "",
) -> dict[str, Any]:
    from_date, to_date = _clamp_range(from_date, to_date)

    start, end = date_range_bounds(from_date, to_date, shift, plant_code=plant_code)
    range_label = f"{from_date.strftime('%d-%m-%Y')} to {to_date.strftime('%d-%m-%Y')}"

    from_s = from_date.strftime("%Y-%m-%d")
    to_s = to_date.strftime("%Y-%m-%d")

    wo_daily = _wo_daily_totals(db, start, end, plant_code, machine)
    dt_data = _dt_facets(db, from_s, to_s, machine)
    ms_strokes = _ms_daily_stroke_totals(db, from_s, to_s, machine)

    prod_by_day: dict[str, float] = defaultdict(float)
    stroke_by_day: dict[str, float] = defaultdict(float)
    down_by_day: dict[str, float] = defaultdict(float)

    for row in wo_daily:
        day = str(row.get("_id") or "").strip()
        if not day:
            continue
        prod_by_day[day] += num(row.get("production"))
        stroke_by_day[day] += num(row.get("strokes"))
        down_by_day[day] += num(row.get("downtime_secs")) / 60.0

    if ms_strokes:
        stroke_by_day.clear()
        for day, strokes in ms_strokes.items():
            stroke_by_day[day] += strokes

    emp_by_op: dict[str, float] = defaultdict(float)
    reason_by_day: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    unplanned_by_day: dict[str, float] = defaultdict(float)
    all_reasons: set[str] = set()

    for row in dt_data.get("by_day") or []:
        day = str(row.get("_id") or "").strip()
        mins = num(row.get("mins"))
        if day and mins > 0:
            unplanned_by_day[day] += mins

    for row in dt_data.get("by_emp") or []:
        op = str(row.get("_id") or "Unknown").strip() or "Unknown"
        emp_by_op[op] += num(row.get("mins"))

    for row in dt_data.get("by_reason") or []:
        key = row.get("_id") or {}
        day = str(key.get("day") or "").strip()
        reason = str(key.get("reason") or "Others").strip() or "Others"
        mins = num(row.get("mins"))
        if not day or mins <= 0:
            continue
        reason_by_day[day][reason] += mins
        all_reasons.add(reason)

    for day, mins in unplanned_by_day.items():
        if mins > 0:
            down_by_day[day] = mins

    if not emp_by_op:
        for row in _wo_emp_downtime(db, start, end, machine):
            op = str(row.get("_id") or "Unknown").strip() or "Unknown"
            emp_by_op[op] += num(row.get("secs")) / 60.0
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
    from_date, to_date = _default_range(plant_code)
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
            "shift_options": get_shift_options(plant_code),
        },
    )


@mongo_login_required
@require_GET
def report_dashboard_api(request):
    """JSON payload for Report Dashboard charts."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    default_from, default_to = _default_range(plant_code)
    from_date = _parse_date(request.GET.get("from")) or default_from
    to_date = _parse_date(request.GET.get("to")) or default_to
    shift = (request.GET.get("shift") or "ALL").strip()
    machine = _parse_machine(request.GET.get("machine"))
    try:
        db = get_db_connection_machine(plant_code)
        payload = _build_payload(
            db,
            from_date,
            to_date,
            plant_code=plant_code,
            shift=shift,
            machine=machine,
        )
        payload["plant_code"] = plant_code
        payload["selected_shift"] = shift
        payload["selected_machine"] = machine
        payload["machine_options"] = _machine_names(db)
        return JsonResponse(payload)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)
