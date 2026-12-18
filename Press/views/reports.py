"""Press Production Reports from work_order_entry (CSP-safe AJAX)."""

# pylint: disable=too-many-lines

from __future__ import annotations

import io
from collections import defaultdict
from datetime import datetime, time, timedelta
from typing import Any, Callable

from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required

from . import wo_utils

REPORT_KEYS = (
    "production",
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
    "production": "Production Report",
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

# Production sub-reports rendered as Highcharts (not DataTables)
PRODUCTION_CHART_KEYS = frozenset(
    {
        "production_single_day",
        "production_part_date",
        "production_hour_stroke",
        "production_machine_part",
        "production_part_stroke",
        "production_part_spm",
    }
)


def _get_filters(request) -> dict[str, Any]:
    plant_code = (request.session.get("plant_code") or "").strip()
    today = wo_utils.production_day(plant_code=plant_code)
    report = (request.GET.get("report") or "production").strip()
    if report not in REPORT_KEYS:
        report = "production_single_day"

    if report == "cycle":
        day = wo_utils.parse_date(request.GET.get("date")) or today
        from_date = to_date = day
    else:
        from_date = wo_utils.parse_date(request.GET.get("from_date")) or today
        to_date = wo_utils.parse_date(request.GET.get("to_date")) or from_date

    shift = (request.GET.get("shift") or "ALL").strip()
    machine = (request.GET.get("machine") or "").strip()
    work_order = (request.GET.get("work_order") or "").strip()
    employee = (request.GET.get("employee") or "").strip()
    process = (request.GET.get("process") or request.GET.get("part") or "").strip()
    from_time = (request.GET.get("from_time") or "00:00").strip()[:5]
    to_time = (request.GET.get("to_time") or "23:59").strip()[:5]
    work_status = (request.GET.get("work_status") or "").strip()
    handling = (request.GET.get("handling") or "with").strip().lower()
    comparison1 = (request.GET.get("comparison1") or "Operator").strip()
    comparison2 = (request.GET.get("comparison2") or "Loss").strip()
    start, end = wo_utils.date_range_bounds(
        from_date, to_date, shift, plant_code=plant_code
    )
    start_n, end_n = wo_utils.naive_bounds(start, end)
    return {
        "from_date": from_date.strftime("%Y-%m-%d"),
        "to_date": to_date.strftime("%Y-%m-%d"),
        "shift": shift,
        "machine": machine,
        "work_order": work_order,
        "employee": employee,
        "process": process,
        "from_time": from_time,
        "to_time": to_time,
        "work_status": work_status,
        "handling": handling,
        "comparison1": comparison1,
        "comparison2": comparison2,
        "report": report,
        "start": start,
        "end": end,
        "start_n": start_n,
        "end_n": end_n,
        "plant_code": plant_code,
    }


def _col(db):
    return db[wo_utils.WO_COL]


def _agg(col, pipeline: list[dict]) -> list[dict]:
    try:
        return list(
            col.aggregate(
                pipeline,
                allowDiskUse=True,
                maxTimeMS=wo_utils.QUERY_MAX_TIME_MS,
            )
        )
    except Exception:
        return []


def _prod_expr() -> dict:
    """Production qty = work_order_count."""
    return {"$ifNull": ["$work_order_count", 0]}


def _planned_expr() -> dict:
    """Planned qty = planned_qty."""
    return {"$ifNull": ["$planned_qty", 0]}


def _part_expr() -> dict:
    """Part name = old_material (fallback process_name)."""
    return {"$ifNull": ["$old_material", {"$ifNull": ["$process_name", "-"]}]}


def _emp_name_expr() -> dict:
    return {
        "$ifNull": [
            "$employee_name",
            {"$ifNull": ["$operator_name", "$operator_id"]},
        ]
    }


def _emp_code_expr() -> dict:
    return {"$ifNull": ["$employee_code", "$operator_id"]}


def _emp_display(name: Any, code: Any = None) -> str:
    """Prefer employee name; if missing, show code. Never both."""
    blank = {"", "-", "None", "null", "NONE"}
    n = str(name or "").strip()
    c = str(code or "").strip()
    if n and n not in blank:
        return n
    if c and c not in blank:
        return c
    return "-"


def _fmt_hms(secs: float) -> str:
    total = max(0, int(round(secs or 0)))
    hours, rem = divmod(total, 3600)
    mins, sec = divmod(rem, 60)
    return f"{hours:02d}:{mins:02d}:{sec:02d}"


def _fmt_hhmm(secs: float) -> str:
    total = max(0, int(round(secs or 0)))
    hours, rem = divmod(total, 3600)
    mins = rem // 60
    return f"{hours:02d}:{mins:02d}"


def _fmt_dt(value: Any) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=wo_utils.IST)
        else:
            dt = dt.astimezone(wo_utils.IST)
        return dt.strftime("%d-%m-%Y %H:%M:%S")
    text = str(value).strip()
    return text or "-"


def _work_display(work: Any, code: Any = None) -> str:
    wo = str(work or "").strip()
    c = str(code or "").strip()
    if not wo:
        return "-"
    if c and c not in ("-", "None", "null"):
        return f"{wo} ({c})"
    return wo


def _status_of(doc: dict) -> str:
    raw = (
        doc.get("work_status")
        or doc.get("status")
        or doc.get("work_type")
        or "PRODUCTION"
    )
    return str(raw).strip().upper() or "PRODUCTION"


def _rows_production_single_day(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wo_utils.build_match(f)},
        {
            "$project": {
                "_id": 1,
                "date": {
                    "$dateToString": {
                        "format": "%d-%m-%Y %H:%M:%S",
                        "date": "$work_start_time",
                        "timezone": "Asia/Kolkata",
                    }
                },
                "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                "work": "$work_order",
                "employee": _emp_name_expr(),
                "planned": _planned_expr(),
                "production": _prod_expr(),
                "rejected": {"$ifNull": ["$rejected_count", 0]},
                "reworked": {"$ifNull": ["$reworked_count", 0]},
                "verified": {"$ifNull": ["$verified_count", 0]},
            }
        },
        {"$sort": {"date": 1, "machine": 1, "_id": 1}},
        {"$limit": wo_utils.MAX_ROWS},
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

    rows = []

    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        planned = wo_utils.num(doc.get("planned"))
        production = wo_utils.num(doc.get("production"))
        verified = wo_utils.num(doc.get("verified"))

        rows.append(
            [
                idx,
                doc.get("date") or "-",
                doc.get("machine") or "-",
                doc.get("work") or "-",
                _emp_display(doc.get("employee")),
                int(planned),
                int(production),
                wo_utils.dash_or_num(doc.get("rejected")),
                wo_utils.dash_or_num(doc.get("reworked")),
                int(verified),
                int(planned - production),
            ]
        )

    return headers, rows


def _rows_production_part_stroke(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wo_utils.build_wo_match(f)},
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
        {"$limit": wo_utils.MAX_ROWS},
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
                int(wo_utils.num(doc.get("strokes"))),
                int(wo_utils.num(doc.get("production"))),
                wo_utils.dash_or_num(doc.get("rejected")),
                int(wo_utils.num(doc.get("orders"))),
            ]
        )
    return headers, rows


def _rows_production_part_date(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wo_utils.build_wo_match(f)},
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
        {"$limit": wo_utils.MAX_ROWS},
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
                int(wo_utils.num(doc.get("planned"))),
                int(wo_utils.num(doc.get("production"))),
                int(wo_utils.num(doc.get("strokes"))),
                wo_utils.dash_or_num(doc.get("rejected")),
            ]
        )
    return headers, rows


def _rows_production_machine_part(col, f: dict) -> tuple[list[str], list[list]]:
    # Stroke count comes directly from machine_status using selected date range.
    db = col.database
    stroke_map = wo_utils.get_ms_stroke_map(
        db,
        f.get("start"),
        f.get("end"),
        f.get("machine", ""),
    )

    # Production details continue to come from work_order_entry.
    pipeline = [
        {"$match": wo_utils.build_wo_match(f)},
        {
            "$group": {
                "_id": {"$ifNull": ["$machine_name", "$machine_id"]},
                "work_orders": {"$addToSet": "$work_order"},
                "planned": {"$sum": _planned_expr()},
                "production": {"$sum": _prod_expr()},
                "rejected": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
                "run_sec": {"$sum": {"$ifNull": ["$running_duration", 0]}},
            }
        },
        {"$sort": {"_id": 1}},
        {"$limit": wo_utils.MAX_ROWS},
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
        machine = str(doc.get("_id") or "-").strip()

        work_orders = sorted(
            str(work).strip() for work in (doc.get("work_orders") or []) if work
        )

        rows.append(
            [
                idx,
                machine,
                ", ".join(work_orders) or "-",
                int(wo_utils.num(doc.get("planned"))),
                int(wo_utils.num(doc.get("production"))),
                # Machine-level stroke total from machine_status.
                int(stroke_map.get(machine, 0)),
                wo_utils.dash_or_num(doc.get("rejected")),
                wo_utils.fmt_duration(wo_utils.to_seconds(doc.get("run_sec"))),
            ]
        )

    return headers, rows


def _rows_production_part_spm(col, f: dict) -> tuple[list[str], list[list]]:
    db = col.database

    print("\n========== PART SPM DEBUG START ==========")

    # --------------------------------------------------
    # 1. Selected filters
    # --------------------------------------------------
    machine_filter = (f.get("machine") or "").strip()
    start = f.get("start")
    end = f.get("end")

    print("Machine Filter :", repr(machine_filter))
    print("Start Date      :", start)
    print("End Date        :", end)

    # --------------------------------------------------
    # 2. Get stroke count from machine_status
    # --------------------------------------------------
    stroke_map = wo_utils.get_ms_stroke_map(
        db,
        start,
        end,
        machine_filter,
    )

    print("Stroke Map      :", stroke_map)
    print("Total Strokes   :", sum(stroke_map.values()))

    # --------------------------------------------------
    # 3. Get running duration and production
    #    from work_order_entry
    # --------------------------------------------------
    pipeline = [
        {"$match": wo_utils.build_wo_match(f)},
        {
            "$group": {
                "_id": {
                    "work": "$work_order",
                    "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                },
                "run_sec": {"$sum": {"$ifNull": ["$running_duration", 0]}},
                "production": {"$sum": _prod_expr()},
            }
        },
        {"$sort": {"_id.work": 1}},
        {"$limit": wo_utils.MAX_ROWS},
    ]

    wo_data = _agg(col, pipeline)

    print("Work Order Groups:", len(wo_data))

    # --------------------------------------------------
    # 4. Table headers
    # --------------------------------------------------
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

    # --------------------------------------------------
    # 5. Calculate SPM
    # --------------------------------------------------
    for idx, doc in enumerate(wo_data, start=1):

        key = doc.get("_id") or {}

        work = key.get("work") or "-"
        machine = str(key.get("machine") or "-").strip()

        # Machine-wise strokes from machine_status
        strokes = int(stroke_map.get(machine, 0))

        # Running duration from work_order_entry
        run_sec = wo_utils.to_seconds(doc.get("run_sec"))

        run_min = run_sec / 60.0 if run_sec > 0 else 0.0

        # SPM calculation
        spm = round(strokes / run_min, 2) if run_min > 0 else 0.0

        production = int(wo_utils.num(doc.get("production")))

        print(
            f"ROW {idx} | "
            f"Work={work} | "
            f"Machine={machine} | "
            f"Strokes={strokes} | "
            f"RunSec={run_sec} | "
            f"RunMin={run_min:.2f} | "
            f"SPM={spm} | "
            f"Production={production}"
        )

        rows.append(
            [
                idx,
                work,
                machine,
                strokes,
                wo_utils.fmt_duration(run_sec),
                spm,
                production,
            ]
        )

    print("Final Rows      :", len(rows))
    print("========== PART SPM DEBUG END ==========\n")

    return headers, rows


def _rows_production_hour_stroke(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wo_utils.build_wo_match(f)},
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
        {"$limit": wo_utils.MAX_ROWS},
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
                int(wo_utils.num(doc.get("strokes"))),
                int(wo_utils.num(doc.get("production"))),
            ]
        )
    return headers, rows


def _rows_cycle(col, f: dict) -> tuple[list[str], list[list]]:
    match = wo_utils.build_wo_match(f)
    pipeline = [
        {"$match": match},
        {
            "$project": {
                "work_start_time": 1,
                "work_end_time": 1,
                "timestamp": 1,
                "strokes": {"$ifNull": ["$stroke_count", 0]},
                "running_duration": 1,
                "idle_duration": 1,
                "downtime_duration": 1,
                "work_duration": 1,
                "employee": _emp_name_expr(),
            }
        },
        {"$sort": {"work_start_time": 1, "timestamp": 1}},
        {"$limit": wo_utils.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Cycle Start",
        "Cycle End",
        "Stroke No",
        "Cycle Time(HH:MM:SS)",
        "Non-Valued Cycle Time(HH:MM:SS)",
        "Employee Name",
    ]
    rows = []
    with_handling = (f.get("handling") or "with") != "without"
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        run_s = wo_utils.to_seconds(doc.get("running_duration"))
        idle_s = wo_utils.to_seconds(doc.get("idle_duration"))
        down_s = wo_utils.to_seconds(doc.get("downtime_duration"))
        work_s = wo_utils.to_seconds(doc.get("work_duration"))
        cycle_s = run_s if run_s > 0 else work_s
        non_val = idle_s + down_s
        if not with_handling:
            cycle_s = max(0.0, cycle_s - non_val)
        rows.append(
            [
                idx,
                _fmt_dt(doc.get("work_start_time") or doc.get("timestamp")),
                _fmt_dt(doc.get("work_end_time")),
                int(wo_utils.num(doc.get("strokes"))),
                _fmt_hms(cycle_s),
                _fmt_hms(non_val),
                _emp_display(doc.get("employee"), None),
            ]
        )
    return headers, rows


def _rows_work(col, f: dict) -> tuple[list[str], list[list]]:
    match = wo_utils.build_wo_match(f)
    status = (f.get("work_status") or "").strip().upper()
    pipeline = [
        {"$match": match},
        {
            "$project": {
                "date": {
                    "$dateToString": {
                        "format": "%d-%m-%Y",
                        "date": {"$ifNull": ["$timestamp", "$work_start_time"]},
                    }
                },
                "work": "$work_order",
                "work_code": {"$ifNull": ["$work_order_code", "$reference_id"]},
                "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                "employee": _emp_name_expr(),
                "employee_code": _emp_code_expr(),
                "work_status": 1,
                "status": 1,
                "work_type": 1,
                "work_start_time": 1,
                "work_end_time": 1,
                "running_duration": 1,
                "idle_duration": 1,
                "break_duration": 1,
            }
        },
        {"$sort": {"work_start_time": -1}},
        {"$limit": wo_utils.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Date",
        "Workorder Name",
        "Machine Name",
        "Employee Name",
        "Work Status",
        "Start Time",
        "End Time",
        "Production Duration",
        "Break Duration",
        "Action",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        st = _status_of(doc)
        if status and st != status:
            continue
        break_s = wo_utils.to_seconds(doc.get("break_duration"))
        if break_s <= 0:
            break_s = wo_utils.to_seconds(doc.get("idle_duration"))
        prod_s = wo_utils.to_seconds(doc.get("running_duration"))
        rows.append(
            [
                idx,
                doc.get("date") or "-",
                _work_display(doc.get("work"), doc.get("work_code")),
                doc.get("machine") or "-",
                _emp_display(doc.get("employee"), doc.get("employee_code")),
                st,
                _fmt_dt(doc.get("work_start_time")),
                _fmt_dt(doc.get("work_end_time")),
                _fmt_hms(prod_s) if prod_s > 0 else "-",
                _fmt_hms(break_s) if break_s > 0 else "-",
                "+ / -",
            ]
        )
    # re-number after status filter
    for i, row in enumerate(rows, start=1):
        row[0] = i
    return headers, rows


def _rows_workorder_plan(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wo_utils.build_wo_match(f)},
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
        {"$limit": wo_utils.MAX_ROWS},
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
        planned = wo_utils.num(doc.get("planned"))
        prod = wo_utils.num(doc.get("production"))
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
                wo_utils.dash_or_num(doc.get("rejected")),
                int(wo_utils.num(doc.get("strokes"))),
            ]
        )
    return headers, rows


def _looks_like_hms(value: Any) -> bool:
    text = str(value or "").strip()
    if not text or ":" not in text:
        return False
    parts = text.split(":")
    if len(parts) not in (2, 3):
        return False
    try:
        return all(p.strip() != "" and float(p) >= 0 for p in parts)
    except ValueError:
        return False


def _looks_like_status(value: Any) -> bool:
    text = str(value or "").strip().upper()
    if not text:
        return False
    markers = (
        "PRODUCTION",
        "SETUP",
        "SETTING",
        "TOOL",
        "IDLE",
        "COMPLETE",
        "RUNNING",
        "STOP",
    )
    return any(m in text for m in markers)


def _safe_date_display(value: Any) -> str:
    """Only format real dates — never status / duration strings."""
    if value is None or value == "":
        return "-"
    if _looks_like_hms(value) or _looks_like_status(value):
        return "-"
    if isinstance(value, datetime):
        return wo_utils.fmt_date_display(value)
    text = str(value).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return wo_utils.fmt_date_display(value)
    # DD-MM-YYYY
    if len(text) >= 10 and text[2] == "-" and text[5] == "-":
        return text[:10]
    return "-"


def _rows_workflow(col, f: dict) -> tuple[list[str], list[list]]:
    """Work Flow columns from work_order_entry real fields.

    Mapping:
    - Setting* ← setup fields, else work_start/end when work_type is setup
    - QC* ← qc_* only when name is not a duration string
    - Cycle Duration ← running_duration / work_duration
    - Expected Complete Date ← date fields only (never work_type)
    - Work Status ← work_type / status
    """
    match = wo_utils.build_wo_match(f)
    docs = list(
        col.find(
            match,
            {
                "timestamp": 1,
                "work_start_time": 1,
                "work_end_time": 1,
                "work_order": 1,
                "work_order_code": 1,
                "reference_id": 1,
                "machine_name": 1,
                "machine_id": 1,
                "work_type": 1,
                "work_status": 1,
                "status": 1,
                "operator_id": 1,
                "employee_name": 1,
                "operator_name": 1,
                "running_duration": 1,
                "work_duration": 1,
                "idle_duration": 1,
                "setting_start": 1,
                "setting_end": 1,
                "setting_duration": 1,
                "setup_start_time": 1,
                "setup_end_time": 1,
                "setter_name": 1,
                "setup_operator": 1,
                "qc_duration": 1,
                "qc_name": 1,
                "qc_operator": 1,
                "expected_complete_date": 1,
                "planned_end_time": 1,
                "expected_end_time": 1,
            },
        )
        .sort([("work_start_time", 1), ("timestamp", 1)])
        .limit(wo_utils.MAX_ROWS)
        .max_time_ms(wo_utils.QUERY_MAX_TIME_MS)
    )
    headers = [
        "S.No",
        "Date",
        "WorkOrder Name",
        "Machine Name",
        "Setting Start",
        "Setting End",
        "Setting Duration",
        "Setter Name",
        "QC Duration",
        "QC Name",
        "Cycle Duration",
        "Expected Complete Date",
        "Work Status",
    ]
    rows: list[list] = []
    for idx, doc in enumerate(docs, start=1):
        status = _status_of(doc)
        is_setup = _looks_like_status(status) and (
            "SETUP" in status or "SETTING" in status or "TOOL" in status
        )

        day = wo_utils.fmt_date_display(
            doc.get("work_start_time") or doc.get("timestamp")
        )
        machine = doc.get("machine_name") or doc.get("machine_id") or "-"
        work = _work_display(
            doc.get("work_order"),
            doc.get("work_order_code") or doc.get("reference_id"),
        )
        emp = _emp_display(
            doc.get("employee_name") or doc.get("operator_name"),
            doc.get("operator_id") or doc.get("employee_code"),
        )

        # Setting columns
        set_start = doc.get("setting_start") or doc.get("setup_start_time")
        set_end = doc.get("setting_end") or doc.get("setup_end_time")
        set_dur_raw = doc.get("setting_duration")
        setter = _emp_display(
            doc.get("setter_name") or doc.get("setup_operator"),
            None,
        )
        if is_setup:
            set_start = set_start or doc.get("work_start_time")
            set_end = set_end or doc.get("work_end_time")
            set_dur_raw = (
                set_dur_raw or doc.get("work_duration") or doc.get("running_duration")
            )
            if setter == "-":
                setter = emp
        set_s = wo_utils.to_seconds(set_dur_raw)

        # Cycle duration (production run time)
        cycle_s = wo_utils.to_seconds(doc.get("running_duration"))
        if cycle_s <= 0:
            cycle_s = wo_utils.to_seconds(doc.get("work_duration"))
        if cycle_s <= 0 and not is_setup:
            cycle_s = wo_utils.to_seconds(doc.get("idle_duration"))

        # QC columns — reject duration-looking "names"
        qc_name = doc.get("qc_name") or doc.get("qc_operator")
        qc_s = wo_utils.to_seconds(doc.get("qc_duration"))
        if _looks_like_hms(qc_name):
            # Duration wrongly stored under qc_name → treat as cycle time
            if cycle_s <= 0:
                cycle_s = wo_utils.to_seconds(qc_name)
            qc_name = None
        if _looks_like_status(qc_name):
            qc_name = None

        # Expected complete — date fields only
        exp = (
            doc.get("expected_complete_date")
            or doc.get("planned_end_time")
            or doc.get("expected_end_time")
        )
        exp_txt = _safe_date_display(exp)

        rows.append(
            [
                idx,
                day if day != "-" else "-",
                work,
                machine,
                _fmt_dt(set_start) if set_start else "-",
                _fmt_dt(set_end) if set_end else "-",
                _fmt_hms(set_s) if set_s > 0 else "-",
                setter or "-",
                _fmt_hms(qc_s) if qc_s > 0 else "-",
                _emp_display(qc_name, None),
                _fmt_hms(cycle_s) if cycle_s > 0 else "-",
                exp_txt,
                status,
            ]
        )
    return headers, rows


def _rows_performance(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wo_utils.build_wo_match(f)},
        {
            "$group": {
                "_id": "$work_order",
                "run_sec": {"$sum": {"$ifNull": ["$running_duration", 0]}},
                "idle_sec": {"$sum": {"$ifNull": ["$idle_duration", 0]}},
                "down_sec": {"$sum": {"$ifNull": ["$downtime_duration", 0]}},
            }
        },
        {"$sort": {"_id": 1}},
        {"$limit": wo_utils.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Work Name",
        "Run Time",
        "Idle Time",
        "Stop Time",
        "View",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        rows.append(
            [
                idx,
                doc.get("_id") or "-",
                _fmt_hms(wo_utils.to_seconds(doc.get("run_sec"))),
                _fmt_hms(wo_utils.to_seconds(doc.get("idle_sec"))),
                _fmt_hms(wo_utils.to_seconds(doc.get("down_sec"))),
                "View",
            ]
        )
    return headers, rows


def _rows_consumption(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wo_utils.build_wo_match(f)},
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
                "energy": {
                    "$sum": {
                        "$ifNull": [
                            "$energy_kwh",
                            {"$ifNull": ["$power_consumed_kwh", 0]},
                        ]
                    }
                },
                "amount": {
                    "$sum": {
                        "$ifNull": [
                            "$power_amount",
                            {"$ifNull": ["$energy_amount", 0]},
                        ]
                    }
                },
            }
        },
        {"$sort": {"_id.date": 1, "_id.work": 1}},
        {"$limit": wo_utils.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Date",
        "Work Name",
        "Energy Consumed(kWh)",
        "Amount(₹)",
        "View",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        energy = wo_utils.num(doc.get("energy"))
        amount = wo_utils.num(doc.get("amount"))
        rows.append(
            [
                idx,
                key.get("date") or "-",
                key.get("work") or "-",
                round(energy, 2) if energy else "-",
                round(amount, 2) if amount else "-",
                "View",
            ]
        )
    return headers, rows


def _rows_insights(col, f: dict) -> tuple[list[str], list[list]]:
    pipeline = [
        {"$match": wo_utils.build_wo_match(f)},
        {
            "$project": {
                "work": "$work_order",
                "work_code": {"$ifNull": ["$work_order_code", "$reference_id"]},
                "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                "machine_number": {"$ifNull": ["$machine_number", "$machine_id"]},
                "employee": _emp_name_expr(),
                "employee_code": _emp_code_expr(),
                "planned": _planned_expr(),
                "production": _prod_expr(),
                "reworked": {"$ifNull": ["$reworked_count", 0]},
                "rejected": {"$ifNull": ["$rejected_count", 0]},
                "added": {"$ifNull": ["$added_count", 0]},
                "work_start_time": 1,
                "work_end_time": 1,
                "running_duration": 1,
                "idle_duration": 1,
                "downtime_duration": 1,
                "work_duration": 1,
                "energy": {
                    "$ifNull": [
                        "$energy_kwh",
                        {"$ifNull": ["$power_consumed_kwh", 0]},
                    ]
                },
                "amount": {
                    "$ifNull": [
                        "$power_amount",
                        {"$ifNull": ["$energy_amount", 0]},
                    ]
                },
            }
        },
        {"$sort": {"work_start_time": -1}},
        {"$limit": wo_utils.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Work Order Name",
        "Machine Name",
        "Employee Name",
        "Planned Quantity",
        "Start DateTime",
        "Production Quantity",
        "End DateTime",
        "Reworked Quantity",
        "Running Duration (HH:MM)",
        "Idle Duration (HH:MM)",
        "Stop Duration (HH:MM)",
        "Power Consumed Amount",
        "Downtime Duration (HH:MM)",
        "Rejected Quantity",
        "Added Quantity",
        "Work Order Code",
        "Machine Number",
        "Power Consumed (kWh)",
        "Total Duration (HH:MM)",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        run_s = wo_utils.to_seconds(doc.get("running_duration"))
        idle_s = wo_utils.to_seconds(doc.get("idle_duration"))
        down_s = wo_utils.to_seconds(doc.get("downtime_duration"))
        total_s = wo_utils.to_seconds(doc.get("work_duration")) or (
            run_s + idle_s + down_s
        )
        energy = wo_utils.num(doc.get("energy"))
        amount = wo_utils.num(doc.get("amount"))
        rows.append(
            [
                idx,
                doc.get("work") or "-",
                doc.get("machine") or "-",
                _emp_display(doc.get("employee"), doc.get("employee_code")),
                int(wo_utils.num(doc.get("planned"))),
                _fmt_dt(doc.get("work_start_time")),
                int(wo_utils.num(doc.get("production"))),
                _fmt_dt(doc.get("work_end_time")),
                wo_utils.dash_or_num(doc.get("reworked")),
                _fmt_hhmm(run_s),
                _fmt_hhmm(idle_s),
                _fmt_hhmm(down_s),
                round(amount, 2) if amount else "-",
                _fmt_hhmm(down_s),
                wo_utils.dash_or_num(doc.get("rejected")),
                wo_utils.dash_or_num(doc.get("added")),
                doc.get("work_code") or "-",
                doc.get("machine_number") or "-",
                round(energy, 2) if energy else "-",
                _fmt_hhmm(total_s),
            ]
        )
    return headers, rows


def _rows_comparative(col, f: dict) -> tuple[list[str], list[list]]:
    # Grouping keys are identical across comparison1 modes (machine/work/operator)
    group_id: dict[str, Any] = {
        "employee": _emp_name_expr(),
        "employee_code": _emp_code_expr(),
        "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
        "machine_number": {"$ifNull": ["$machine_number", "$machine_id"]},
        "work": "$work_order",
        "work_code": {"$ifNull": ["$work_order_code", "$reference_id"]},
    }

    cmp2 = (f.get("comparison2") or "Loss").strip().lower()
    if "prod" in cmp2:
        metric_field = "$stroke_count"
        metric_as_time = False
    elif "idle" in cmp2:
        metric_field = "$idle_duration"
        metric_as_time = True
    else:
        metric_field = "$downtime_duration"
        metric_as_time = True

    pipeline = [
        {"$match": wo_utils.build_wo_match(f)},
        {
            "$group": {
                "_id": group_id,
                "metric": {"$sum": {"$ifNull": [metric_field, 0]}},
                "method": {"$first": {"$ifNull": ["$downtime_method", "-"]}},
            }
        },
        {"$sort": {"_id.employee": 1}},
        {"$limit": wo_utils.MAX_ROWS},
    ]
    headers = [
        "S.No",
        "Employee Name",
        "Total Loss Duration (HH:MM)",
        "Machine Name",
        "Machine Number",
        "Work Order Name",
        "Work Order Code",
        "Downtime Method",
    ]
    rows = []
    for idx, doc in enumerate(_agg(col, pipeline), start=1):
        key = doc.get("_id") or {}
        metric = wo_utils.num(doc.get("metric"))
        if metric_as_time:
            loss_secs = wo_utils.to_seconds(metric)
            loss = _fmt_hhmm(loss_secs) if loss_secs > 0 else "-"
        else:
            loss = str(int(metric)) if metric else "-"
        rows.append(
            [
                idx,
                _emp_display(key.get("employee"), key.get("employee_code")),
                loss,
                key.get("machine") or "-",
                key.get("machine_number") or "-",
                key.get("work") or "-",
                key.get("work_code") or "-",
                doc.get("method") or "-",
            ]
        )
    return headers, rows


def _all_machine_names(col) -> list[str]:
    """Every unique machine_name in work_order_entry (master list for charts)."""
    pipeline = [
        {
            "$match": {
                "machine_name": {"$exists": True, "$nin": [None, "", "-", "None"]}
            }
        },
        {"$group": {"_id": "$machine_name"}},
        {"$sort": {"_id": 1}},
    ]
    names: list[str] = []
    seen: set[str] = set()
    for row in _agg(col, pipeline):
        name = str(row.get("_id") or "").strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


def _employee_filter_options(col, match: dict) -> list[dict[str, str]]:
    """Dropdown: name if present, else operator code. Value stays operator_id."""
    pipeline = [
        {"$match": match},
        {
            "$group": {
                "_id": "$operator_id",
                "name": {"$first": "$employee_name"},
                "op_name": {"$first": "$operator_name"},
                "code": {"$first": _emp_code_expr()},
            }
        },
        {"$sort": {"_id": 1}},
        {"$limit": 500},
    ]
    options: list[dict[str, str]] = []
    for doc in _agg(col, pipeline):
        emp_id = str(doc.get("_id") or "").strip()
        if not emp_id:
            continue
        label = _emp_display(doc.get("name") or doc.get("op_name"), emp_id)
        options.append({"id": emp_id, "label": label})
    return options


def _part_label(part: str, code: str) -> str:
    part = (part or "default").strip()
    code = (code or "").strip()
    if code:
        return f"{part}({code})"
    return part


def _hour_bucket_label(hour: int) -> str:
    nxt = (hour + 1) % 24
    return f"{hour}-{nxt}"


def _build_production_chart(db, col, f: dict) -> dict[str, Any]:
    """Chart payload for the six Production Report sub-tabs."""
    report = f["report"]
    match = wo_utils.build_wo_match(f)

    chart: dict[str, Any] = {
        "type": "column",
        "y_title": "Qty Done",
        "x_title": "",
        "categories": [],
        "values": [],
        "total": 0,
        "page_size": 25,
    }

    # --- 1. Single Day Production Quantity (by machine) ---
    if report == "production_single_day":
        chart["y_title"] = "Occurrences"
        chart["x_title"] = "Machines"
        chart["planned_values"] = []
        chart["planned_total"] = 0
        pipeline = [
            {"$match": match},
            {
                "$group": {
                    "_id": {"$ifNull": ["$machine_name", "$machine_id"]},
                    "production": {"$sum": _prod_expr()},
                    "planned": {"$sum": _planned_expr()},
                }
            },
        ]
        by_machine = {str(r.get("_id") or "").strip(): r for r in _agg(col, pipeline)}
        machines = _all_machine_names(col)
        for name in by_machine:
            if name and name not in machines:
                machines.append(name)
        machines.sort(key=str.lower)
        for m in machines:
            row = by_machine.get(m, {})
            prod = int(wo_utils.num(row.get("production")))
            plan = int(wo_utils.num(row.get("planned")))
            chart["categories"].append(m)
            chart["values"].append(prod)
            chart["planned_values"].append(plan)
        chart["total"] = sum(chart["values"])
        chart["planned_total"] = sum(chart["planned_values"])
        return chart

    # --- 2. Part Wise Stroke (by part name) ---
    if report == "production_part_stroke":
        chart["y_title"] = "Total Stock Count"
        chart["x_title"] = "Part Name"
        pipeline = [
            {"$match": match},
            {
                "$group": {
                    "_id": {
                        "part": _part_expr(),
                        "code": {
                            "$ifNull": [
                                "$material",
                                {"$ifNull": ["$work_order", ""]},
                            ]
                        },
                    },
                    "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                }
            },
            {"$sort": {"strokes": -1}},
            {"$limit": wo_utils.MAX_ROWS},
        ]
        for row in _agg(col, pipeline):
            key = row.get("_id") or {}
            chart["categories"].append(str(key.get("part") or "default"))
            chart["values"].append(int(wo_utils.num(row.get("strokes"))))
        chart["total"] = sum(chart["values"])
        return chart

    # --- 3. Part Qty Date Wise (by log date) ---
    if report == "production_part_date":
        chart["x_title"] = "Log Date"
        pipeline = [
            {"$match": match},
            {
                "$group": {
                    "_id": {
                        "$dateToString": {
                            "format": "%Y-%m-%d",
                            "date": {"$ifNull": ["$timestamp", "$work_start_time"]},
                        }
                    },
                    "production": {"$sum": _prod_expr()},
                }
            },
            {"$sort": {"_id": 1}},
            {"$limit": wo_utils.MAX_ROWS},
        ]
        for row in _agg(col, pipeline):
            day = str(row.get("_id") or "")
            qty = int(wo_utils.num(row.get("production")))
            chart["categories"].append(f"{day} ({qty})")
            chart["values"].append(qty)
        chart["total"] = sum(chart["values"])
        return chart

    # --- 4. Machine Part Wise (by machine) ---
    # --- 4. Machine Part Wise (stroke count from machine_status) ---
    if report == "production_machine_part":
        chart["x_title"] = "Machine Name"
        chart["y_title"] = "Stroke Count"

        stroke_map = wo_utils.get_ms_stroke_map(
            db,
            f.get("start"),
            f.get("end"),
            f.get("machine", ""),
        )

        machines = _all_machine_names(col)

        for name in stroke_map:
            if name and name not in machines:
                machines.append(name)

        if f.get("machine"):
            machines = [name for name in machines if name == f["machine"]]

        ranked = sorted(
            machines,
            key=lambda m: (-int(stroke_map.get(m, 0)), m.lower()),
        )

        for machine in ranked:
            strokes = int(stroke_map.get(machine, 0))
            chart["categories"].append(f"{machine.upper()}:({strokes})")
            chart["values"].append(strokes)

        chart["total"] = sum(chart["values"])
        return chart

    # --- 5. Part SPM (same production window as Hour Wise Stroke) ---

    if report == "production_part_spm":
        chart["y_title"] = "Stroke Count"
        chart["x_title"] = "Time (Minutes)"
        chart["page_size"] = 10

        # ---------------------------------------------------------
        # 1. Get selected date and time filters
        # ---------------------------------------------------------
        from_date_value = f.get("from_date")
        to_date_value = f.get("to_date")

        # Fallback to existing start date if from_date is unavailable
        if not from_date_value:
            from_date_value = f.get("start")

        if not from_date_value:
            chart["message"] = "Selected production date is not available."
            return chart

        # ---------------------------------------------------------
        # 2. Parse selected calendar date
        # ---------------------------------------------------------
        if isinstance(from_date_value, datetime):
            selected_date = from_date_value.date()

        elif isinstance(from_date_value, str):
            try:
                selected_date = datetime.strptime(
                    from_date_value.strip(),
                    "%Y-%m-%d",
                ).date()
            except ValueError:
                chart["message"] = "Invalid selected date format."
                return chart

        else:
            selected_date = from_date_value

        # ---------------------------------------------------------
        # 3. Read selected time filters
        # ---------------------------------------------------------
        from_time = str(f.get("from_time") or "00:00").strip()

        to_time = str(f.get("to_time") or "23:59").strip()

        try:
            from_clock = datetime.strptime(
                from_time,
                "%H:%M",
            ).time()

            to_clock = datetime.strptime(
                to_time,
                "%H:%M",
            ).time()

        except ValueError:
            chart["message"] = "Invalid time filter. Use HH:MM format."
            return chart

        # ---------------------------------------------------------
        # 4. Construct exact MongoDB datetime window
        # ---------------------------------------------------------
        window_start = datetime.combine(
            selected_date,
            from_clock,
        )

        window_end = datetime.combine(
            selected_date,
            to_clock,
        )

        # Include the complete selected final minute.
        # Example: 23:59 -> next day 00:00 (exclusive).
        window_end += timedelta(minutes=1)

        # Support overnight time selection.
        # Example: 22:00 to 06:00 next day.
        if window_end <= window_start:
            window_end += timedelta(days=1)

        selected_machine = str(f.get("machine") or "").strip()

        print("\n========== PART SPM TIME FILTER DEBUG ==========")
        print("SELECTED DATE:", selected_date)
        print("FROM TIME:", from_time)
        print("TO TIME:", to_time)
        print("SPM WINDOW START:", window_start)
        print("SPM WINDOW END:", window_end)
        print("SPM MACHINE:", selected_machine or "ALL MACHINES")

        # ---------------------------------------------------------
        # 5. MongoDB match condition
        # ---------------------------------------------------------
        ms_match = {
            "start_time": {
                "$gte": window_start,
                "$lt": window_end,
            }
        }

        if selected_machine:
            ms_match["$or"] = [
                {"machine_id": selected_machine},
                {"machine_name": selected_machine},
            ]

        print("SPM MONGO MATCH:", ms_match)

        # ---------------------------------------------------------
        # 6. Read machine_status collection
        # ---------------------------------------------------------
        machine_totals = defaultdict(lambda: defaultdict(int))
        machine_names = set()
        matched_documents = 0

        cursor = (
            db[wo_utils.MS_COL]
            .find(
                ms_match,
                {
                    "_id": 0,
                    "start_time": 1,
                    "machine_name": 1,
                    "machine_id": 1,
                    "stroke_count": 1,
                },
            )
            .max_time_ms(wo_utils.QUERY_MAX_TIME_MS)
        )

        for doc in cursor:
            ts = doc.get("start_time")

            if not isinstance(ts, datetime):
                continue

            # Match the datetime handling of existing helper.
            if ts.tzinfo is not None:
                ts = ts.replace(tzinfo=None)

            # Validate selected time range.
            if ts < window_start or ts >= window_end:
                continue

            machine = str(
                doc.get("machine_name") or doc.get("machine_id") or "Unknown Machine"
            ).strip()

            if not machine:
                machine = "Unknown Machine"

            minute_label = ts.strftime("%H:%M")

            strokes = int(wo_utils.num(doc.get("stroke_count")))

            machine_names.add(machine)

            machine_totals[machine][minute_label] += strokes

            matched_documents += 1

        # ---------------------------------------------------------
        # 7. Generate minute categories
        # ---------------------------------------------------------
        categories = []

        current_minute = window_start.replace(
            second=0,
            microsecond=0,
        )

        while current_minute < window_end:
            categories.append(current_minute.strftime("%H:%M"))

            current_minute += timedelta(minutes=1)

        # ---------------------------------------------------------
        # 8. Generate machine-wise series
        # ---------------------------------------------------------
        series = []

        for machine in sorted(machine_names, key=str.lower):

            values = [
                int(machine_totals[machine].get(label, 0)) for label in categories
            ]

            if any(values):
                series.append(
                    {
                        "name": machine,
                        "data": values,
                    }
                )

        # ---------------------------------------------------------
        # 9. Final chart data
        # ---------------------------------------------------------
        chart["categories"] = categories
        chart["series"] = series

        chart["values"] = [
            sum(item["data"][i] for item in series) for i in range(len(categories))
        ]

        chart["total"] = sum(chart["values"])

        # ---------------------------------------------------------
        # 10. Debug information
        # ---------------------------------------------------------
        print("SPM MATCHED DOCUMENTS:", matched_documents)
        print("SPM CATEGORY COUNT:", len(categories))

        print(
            "SPM FIRST CATEGORY:",
            categories[0] if categories else None,
        )

        print(
            "SPM LAST CATEGORY:",
            categories[-1] if categories else None,
        )

        print("SPM MACHINES:", sorted(machine_names))

        print(
            "SPM MACHINE TOTALS:",
            {
                machine: sum(values.values())
                for machine, values in machine_totals.items()
            },
        )

        print("SPM TOTAL STROKES:", chart["total"])

        print("========== PART SPM DEBUG END ==========\n")

        if not series:
            chart["message"] = (
                "No stroke data found in machine_status "
                "for the selected date and time range."
            )

        return chart

    # --- 6. Part Qty Hour Wise Stroke (by hour bucket) ---
    if report == "production_hour_stroke":
        chart["x_title"] = "Hours"
        start = f["start"]
        end = f["end"]
        start_ist = start if start.tzinfo else start.replace(tzinfo=wo_utils.IST)
        end_ist = end if end.tzinfo else end.replace(tzinfo=wo_utils.IST)
        now_ist = datetime.now(wo_utils.IST)
        if end_ist > now_ist:
            end_ist = now_ist
        hours: list[int] = []
        cursor = start_ist
        while cursor < end_ist:
            hours.append(cursor.hour)
            cursor += timedelta(hours=1)
        totals = {h: 0 for h in hours}
        ms_cats, ms_vals = wo_utils.get_ms_stroke_hourly(
            db, start, end, f.get("machine", "")
        )
        for cat, val in zip(ms_cats, ms_vals):
            try:
                h = int(cat.split(":")[0])
                if h in totals:
                    totals[h] += val
            except (ValueError, IndexError):
                pass
        if not any(v > 0 for v in ms_vals):
            for row in col.find(
                match,
                {"timestamp": 1, "work_start_time": 1, "stroke_count": 1},
            ).max_time_ms(wo_utils.QUERY_MAX_TIME_MS):
                ts = row.get("timestamp") or row.get("work_start_time")
                if not isinstance(ts, datetime):
                    continue
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=wo_utils.IST)
                else:
                    ts = ts.astimezone(wo_utils.IST)
                if ts < start_ist or ts >= end_ist:
                    continue
                totals[ts.hour] = totals.get(ts.hour, 0) + int(
                    wo_utils.num(row.get("stroke_count"))
                )
        for h in hours:
            qty = totals.get(h, 0)
            chart["categories"].append(_hour_bucket_label(h))
            chart["values"].append(qty)
        chart["total"] = sum(chart["values"])
        return chart

    return chart


_BUILDERS: dict[str, Callable] = {
    "production": _rows_production_single_day,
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


def _build_api_payload(db, col, f: dict) -> dict[str, Any]:
    """JSON body for press_reports_api_data."""
    headers, rows, title = _build_report(col, f)
    payload: dict[str, Any] = {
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
            "process": f.get("process", ""),
            "from_time": f.get("from_time", ""),
            "to_time": f.get("to_time", ""),
        },
        "headers": headers,
        "rows": rows,
        "count": len(rows),
    }
    report_key = f["report"]

    # print("========== API CHART DEBUG ==========")
    # print("REPORT KEY:", repr(report_key))
    # print("CHART KEYS:", PRODUCTION_CHART_KEYS)
    # print("IS CHART REPORT:", report_key in PRODUCTION_CHART_KEYS)

    if report_key in PRODUCTION_CHART_KEYS:
        payload["view"] = "chart"
        payload["chart"] = _build_production_chart(db, col, f)
    else:
        payload["view"] = "table"

    # print("FINAL API VIEW:", payload["view"])

    return payload


@mongo_login_required
@require_GET
def press_reports_page(request):
    """Render Press Production Reports shell page."""

    plant_code = request.session.get("plant_code")

    if not plant_code:
        return redirect("signin")

    today = datetime.now(wo_utils.IST).strftime("%Y-%m-%d")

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
    match = wo_utils.build_wo_match(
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
    employees = _employee_filter_options(col, match)
    processes = sorted(
        {
            str(v)
            for v in (
                list(col.distinct("old_material", match))
                + list(col.distinct("process_name", match))
            )
            if v
        }
    )
    shift_options = wo_utils.get_shift_options(plant_code)
    return JsonResponse(
        {
            "machines": machines,
            "work_orders": work_orders,
            "employees": employees,
            "processes": processes,
            "shift_options": shift_options,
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
    payload = _build_api_payload(db, _col(db), f)
    return JsonResponse(payload)


@mongo_login_required
@require_GET
def press_reports_api_export(request):
    """Excel download for selected press report (table or chart data)."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "No plant"}, status=401)
    db = get_db_connection_machine(plant_code)
    f = _get_filters(request)
    headers, rows, title = _build_report(_col(db), f)
    if f["report"] in PRODUCTION_CHART_KEYS:
        chart = _build_production_chart(db, _col(db), f)
        headers, rows = _chart_to_rows(chart)

    wb = Workbook()
    ws = wb.active
    ws.title = (title or "Report")[:31]
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(color="FFFFFF", bold=True)
    center = Alignment(horizontal="center", vertical="center")
    for col, heading in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col, value=heading)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center
    for row_idx, row in enumerate(rows, start=2):
        for col_idx, value in enumerate(row, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.alignment = center
    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in title)[:60]
    filename = f"press_{safe or 'report'}.xlsx"
    response = HttpResponse(
        stream.getvalue(),
        content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _chart_to_rows(chart: dict[str, Any]) -> tuple[list[str], list[list]]:
    """Flatten Highcharts payload into Excel rows."""
    cats = chart.get("categories") or []
    values = chart.get("values") or []
    planned = chart.get("planned_values")
    x_title = chart.get("x_title") or "Category"
    y_title = chart.get("y_title") or "Value"
    if planned and len(planned) == len(cats):
        headers = ["S.No", x_title, "Planned", y_title]
        rows = []
        for i, cat in enumerate(cats, start=1):
            val = values[i - 1] if i - 1 < len(values) else 0
            rows.append([i, cat, planned[i - 1], val])
        return headers, rows
    headers = ["S.No", x_title, y_title]
    rows = []
    for i, cat in enumerate(cats, start=1):
        val = values[i - 1] if i - 1 < len(values) else 0
        rows.append([i, cat, val])
    return headers, rows
