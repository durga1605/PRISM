"""Press Machine Dashboard — MES/SCADA analytics from work_order_entry + downtime."""

from __future__ import annotations

import io
import re
import traceback
from datetime import date, datetime, timedelta, timezone
from typing import Any

from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.csv_safe import write_csv
from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability
from core.views.mainviews import mongo_login_required
from core.views.pressmachine.wo_utils import (
    calendar_today,
    get_ms_stroke_hourly,
    get_ms_stroke_map,
    get_shift_options,
    parse_machine,
    production_day,
)
from core.views.pressmachine.wo_utils import shift_window as _shared_shift_window

IST = timezone(timedelta(hours=5, minutes=30))

WO_COL = "work_order_entry"
DT_COL = "PMS_unplanneddowntime"

REASON_BUCKETS = [
    "Tool Trouble",
    "Tool Setting",
    "Mechanical Breakdown",
    "Electrical Breakdown",
    "Coil Loading",
    "Waiting for Inspection",
    "No Of Setting",
    "Others",
]

REASON_ALIASES = {
    "tool trouble": "Tool Trouble",
    "tool setting": "Tool Setting",
    "mechanical breakdown": "Mechanical Breakdown",
    "electrical breakdown": "Electrical Breakdown",
    "coil loading": "Coil Loading",
    "waiting for inspection": "Waiting for Inspection",
    "no of setting": "No Of Setting",
    "no. of setting": "No Of Setting",
    "setting": "No Of Setting",
}


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _to_seconds(value: Any) -> float:
    """Normalize duration fields (seconds / HH:MM:SS / number) → seconds."""
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s:
        return 0.0
    # HH:MM:SS or MM:SS
    if ":" in s:
        parts = s.split(":")
        try:
            parts = [float(p) for p in parts]
        except ValueError:
            return 0.0
        if len(parts) == 3:
            return round(parts[0] * 3600 + parts[1] * 60 + parts[2], 2)
        if len(parts) == 2:
            return round(parts[0] * 60 + parts[1], 2)
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _fmt_duration(secs: float) -> str:
    """Format seconds → 'Xs' / 'Xm Ys' / 'Xh Ym'."""
    total = int(round(secs or 0))
    if total < 60:
        return f"{total}s"
    if total < 3600:
        m, s = divmod(total, 60)
        return f"{m}m {s:02d}s" if s else f"{m}m"
    h, rem = divmod(total, 3600)
    m = rem // 60
    return f"{h}h {m:02d}m"


def _fmt_minutes(mins: float) -> str:
    total = int(round(mins or 0))
    if total < 60:
        return f"{total}m"
    h, rem = divmod(abs(total), 60)
    return f"{h}h {rem:02d}m"


def _shift_window(
    selected: date,
    shift: str,
    *,
    plant_code: str | None = None,
) -> tuple[datetime, datetime]:
    """IST shift windows — ALL = full production day from DB shifts."""
    return _shared_shift_window(selected, shift, plant_code=plant_code)


def _naive_bounds(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    """Mongo often stores naive IST timestamps — strip tz for $match."""
    return start.replace(tzinfo=None), end.replace(tzinfo=None)


def _get_filters(request) -> dict[str, Any]:
    plant_code = (request.session.get("plant_code") or "").strip()
    selected = _parse_date(request.GET.get("date")) or calendar_today()
    shift = (request.GET.get("shift") or "ALL").strip()
    machine = parse_machine(request.GET.get("machine"))
    process = (request.GET.get("process") or "").strip()
    work_order = (request.GET.get("work_order") or "").strip()
    search = (request.GET.get("search") or "").strip()
    start, end = _shift_window(selected, shift, plant_code=plant_code)
    start_n, end_n = _naive_bounds(start, end)
    return {
        "date": selected.strftime("%Y-%m-%d"),
        "shift": shift,
        "machine": machine,
        "process": process,
        "work_order": work_order,
        "search": search,
        "start": start,
        "end": end,
        "start_n": start_n,
        "end_n": end_n,
        "date_str": selected.strftime("%Y-%m-%d"),
    }


def _wo_match(f: dict[str, Any]) -> dict[str, Any]:
    match: dict[str, Any] = {
        "$or": [
            {"timestamp": {"$gte": f["start_n"], "$lt": f["end_n"]}},
            {"work_start_time": {"$gte": f["start_n"], "$lt": f["end_n"]}},
            {
                "$and": [
                    {"work_start_time": {"$lte": f["end_n"]}},
                    {
                        "$or": [
                            {"work_end_time": {"$gte": f["start_n"]}},
                            {"work_end_time": None},
                            {"work_end_time": {"$exists": False}},
                        ]
                    },
                ]
            },
        ]
    }
    and_parts: list[dict] = [match]
    if f["machine"]:
        and_parts.append({"machine_id": f["machine"]})
    if f["process"]:
        and_parts.append({"process_name": f["process"]})
    if f["work_order"]:
        and_parts.append({"work_order": f["work_order"]})
    if f["search"]:
        rx = re.compile(re.escape(f["search"]), re.IGNORECASE)
        and_parts.append(
            {
                "$or": [
                    {"machine_id": rx},
                    {"process_name": rx},
                    {"work_order": rx},
                    {"operator_id": rx},
                ]
            }
        )
    return {"$and": and_parts} if len(and_parts) > 1 else match


def _dt_match(f: dict[str, Any]) -> dict[str, Any]:
    match: dict[str, Any] = {"date": f["date_str"]}
    if f["machine"]:
        match["$or"] = [
            {"machine_id": f["machine"]},
            {"process_name": f["machine"]},
        ]
    if f["process"] and not f["machine"]:
        match["process_name"] = f["process"]
    elif f["process"] and f["machine"]:
        match["process_name"] = f["process"]
    return match


def _bucket_reason(short_text: str | None, code_group: str | None) -> str:
    raw = (short_text or code_group or "").strip().lower()
    if not raw:
        return "Others"
    if raw in REASON_ALIASES:
        return REASON_ALIASES[raw]
    for key, label in REASON_ALIASES.items():
        if key in raw:
            return label
    for label in REASON_BUCKETS:
        if label.lower() in raw:
            return label
    return "Others"


def _infer_status(doc: dict[str, Any]) -> str:
    """Derive machine status from latest work-order row."""
    work_type = str(doc.get("work_type") or "").lower()
    if "setup" in work_type or "setting" in work_type:
        return "Setup"

    run_m = _to_seconds(doc.get("running_duration"))
    idle_m = _to_seconds(doc.get("idle_duration"))
    down_m = _to_seconds(doc.get("downtime_duration"))
    end = doc.get("work_end_time")

    # Open order → prefer live state by dominant duration
    if end in (None, "", False):
        if down_m > 0 and down_m >= idle_m and down_m >= run_m:
            return "Down"
        if idle_m > 0 and idle_m >= run_m:
            return "Idle"
        return "Running"

    if down_m > run_m and down_m > idle_m and down_m > 0:
        return "Down"
    if idle_m > run_m and idle_m > 0:
        return "Idle"
    if run_m > 0:
        return "Running"
    return "Idle"


def _ensure_indexes(db, plant_code: str) -> None:
    """Best-effort index creation (idempotent)."""
    try:
        db[WO_COL].create_index(
            [("timestamp", 1), ("machine_id", 1)],
            name="pm_wo_ts_machine",
            background=True,
        )
        db[WO_COL].create_index(
            [("work_start_time", 1), ("machine_id", 1)],
            name="pm_wo_start_machine",
            background=True,
        )
        db[WO_COL].create_index(
            [("machine_id", 1)], name="pm_wo_machine", background=True
        )
        db[DT_COL].create_index(
            [("date", 1), ("machine_id", 1)],
            name="pm_dt_date_machine",
            background=True,
        )
    except Exception:
        log_traceability(
            request=None,
            plant_code=plant_code,
            level=2,
            message=("Press machine index ensure failed: " f"{traceback.format_exc()}"),
        )


# ---------------------------------------------------------------------------
# Aggregation pipelines
# ---------------------------------------------------------------------------


def _pipeline_machine_summary(f: dict[str, Any]) -> list[dict]:
    return [
        {"$match": _wo_match(f)},
        {"$sort": {"timestamp": -1, "work_start_time": -1}},
        {
            "$group": {
                "_id": "$machine_id",
                "process": {"$first": "$process_name"},
                "machine_name": {"$first": "$machine_name"},
                "operator": {"$first": "$operator_id"},
                "work_order": {"$first": "$work_order"},
                "work_type": {"$first": "$work_type"},
                "work_end_time": {"$first": "$work_end_time"},
                "latest_running": {"$first": "$running_duration"},
                "latest_idle": {"$first": "$idle_duration"},
                "latest_down": {"$first": "$downtime_duration"},
                "stroke_count": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "rejected_count": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
                "running_duration": {"$sum": {"$ifNull": ["$running_duration", 0]}},
                "idle_duration": {"$sum": {"$ifNull": ["$idle_duration", 0]}},
                "downtime_duration": {"$sum": {"$ifNull": ["$downtime_duration", 0]}},
                "work_duration": {"$sum": {"$ifNull": ["$work_duration", 0]}},
                "orders": {"$sum": 1},
            }
        },
        {"$sort": {"_id": 1}},
    ]


def _pipeline_production_trend(f: dict[str, Any]) -> list[dict]:
    return [
        {"$match": _wo_match(f)},
        {
            "$group": {
                "_id": {
                    "$dateToString": {
                        "format": "%H:00",
                        "date": {"$ifNull": ["$timestamp", "$work_start_time"]},
                    }
                },
                "production": {"$sum": {"$ifNull": ["$work_order_count", 0]}},
            }
        },
        {"$sort": {"_id": 1}},
    ]


def _pipeline_recent_orders(f: dict[str, Any], limit: int = 25) -> list[dict]:
    return [
        {"$match": _wo_match(f)},
        {"$sort": {"timestamp": -1, "work_start_time": -1}},
        {"$limit": limit},
        {
            "$project": {
                "_id": 0,
                "machine_id": 1,
                "operator_id": 1,
                "work_order": 1,
                "work_start_time": 1,
                "work_end_time": 1,
                "work_duration": 1,
                "stroke_count": 1,
                "work_type": 1,
                "running_duration": 1,
                "idle_duration": 1,
                "downtime_duration": 1,
            }
        },
    ]


def _pipeline_unplanned(f: dict[str, Any]) -> list[dict]:
    return [
        {"$match": _dt_match(f)},
        {
            "$unwind": {
                "path": "$unplanned_downtime",
                "preserveNullAndEmptyArrays": False,
            }
        },
        {
            "$project": {
                "machine_id": {"$ifNull": ["$machine_id", "$process_name"]},
                "process_name": 1,
                "date": 1,
                "code": "$unplanned_downtime.code",
                "code_group": "$unplanned_downtime.code_group",
                "short_text": "$unplanned_downtime.short_text",
                "minutes": {
                    "$convert": {
                        "input": "$unplanned_downtime.minutes",
                        "to": "double",
                        "onError": 0,
                        "onNull": 0,
                    }
                },
            }
        },
    ]


def _pipeline_filter_options(f: dict[str, Any]) -> list[dict]:
    # Scope options to the selected date window only. Do NOT also filter by
    # the other dropdowns themselves, or the machine list would empty out.
    date_only = dict(f)
    date_only["machine"] = ""
    date_only["process"] = ""
    date_only["work_order"] = ""
    date_only["search"] = ""
    return [
        {"$match": _wo_match(date_only)},
        {
            "$group": {
                "_id": None,
                "machines": {"$addToSet": "$machine_id"},
                "processes": {"$addToSet": "$process_name"},
                "work_orders": {"$addToSet": "$work_order"},
            }
        },
    ]


# ---------------------------------------------------------------------------
# Data builders
# ---------------------------------------------------------------------------


def _build_dashboard_payload(db, f: dict[str, Any], plant_code: str) -> dict[str, Any]:
    _ensure_indexes(db, plant_code)

    machine_rows = list(
        db[WO_COL].aggregate(_pipeline_machine_summary(f), allowDiskUse=True)
    )
    trend_rows = list(
        db[WO_COL].aggregate(_pipeline_production_trend(f), allowDiskUse=True)
    )
    recent_rows = list(
        db[WO_COL].aggregate(_pipeline_recent_orders(f), allowDiskUse=True)
    )
    dt_rows = list(db[DT_COL].aggregate(_pipeline_unplanned(f), allowDiskUse=True))

    # Stroke counts from machine_status collection (per unique machine)
    ms_stroke_map = get_ms_stroke_map(db, f["start"], f["end"], f["machine"])
    # Stroke trend (hourly) from machine_status
    stroke_trend_cats, stroke_trend_vals = get_ms_stroke_hourly(
        db, f["start"], f["end"], f["machine"]
    )

    # Unplanned by machine — lookup aliases (machine_id + process_name)
    unplanned_lookup: dict[str, float] = {}
    unplanned_by_label: dict[str, float] = {}
    reason_mins = {r: 0.0 for r in REASON_BUCKETS}
    trend_by_date: dict[str, float] = {}
    total_unplanned = 0.0

    for row in dt_rows:
        mid = str(row.get("machine_id") or "").strip()
        pname = str(row.get("process_name") or "").strip()
        mins = float(row.get("minutes") or 0)
        if mins <= 0:
            continue
        total_unplanned += mins
        label = pname or mid or "Unknown"
        unplanned_by_label[label] = unplanned_by_label.get(label, 0) + mins
        for key in {mid, pname} - {""}:
            unplanned_lookup[key] = unplanned_lookup.get(key, 0) + mins
        bucket = _bucket_reason(row.get("short_text"), row.get("code_group"))
        reason_mins[bucket] = reason_mins.get(bucket, 0) + mins
        dkey = str(row.get("date") or f["date_str"])
        trend_by_date[dkey] = trend_by_date.get(dkey, 0) + mins

    # Also pull multi-day trend when date filter is single day — last 7 days
    trend_start = (
        _parse_date(f["date"]) or production_day(plant_code=plant_code)
    ) - timedelta(days=6)
    trend_end = _parse_date(f["date"]) or production_day(plant_code=plant_code)
    multi_match: dict[str, Any] = {
        "date": {
            "$gte": trend_start.strftime("%Y-%m-%d"),
            "$lte": trend_end.strftime("%Y-%m-%d"),
        }
    }
    if f["machine"]:
        multi_match["$or"] = [
            {"machine_id": f["machine"]},
            {"process_name": f["machine"]},
        ]
    multi_pipeline = [
        {"$match": multi_match},
        {"$unwind": "$unplanned_downtime"},
        {
            "$group": {
                "_id": "$date",
                "minutes": {
                    "$sum": {
                        "$convert": {
                            "input": "$unplanned_downtime.minutes",
                            "to": "double",
                            "onError": 0,
                            "onNull": 0,
                        }
                    }
                },
            }
        },
        {"$sort": {"_id": 1}},
    ]
    multi_trend = list(db[DT_COL].aggregate(multi_pipeline, allowDiskUse=True))
    downtime_trend = [
        {"date": d["_id"], "minutes": round(float(d.get("minutes") or 0), 1)}
        for d in multi_trend
    ]

    status_counts = {"Running": 0, "Idle": 0, "Setup": 0, "Down": 0}
    summary = []
    total_strokes = 0
    total_run = 0.0
    total_idle = 0.0
    total_down = 0.0
    total_reject = 0
    ranking = []

    for row in machine_rows:
        mid = str(row.get("_id") or "")
        if not mid:
            continue
        process = str(row.get("process") or "").strip()
        machine_name = str(row.get("machine_name") or "").strip()
        strokes = ms_stroke_map.get(machine_name, int(row.get("stroke_count") or 0))
        unp = round(
            unplanned_lookup.get(mid, 0)
            or (unplanned_lookup.get(process, 0) if process else 0),
            1,
        )
        # Prefer PMS_unplanneddowntime minutes for machine downtime
        if unp > 0:
            down_m = unp * 60.0
        else:
            down_m = _to_seconds(row.get("downtime_duration"))

        latest = {
            "work_type": row.get("work_type"),
            "work_end_time": row.get("work_end_time"),
            "running_duration": row.get("latest_running"),
            "idle_duration": row.get("latest_idle"),
            "downtime_duration": down_m if unp > 0 else row.get("latest_down"),
        }
        status = _infer_status(latest)
        status_counts[status] = status_counts.get(status, 0) + 1

        run_m = _to_seconds(row.get("running_duration"))
        idle_m = _to_seconds(row.get("idle_duration"))
        rejects = int(row.get("rejected_count") or 0)
        denom = run_m + idle_m + down_m
        eff = round((run_m / denom) * 100, 1) if denom > 0 else 0.0

        total_strokes += strokes
        total_run += run_m
        total_idle += idle_m
        total_down += down_m
        total_reject += rejects

        item = {
            "machine_id": mid,
            "machine_name": machine_name or mid,
            "process": row.get("process") or "—",
            "operator": row.get("operator") or "—",
            "work_order": row.get("work_order") or "—",
            "status": status,
            "stroke_count": strokes,
            "running_time": _fmt_duration(run_m),
            "idle_time": _fmt_duration(idle_m),
            "downtime": _fmt_duration(down_m),
            "unplanned_downtime": _fmt_minutes(unp),
            "unplanned_minutes": unp,
            "rejected_count": rejects,
            "running_minutes": round(run_m, 1),
            "idle_minutes": round(idle_m, 1),
            "downtime_minutes": round(down_m, 1),
            "efficiency": eff,
        }
        summary.append(item)
        ranking.append(
            {
                "machine_id": mid,
                "stroke_count": strokes,
                "running_time": _fmt_duration(run_m),
                "downtime": _fmt_duration(down_m),
                "efficiency": eff,
            }
        )

    ranking.sort(key=lambda x: (-x["efficiency"], -x["stroke_count"]))

    # Add machines that have machine_status strokes but no WO_COL data
    seen_names = {item.get("machine_name") for item in summary}
    for mname, strokes in ms_stroke_map.items():
        if mname in seen_names:
            continue
        seen_names.add(mname)
        item = {
            "machine_id": mname,
            "machine_name": mname,
            "process": "—",
            "operator": "—",
            "work_order": "—",
            "status": "Idle",
            "stroke_count": strokes,
            "running_time": "0m",
            "idle_time": "0m",
            "downtime": "0m",
            "unplanned_downtime": "0m",
            "unplanned_minutes": 0,
            "rejected_count": 0,
            "running_minutes": 0.0,
            "idle_minutes": 0.0,
            "downtime_minutes": 0.0,
            "efficiency": 0.0,
        }
        summary.append(item)
        ranking.append(
            {
                "machine_id": mname,
                "stroke_count": strokes,
                "running_time": "0m",
                "downtime": "0m",
                "efficiency": 0.0,
            }
        )
        total_strokes += strokes

    active = len(summary)
    total_unplanned = round(total_unplanned, 1)

    kpis = {
        "active_machines": active,
        "running_machines": status_counts.get("Running", 0),
        "idle_machines": status_counts.get("Idle", 0),
        "setup_machines": status_counts.get("Setup", 0),
        "total_stroke_count": total_strokes,
        "production_time": _fmt_duration(total_run),
        "production_minutes": round(total_run, 1),
        "total_downtime": _fmt_duration(total_down),
        "total_downtime_minutes": round(total_down, 1),
        "total_idle_time": _fmt_duration(total_idle),
        "total_idle_minutes": round(total_idle, 1),
        "total_unplanned_downtime": _fmt_minutes(total_unplanned),
        "total_unplanned_minutes": total_unplanned,
        "total_rejected_count": total_reject,
    }

    recent = []
    for r in recent_rows:
        st = _infer_status(r)
        recent.append(
            {
                "machine_id": r.get("machine_id") or "—",
                "operator": r.get("operator_id") or "—",
                "work_order": r.get("work_order") or "—",
                "start_time": _fmt_dt(r.get("work_start_time")),
                "end_time": _fmt_dt(r.get("work_end_time")) or "In Progress",
                "duration": _fmt_duration(_to_seconds(r.get("work_duration"))),
                "stroke_count": int(r.get("stroke_count") or 0),
                "status": "Completed" if r.get("work_end_time") else "In Progress",
                "machine_status": st,
            }
        )

    return {
        "ok": True,
        "filters": {
            "date": f["date"],
            "shift": f["shift"],
            "machine": f["machine"],
            "process": f["process"],
            "work_order": f["work_order"],
            "search": f["search"],
            "window_start": f["start"].isoformat(),
            "window_end": f["end"].isoformat(),
        },
        "kpis": kpis,
        "machine_status": [
            {
                "name": "Running",
                "y": status_counts.get("Running", 0),
                "color": "#22c55e",
            },
            {"name": "Idle", "y": status_counts.get("Idle", 0), "color": "#3b82f6"},
            {"name": "Setup", "y": status_counts.get("Setup", 0), "color": "#eab308"},
            {"name": "Down", "y": status_counts.get("Down", 0), "color": "#ef4444"},
        ],
        "production_trend": {
            "categories": [t["_id"] or "" for t in trend_rows],
            "data": [int(t.get("production") or 0) for t in trend_rows],
            "strokes": stroke_trend_vals,
            "stroke_categories": stroke_trend_cats,
        },
        "time_distribution": [
            {"name": "Running", "y": round(total_run, 1), "color": "#22c55e"},
            {"name": "Idle", "y": round(total_idle, 1), "color": "#3b82f6"},
            {"name": "Downtime", "y": round(total_down, 1), "color": "#ef4444"},
        ],
        "machine_summary": summary,
        "downtime_reasons": {
            "categories": REASON_BUCKETS,
            "data": [round(reason_mins.get(r, 0), 1) for r in REASON_BUCKETS],
        },
        "downtime_by_machine": {
            "categories": list(unplanned_by_label.keys()),
            "data": [round(v, 1) for v in unplanned_by_label.values()],
        },
        "downtime_trend": downtime_trend,
        "recent_work_orders": recent,
        "top_machines": ranking[:10],
        "generated_at": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S"),
    }


def _fmt_dt(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=IST)
        return value.astimezone(IST).strftime("%Y-%m-%d %H:%M")
    return str(value)[:16]


def _build_detail_payload(
    db, machine_id: str, f: dict[str, Any], plant_code: str
) -> dict[str, Any]:
    f = dict(f)
    f["machine"] = machine_id
    base = _build_dashboard_payload(db, f, plant_code)

    latest = list(
        db[WO_COL]
        .find({"machine_id": machine_id})
        .sort([("timestamp", -1), ("work_start_time", -1)])
        .limit(1)
    )
    info = latest[0] if latest else {}

    # Stroke trend for machine (hourly) — from machine_status
    stroke_trend_cats, stroke_trend_vals = get_ms_stroke_hourly(
        db, f["start"], f["end"], machine_id
    )
    if not stroke_trend_cats:
        stroke_pipe = [
            {"$match": _wo_match(f)},
            {
                "$group": {
                    "_id": {
                        "$dateToString": {
                            "format": "%H:00",
                            "date": {"$ifNull": ["$timestamp", "$work_start_time"]},
                        }
                    },
                    "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                }
            },
            {"$sort": {"_id": 1}},
        ]
        stroke_rows = list(
            db[WO_COL].aggregate(stroke_pipe, allowDiskUse=True)
        )
        stroke_trend_cats = [r["_id"] for r in stroke_rows]
        stroke_trend_vals = [int(r.get("strokes") or 0) for r in stroke_rows]
    stroke_rows = [
        {"_id": c, "strokes": v} for c, v in zip(stroke_trend_cats, stroke_trend_vals)
    ]

    # Unplanned history for machine (last 14 days)
    d0 = (_parse_date(f["date"]) or production_day(plant_code=plant_code)) - timedelta(
        days=13
    )
    hist_pipe = [
        {
            "$match": {
                "date": {"$gte": d0.strftime("%Y-%m-%d"), "$lte": f["date_str"]},
                "$or": [{"machine_id": machine_id}, {"process_name": machine_id}],
            }
        },
        {"$unwind": "$unplanned_downtime"},
        {
            "$project": {
                "_id": 0,
                "date": 1,
                "code": "$unplanned_downtime.code",
                "code_group": "$unplanned_downtime.code_group",
                "short_text": "$unplanned_downtime.short_text",
                "minutes": {
                    "$convert": {
                        "input": "$unplanned_downtime.minutes",
                        "to": "double",
                        "onError": 0,
                        "onNull": 0,
                    }
                },
            }
        },
        {"$sort": {"date": -1}},
        {"$limit": 50},
    ]
    history = list(db[DT_COL].aggregate(hist_pipe, allowDiskUse=True))

    activities = list(
        db[WO_COL].find({"machine_id": machine_id}).sort([("timestamp", -1)]).limit(20)
    )
    recent_act = [
        {
            "work_order": a.get("work_order"),
            "operator": a.get("operator_id"),
            "process": a.get("process_name"),
            "start": _fmt_dt(a.get("work_start_time")),
            "end": _fmt_dt(a.get("work_end_time")) or "—",
            "strokes": int(a.get("stroke_count") or 0),
            "rejects": int(a.get("rejected_count") or 0),
        }
        for a in activities
    ]

    summary_row = next(
        (m for m in base["machine_summary"] if m["machine_id"] == machine_id),
        None,
    )

    return {
        "ok": True,
        "machine_id": machine_id,
        "machine_info": {
            "machine_id": machine_id,
            "process": info.get("process_name") or (summary_row or {}).get("process"),
            "operator": info.get("operator_id") or (summary_row or {}).get("operator"),
            "work_order": info.get("work_order")
            or (summary_row or {}).get("work_order"),
            "work_type": info.get("work_type") or "—",
            "status": (summary_row or {}).get("status", "Idle"),
        },
        "kpis": base["kpis"],
        "time_distribution": base["time_distribution"],
        "stroke_trend": {
            "categories": [r["_id"] for r in stroke_rows],
            "data": [int(r.get("strokes") or 0) for r in stroke_rows],
        },
        "downtime_reasons": base["downtime_reasons"],
        "unplanned_history": history,
        "recent_activities": recent_act,
        "rejected_count": base["kpis"].get("total_rejected_count", 0),
        "generated_at": base["generated_at"],
    }


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


@mongo_login_required
def press_machine_dashboard(request):
    """Render press machine dashboard page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    today = calendar_today().strftime("%Y-%m-%d")
    return render(
        request,
        "pressmachine/dashboard.html",
        {"default_date": today, "plant_code": plant_code},
    )


@mongo_login_required
def press_machine_detail(request, machine_id: str):
    """Render press machine detail page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    today = calendar_today().strftime("%Y-%m-%d")
    return render(
        request,
        "pressmachine/machine_detail.html",
        {
            "machine_id": machine_id,
            "default_date": today,
            "plant_code": plant_code,
        },
    )


@mongo_login_required
@require_GET
def press_machine_api_filters(request):
    """Return filter options for press machine dashboard."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"ok": False, "error": "Not authenticated"}, status=401)
    try:
        db = get_db_connection_machine(plant_code)
        f = _get_filters(request)
        rows = list(
            db[WO_COL].aggregate(_pipeline_filter_options(f), allowDiskUse=True)
        )
        opts = rows[0] if rows else {}
        machines = sorted([m for m in (opts.get("machines") or []) if m])
        processes = sorted([p for p in (opts.get("processes") or []) if p])
        work_orders = sorted([w for w in (opts.get("work_orders") or []) if w])[:200]
        shift_options = get_shift_options(plant_code)
        return JsonResponse(
            {
                "ok": True,
                "machines": machines,
                "processes": processes,
                "work_orders": work_orders,
                "shift_options": shift_options,
            }
        )
    except Exception as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=500)


@mongo_login_required
@require_GET
def press_machine_api_dashboard(request):
    """Return press machine dashboard JSON payload."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"ok": False, "error": "Not authenticated"}, status=401)
    try:
        db = get_db_connection_machine(plant_code)
        f = _get_filters(request)
        payload = _build_dashboard_payload(db, f, plant_code)
        return JsonResponse(payload)
    except Exception as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=500)


@mongo_login_required
@require_GET
def press_machine_api_detail(request, machine_id: str):
    """Return press machine detail JSON payload."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"ok": False, "error": "Not authenticated"}, status=401)
    try:
        db = get_db_connection_machine(plant_code)
        f = _get_filters(request)
        payload = _build_detail_payload(db, machine_id, f, plant_code)
        return JsonResponse(payload)
    except Exception as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=500)


@mongo_login_required
@require_GET
def press_machine_api_export(request):
    """CSV export (Excel-friendly). format=csv|pdf — pdf returns printable HTML."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"ok": False, "error": "Not authenticated"}, status=401)

    fmt = (request.GET.get("format") or "csv").lower()
    try:
        db = get_db_connection_machine(plant_code)
        f = _get_filters(request)
        data = _build_dashboard_payload(db, f, plant_code)
    except Exception as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=500)

    if fmt == "pdf":
        return render(
            request,
            "pressmachine/export_pdf.html",
            {
                "report_date": data["filters"]["date"],
                "generated_at": data["generated_at"],
                "rows": data["machine_summary"],
            },
        )

    # CSV / Excel
    buf = io.StringIO()
    write_csv(
        buf,
        [
            "Machine ID",
            "Process",
            "Operator",
            "Work Order",
            "Status",
            "Stroke Count",
            "Running Time",
            "Idle Time",
            "Downtime",
            "Unplanned Downtime",
            "Rejected",
            "Efficiency %",
        ],
        [
            [
                r["machine_id"],
                r["process"],
                r["operator"],
                r["work_order"],
                r["status"],
                r["stroke_count"],
                r["running_time"],
                r["idle_time"],
                r["downtime"],
                r["unplanned_downtime"],
                r["rejected_count"],
                r["efficiency"],
            ]
            for r in data["machine_summary"]
        ],
    )
    resp = HttpResponse(buf.getvalue(), content_type="text/csv")
    resp["Content-Disposition"] = (
        f'attachment; filename="press_machine_{f["date"]}.csv"'
    )
    return resp
