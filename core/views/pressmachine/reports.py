"""Press Production Reports from work_order_entry (CSP-safe AJAX)."""

# pylint: disable=too-many-lines

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any, Callable

from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required
from core.views.pressmachine import wo_utils as wu

REPORT_KEYS = (
    "production_single_day",
    "production_part_stroke",
    "production_part_date",
    "production_machine_part",
    "production_part_spm",
    "production_hour_stroke",
    "cycle",
    "work",
    "workorder_plan",
    "workflow",
    "performance",
    "consumption",
    "insights",
    "comparative",
)

REPORT_LABELS = {
    "production_single_day": "Single Day Production Quantity",
    "production_part_stroke": "Part Wise Stroke",
    "production_part_date": "Part Qty Date Wise",
    "production_machine_part": "Machine Part Wise",
    "production_part_spm": "Part SPM",
    "production_hour_stroke": "Part Qty Hour Wise Stroke",
    "cycle": "Cycle Report",
    "work": "Work Report",
    "workorder_plan": "Workorder Plan Report",
    "workflow": "Work Flow Report",
    "performance": "Work Performance Report",
    "consumption": "Work Consumption Report",
    "insights": "Production Insights Report",
    "comparative": "Comparative Analysis",
}


def _get_filters(request) -> dict[str, Any]:
    today = datetime.now(wu.IST).date()
    from_date = wu.parse_date(request.GET.get("from_date")) or today
    to_date = wu.parse_date(request.GET.get("to_date")) or from_date
    shift = (request.GET.get("shift") or "ALL").strip()
    machine = (request.GET.get("machine") or "").strip()
    work_order = (request.GET.get("work_order") or "").strip()
    employee = (request.GET.get("employee") or "").strip()
    process = (request.GET.get("process") or "").strip()
    report = (request.GET.get("report") or "production_single_day").strip()
    if report not in REPORT_KEYS:
        report = "production_single_day"
    start, end = wu.date_range_bounds(from_date, to_date, shift)
    start_n, end_n = wu.naive_bounds(start, end)
    return {
        "from_date": from_date.strftime("%Y-%m-%d"),
        "to_date": to_date.strftime("%Y-%m-%d"),
        "shift": shift,
        "machine": machine,
        "work_order": work_order,
        "employee": employee,
        "process": process,
        "report": report,
        "start": start,
        "end": end,
        "start_n": start_n,
        "end_n": end_n,
    }


def _col(db):
    return db[wu.WO_COL]


def _agg(col, pipeline: list[dict]) -> list[dict]:
    try:
        return list(
            col.aggregate(
                pipeline,
                allowDiskUse=True,
                maxTimeMS=wu.QUERY_MAX_TIME_MS,
            )
        )
    except Exception:
        return []


def _prod_expr() -> dict:
    return {
        "$ifNull": [
            "$work_order_count",
            {"$ifNull": ["$stroke_count", 0]},
        ]
    }


def _planned_expr() -> dict:
    return {
        "$ifNull": [
            "$planned_qty",
            {"$ifNull": ["$work_order_qty", 0]},
        ]
    }


def _rows_production_single_day(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": {
                    "date": {
                        "$dateToString": {
                            "format": "%d-%m-%Y",
                            "date": {"$ifNull": ["$timestamp", "$work_start_time"]},
                        }
                    },
                    "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                    "work": "$work_order",
                    "employee": "$operator_id",
                },
                "planned": {"$sum": _planned_expr()},
                "production": {"$sum": _prod_expr()},
                "rejected": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
                "reworked": {"$sum": {"$ifNull": ["$reworked_count", 0]}},
                "verified": {"$sum": {"$ifNull": ["$verified_count", 0]}},
            }
        },
        {"$sort": {"_id.date": 1, "_id.machine": 1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Date",
        "Machine Name",
        "Work Name",
        "Employee Name",
        "Planned Quantity",
        "Production Quantity",
        "Rejected Quantity",
        "Reworked Quantity",
        "Verified Count",
        "Difference Count",
    ]
    rows: list[list] = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        prod = wu.num(doc.get("production"))
        verified = wu.num(doc.get("verified"))
        rows.append(
            [
                idx,
                key.get("date") or "-",
                key.get("machine") or "-",
                key.get("work") or "-",
                key.get("employee") or "-",
                int(wu.num(doc.get("planned"))),
                int(prod),
                wu.dash_or_num(doc.get("rejected")),
                wu.dash_or_num(doc.get("reworked")),
                int(verified),
                int(prod - verified),
            ]
        )
    return headers, rows


def _rows_production_part_stroke(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": {
                    "work": "$work_order",
                    "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                },
                "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "production": {"$sum": _prod_expr()},
                "rejected": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
                "orders": {"$sum": 1},
            }
        },
        {"$sort": {"strokes": -1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Work Name",
        "Machine Name",
        "Stroke Count",
        "Production Quantity",
        "Rejected Quantity",
        "Entries",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        rows.append(
            [
                idx,
                key.get("work") or "-",
                key.get("machine") or "-",
                int(wu.num(doc.get("strokes"))),
                int(wu.num(doc.get("production"))),
                wu.dash_or_num(doc.get("rejected")),
                int(wu.num(doc.get("orders"))),
            ]
        )
    return headers, rows


def _rows_production_part_date(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": {
                    "date": {
                        "$dateToString": {
                            "format": "%d-%m-%Y",
                            "date": {"$ifNull": ["$timestamp", "$work_start_time"]},
                        }
                    },
                    "work": "$work_order",
                },
                "planned": {"$sum": _planned_expr()},
                "production": {"$sum": _prod_expr()},
                "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "rejected": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
            }
        },
        {"$sort": {"_id.date": 1, "_id.work": 1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Date",
        "Work Name",
        "Planned Quantity",
        "Production Quantity",
        "Stroke Count",
        "Rejected Quantity",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        rows.append(
            [
                idx,
                key.get("date") or "-",
                key.get("work") or "-",
                int(wu.num(doc.get("planned"))),
                int(wu.num(doc.get("production"))),
                int(wu.num(doc.get("strokes"))),
                wu.dash_or_num(doc.get("rejected")),
            ]
        )
    return headers, rows


def _rows_production_machine_part(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": {
                    "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                    "work": "$work_order",
                },
                "planned": {"$sum": _planned_expr()},
                "production": {"$sum": _prod_expr()},
                "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "rejected": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
                "run_sec": {"$sum": {"$ifNull": ["$running_duration", 0]}},
            }
        },
        {"$sort": {"_id.machine": 1, "_id.work": 1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Machine Name",
        "Work Name",
        "Planned Quantity",
        "Production Quantity",
        "Stroke Count",
        "Rejected Quantity",
        "Running Duration",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        rows.append(
            [
                idx,
                key.get("machine") or "-",
                key.get("work") or "-",
                int(wu.num(doc.get("planned"))),
                int(wu.num(doc.get("production"))),
                int(wu.num(doc.get("strokes"))),
                wu.dash_or_num(doc.get("rejected")),
                wu.fmt_duration(wu.to_seconds(doc.get("run_sec"))),
            ]
        )
    return headers, rows


def _rows_production_part_spm(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": {
                    "work": "$work_order",
                    "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                },
                "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "run_sec": {"$sum": {"$ifNull": ["$running_duration", 0]}},
                "production": {"$sum": _prod_expr()},
            }
        },
        {"$sort": {"_id.work": 1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Work Name",
        "Machine Name",
        "Stroke Count",
        "Running Duration",
        "SPM",
        "Production Quantity",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        strokes = wu.num(doc.get("strokes"))
        run_sec = wu.to_seconds(doc.get("run_sec"))
        run_min = run_sec / 60.0 if run_sec > 0 else 0.0
        spm = round(strokes / run_min, 2) if run_min > 0 else 0.0
        rows.append(
            [
                idx,
                key.get("work") or "-",
                key.get("machine") or "-",
                int(strokes),
                wu.fmt_duration(run_sec),
                spm,
                int(wu.num(doc.get("production"))),
            ]
        )
    return headers, rows


def _rows_production_hour_stroke(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": {
                    "date": {
                        "$dateToString": {
                            "format": "%d-%m-%Y",
                            "date": {"$ifNull": ["$timestamp", "$work_start_time"]},
                        }
                    },
                    "hour": {
                        "$dateToString": {
                            "format": "%H:00",
                            "date": {"$ifNull": ["$timestamp", "$work_start_time"]},
                        }
                    },
                    "work": "$work_order",
                },
                "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "production": {"$sum": _prod_expr()},
            }
        },
        {"$sort": {"_id.date": 1, "_id.hour": 1, "_id.work": 1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Date",
        "Hour",
        "Work Name",
        "Stroke Count",
        "Production Quantity",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        rows.append(
            [
                idx,
                key.get("date") or "-",
                key.get("hour") or "-",
                key.get("work") or "-",
                int(wu.num(doc.get("strokes"))),
                int(wu.num(doc.get("production"))),
            ]
        )
    return headers, rows


def _rows_cycle(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$project": {
                "date": {
                    "$dateToString": {
                        "format": "%d-%m-%Y",
                        "date": {"$ifNull": ["$timestamp", "$work_start_time"]},
                    }
                },
                "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                "work": "$work_order",
                "employee": "$operator_id",
                "work_type": "$work_type",
                "strokes": {"$ifNull": ["$stroke_count", 0]},
                "work_duration": 1,
                "running_duration": 1,
                "idle_duration": 1,
                "downtime_duration": 1,
            }
        },
        {"$sort": {"date": 1, "machine": 1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Date",
        "Machine Name",
        "Work Name",
        "Employee",
        "Work Type",
        "Strokes",
        "Work Duration",
        "Running",
        "Idle",
        "Downtime",
        "Cycle Time (s)",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        work_sec = wu.to_seconds(doc.get("work_duration"))
        strokes = wu.num(doc.get("strokes"))
        cycle = round(work_sec / strokes, 2) if strokes > 0 else 0.0
        rows.append(
            [
                idx,
                doc.get("date") or "-",
                doc.get("machine") or "-",
                doc.get("work") or "-",
                doc.get("employee") or "-",
                doc.get("work_type") or "-",
                int(strokes),
                wu.fmt_duration(work_sec),
                wu.fmt_duration(wu.to_seconds(doc.get("running_duration"))),
                wu.fmt_duration(wu.to_seconds(doc.get("idle_duration"))),
                wu.fmt_duration(wu.to_seconds(doc.get("downtime_duration"))),
                cycle,
            ]
        )
    return headers, rows


def _rows_work(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$project": {
                "date": {
                    "$dateToString": {
                        "format": "%d-%m-%Y %H:%M",
                        "date": {"$ifNull": ["$timestamp", "$work_start_time"]},
                    }
                },
                "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                "work": "$work_order",
                "process": "$process_name",
                "employee": "$operator_id",
                "planned": _planned_expr(),
                "production": _prod_expr(),
                "rejected": {"$ifNull": ["$rejected_count", 0]},
                "strokes": {"$ifNull": ["$stroke_count", 0]},
                "work_type": "$work_type",
                "ref": "$reference_id",
            }
        },
        {"$sort": {"date": -1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Date Time",
        "Machine Name",
        "Work Name",
        "Process",
        "Employee",
        "Planned",
        "Production",
        "Rejected",
        "Strokes",
        "Work Type",
        "Reference",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        rows.append(
            [
                idx,
                doc.get("date") or "-",
                doc.get("machine") or "-",
                doc.get("work") or "-",
                doc.get("process") or "-",
                doc.get("employee") or "-",
                int(wu.num(doc.get("planned"))),
                int(wu.num(doc.get("production"))),
                wu.dash_or_num(doc.get("rejected")),
                int(wu.num(doc.get("strokes"))),
                doc.get("work_type") or "-",
                doc.get("ref") if doc.get("ref") is not None else "-",
            ]
        )
    return headers, rows


def _rows_workorder_plan(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": "$work_order",
                "planned": {"$sum": _planned_expr()},
                "production": {"$sum": _prod_expr()},
                "rejected": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
                "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "machines": {
                    "$addToSet": {"$ifNull": ["$machine_name", "$machine_id"]}
                },
            }
        },
        {"$sort": {"_id": 1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Work Order",
        "Machines",
        "Planned Quantity",
        "Production Quantity",
        "Balance",
        "Achievement %",
        "Rejected",
        "Strokes",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        planned = wu.num(doc.get("planned"))
        prod = wu.num(doc.get("production"))
        bal = planned - prod
        pct = round((prod / planned) * 100, 1) if planned > 0 else 0.0
        machines = ", ".join(str(m) for m in (doc.get("machines") or []) if m)
        rows.append(
            [
                idx,
                doc.get("_id") or "-",
                machines or "-",
                int(planned),
                int(prod),
                int(bal),
                pct,
                wu.dash_or_num(doc.get("rejected")),
                int(wu.num(doc.get("strokes"))),
            ]
        )
    return headers, rows


def _rows_workflow(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": {
                    "process": "$process_name",
                    "work": "$work_order",
                    "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                },
                "production": {"$sum": _prod_expr()},
                "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "orders": {"$sum": 1},
                "run_sec": {"$sum": {"$ifNull": ["$running_duration", 0]}},
            }
        },
        {"$sort": {"_id.process": 1, "_id.work": 1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Process",
        "Work Name",
        "Machine Name",
        "Entries",
        "Production",
        "Strokes",
        "Running Duration",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        rows.append(
            [
                idx,
                key.get("process") or "-",
                key.get("work") or "-",
                key.get("machine") or "-",
                int(wu.num(doc.get("orders"))),
                int(wu.num(doc.get("production"))),
                int(wu.num(doc.get("strokes"))),
                wu.fmt_duration(wu.to_seconds(doc.get("run_sec"))),
            ]
        )
    return headers, rows


def _rows_performance(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": {
                    "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                    "employee": "$operator_id",
                },
                "planned": {"$sum": _planned_expr()},
                "production": {"$sum": _prod_expr()},
                "rejected": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
                "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "run_sec": {"$sum": {"$ifNull": ["$running_duration", 0]}},
                "idle_sec": {"$sum": {"$ifNull": ["$idle_duration", 0]}},
                "down_sec": {"$sum": {"$ifNull": ["$downtime_duration", 0]}},
            }
        },
        {"$sort": {"production": -1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Machine Name",
        "Employee",
        "Planned",
        "Production",
        "Rejected",
        "Strokes",
        "Efficiency %",
        "Running",
        "Idle",
        "Downtime",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        planned = wu.num(doc.get("planned"))
        prod = wu.num(doc.get("production"))
        eff = round((prod / planned) * 100, 1) if planned > 0 else 0.0
        rows.append(
            [
                idx,
                key.get("machine") or "-",
                key.get("employee") or "-",
                int(planned),
                int(prod),
                wu.dash_or_num(doc.get("rejected")),
                int(wu.num(doc.get("strokes"))),
                eff,
                wu.fmt_duration(wu.to_seconds(doc.get("run_sec"))),
                wu.fmt_duration(wu.to_seconds(doc.get("idle_sec"))),
                wu.fmt_duration(wu.to_seconds(doc.get("down_sec"))),
            ]
        )
    return headers, rows


def _rows_consumption(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": {
                    "work": "$work_order",
                    "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                },
                "production": {"$sum": _prod_expr()},
                "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "rejected": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
                "work_sec": {"$sum": {"$ifNull": ["$work_duration", 0]}},
                "run_sec": {"$sum": {"$ifNull": ["$running_duration", 0]}},
            }
        },
        {"$sort": {"production": -1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Work Name",
        "Machine Name",
        "Production",
        "Strokes",
        "Rejected",
        "Work Duration",
        "Running Duration",
        "Stroke / Hour",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        strokes = wu.num(doc.get("strokes"))
        run_sec = wu.to_seconds(doc.get("run_sec"))
        run_hr = run_sec / 3600.0 if run_sec > 0 else 0.0
        sph = round(strokes / run_hr, 1) if run_hr > 0 else 0.0
        rows.append(
            [
                idx,
                key.get("work") or "-",
                key.get("machine") or "-",
                int(wu.num(doc.get("production"))),
                int(strokes),
                wu.dash_or_num(doc.get("rejected")),
                wu.fmt_duration(wu.to_seconds(doc.get("work_sec"))),
                wu.fmt_duration(run_sec),
                sph,
            ]
        )
    return headers, rows


def _rows_insights(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": {"$ifNull": ["$machine_name", "$machine_id"]},
                "planned": {"$sum": _planned_expr()},
                "production": {"$sum": _prod_expr()},
                "rejected": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
                "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "orders": {"$sum": 1},
                "run_sec": {"$sum": {"$ifNull": ["$running_duration", 0]}},
                "idle_sec": {"$sum": {"$ifNull": ["$idle_duration", 0]}},
                "down_sec": {"$sum": {"$ifNull": ["$downtime_duration", 0]}},
            }
        },
        {"$sort": {"_id": 1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Machine Name",
        "Entries",
        "Planned",
        "Production",
        "Rejected",
        "Strokes",
        "Achievement %",
        "Running",
        "Idle",
        "Downtime",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        planned = wu.num(doc.get("planned"))
        prod = wu.num(doc.get("production"))
        pct = round((prod / planned) * 100, 1) if planned > 0 else 0.0
        rows.append(
            [
                idx,
                doc.get("_id") or "-",
                int(wu.num(doc.get("orders"))),
                int(planned),
                int(prod),
                wu.dash_or_num(doc.get("rejected")),
                int(wu.num(doc.get("strokes"))),
                pct,
                wu.fmt_duration(wu.to_seconds(doc.get("run_sec"))),
                wu.fmt_duration(wu.to_seconds(doc.get("idle_sec"))),
                wu.fmt_duration(wu.to_seconds(doc.get("down_sec"))),
            ]
        )
    return headers, rows


def _rows_comparative(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wu.build_wo_match(f)},
        {
            "$group": {
                "_id": {
                    "date": {
                        "$dateToString": {
                            "format": "%d-%m-%Y",
                            "date": {"$ifNull": ["$timestamp", "$work_start_time"]},
                        }
                    },
                    "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                },
                "planned": {"$sum": _planned_expr()},
                "production": {"$sum": _prod_expr()},
                "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                "rejected": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
            }
        },
        {"$sort": {"_id.date": 1, "_id.machine": 1}},
        {"$limit": wu.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Date",
        "Machine Name",
        "Planned",
        "Production",
        "Variance",
        "Strokes",
        "Rejected",
        "Achievement %",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        planned = wu.num(doc.get("planned"))
        prod = wu.num(doc.get("production"))
        pct = round((prod / planned) * 100, 1) if planned > 0 else 0.0
        rows.append(
            [
                idx,
                key.get("date") or "-",
                key.get("machine") or "-",
                int(planned),
                int(prod),
                int(prod - planned),
                int(wu.num(doc.get("strokes"))),
                wu.dash_or_num(doc.get("rejected")),
                pct,
            ]
        )
    return headers, rows


_BUILDERS: dict[str, Callable] = {
    "production_single_day": _rows_production_single_day,
    "production_part_stroke": _rows_production_part_stroke,
    "production_part_date": _rows_production_part_date,
    "production_machine_part": _rows_production_machine_part,
    "production_part_spm": _rows_production_part_spm,
    "production_hour_stroke": _rows_production_hour_stroke,
    "cycle": _rows_cycle,
    "work": _rows_work,
    "workorder_plan": _rows_workorder_plan,
    "workflow": _rows_workflow,
    "performance": _rows_performance,
    "consumption": _rows_consumption,
    "insights": _rows_insights,
    "comparative": _rows_comparative,
}


def _build_report(col, f: dict) -> tuple[list[str], list[list], str]:
    key = f["report"]
    builder = _BUILDERS.get(key, _rows_production_single_day)
    headers, rows = builder(col, f)
    return headers, rows, REPORT_LABELS.get(key, key)


@mongo_login_required
@require_GET
def press_reports_page(request):
    """Render Press Production Reports shell page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    today = datetime.now(wu.IST).date().strftime("%Y-%m-%d")
    return render(
        request,
        "pressmachine/reports.html",
        {
            "default_from_date": today,
            "default_to_date": today,
            "report_labels": REPORT_LABELS,
        },
    )


@mongo_login_required
@require_GET
def press_reports_api_filters(request):
    """Distinct filter options from work_order_entry."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "No plant"}, status=401)
    db = get_db_connection_machine(plant_code)
    col = _col(db)
    f = _get_filters(request)
    match = wu.build_wo_match(
        {
            **f,
            "machine": "",
            "work_order": "",
            "employee": "",
            "process": "",
        }
    )
    machines = sorted(
        {
            str(v)
            for v in (
                list(col.distinct("machine_name", match))
                + list(col.distinct("machine_id", match))
            )
            if v
        }
    )
    work_orders = sorted(str(v) for v in col.distinct("work_order", match) if v)
    employees = sorted(str(v) for v in col.distinct("operator_id", match) if v)
    processes = sorted(str(v) for v in col.distinct("process_name", match) if v)
    return JsonResponse(
        {
            "machines": machines,
            "work_orders": work_orders,
            "employees": employees,
            "processes": processes,
        }
    )


@mongo_login_required
@require_GET
def press_reports_api_data(request):
    """JSON rows for selected press report."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "No plant"}, status=401)
    db = get_db_connection_machine(plant_code)
    f = _get_filters(request)
    headers, rows, title = _build_report(_col(db), f)
    return JsonResponse(
        {
            "ok": True,
            "title": title,
            "report": f["report"],
            "filters": {
                "from_date": f["from_date"],
                "to_date": f["to_date"],
                "shift": f["shift"],
                "machine": f["machine"],
                "work_order": f["work_order"],
                "employee": f["employee"],
            },
            "headers": headers,
            "rows": rows,
            "count": len(rows),
        }
    )


@mongo_login_required
@require_GET
def press_reports_api_export(request):
    """CSV download for selected press report."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "No plant"}, status=401)
    db = get_db_connection_machine(plant_code)
    f = _get_filters(request)
    headers, rows, title = _build_report(_col(db), f)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    safe = title.replace(" ", "_").lower()
    response = HttpResponse(buf.getvalue(), content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="press_{safe}.csv"'
    return response
