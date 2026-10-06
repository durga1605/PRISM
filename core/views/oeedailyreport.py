"""Package/module `core.views.oeedailyreport`."""

import re as _re
from datetime import datetime
from datetime import time as dtime
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.oee_report_source import (
    _sum_actual_counts,
    dedupe_daily_rows,
    fetch_fanuc_daily_records,
    fetch_live_daily_records,
    log_traceability,
    machines_by_oee_source,
    merge_and_cap,
)

ist = ZoneInfo("Asia/Kolkata")
MAX_ROWS = 5000

OEE_PROJECTION = {
    "_id": 0,
    "machine": 1,
    "availability": 1,
    "performance": 1,
    "quality": 1,
    "overall_oee": 1,
    "downtime": 1,
    "planned": 1,
    "actual": 1,
    "total_parts": 1,
    "shift": 1,
    "created_at": 1,
    "date": 1,
}


def _build_machine_line_map(db):
    """Return {machine_name: cell_id} for all machines."""
    try:
        rows = db["PMS_machine_info"].find(
            {}, {"machine_name": 1, "cell_id": 1, "_id": 0}
        )
        return {
            str(r.get("machine_name", "")).strip(): r.get("cell_id", "")
            for r in rows
            if r.get("machine_name")
        }
    except Exception:
        return {}


def _get_project_scoped_machines(db, request):
    """Return machines scoped to the session-stored project. Falls back to all."""
    selected_project = (request.session.get("selected_project") or "").strip()
    if not selected_project:
        try:
            return sorted(db["PMS_machine_info"].distinct("machine_name"))
        except Exception:
            return []

    all_cells = sorted(db["PMS_machine_info"].distinct("cell_id"))

    def _proj(cell_id):
        cell = str(cell_id or "").strip().upper()
        head = cell.split("-", 1)[0]
        head = _re.sub(r"CELL.*$", "", head)
        head = _re.sub(r"\d+$", "", head)
        return head or cell

    cells = [c for c in all_cells if _proj(c) == selected_project.upper()]
    if not cells:
        try:
            return sorted(db["PMS_machine_info"].distinct("machine_name"))
        except Exception:
            return []
    try:
        return sorted(
            db["PMS_machine_info"].distinct("machine_name", {"cell_id": {"$in": cells}})
        )
    except Exception:
        return []


def _default_yesterday_str():
    """Default Yesterday Str."""
    yesterday = datetime.now(ist).date() - timedelta(days=1)
    return yesterday.strftime("%Y-%m-%d")


def _normalize_filter_dates(start_date, end_date):
    """Keep the dates the user picked (production day labels from shift config)."""
    return start_date, end_date


def _date_range_query(start_date, end_date):
    """Date Range Query."""
    start_d = datetime.strptime(start_date, "%Y-%m-%d").date()
    end_d = datetime.strptime(end_date, "%Y-%m-%d").date()
    if end_d < start_d:
        raise ValueError("End date must be on or after start date.")

    start_bound = datetime.combine(start_d, dtime(0, 0), tzinfo=ist)
    end_exclusive = datetime.combine(end_d + timedelta(days=1), dtime(0, 0), tzinfo=ist)

    # Strictly filter on the business `date` field to avoid including records
    # from adjacent days that might have been created at the boundaries.
    return {
        "$or": [
            {"date": {"$gte": start_bound, "$lt": end_exclusive}},
            {"business_date": {"$gte": start_date, "$lte": end_date}},
        ]
    }


def _fmt_field(value):
    """Fmt Field."""
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _serialize_record(record):
    """Serialize Record."""
    return {
        "machine": record.get("machine"),
        "availability": record.get("availability"),
        "performance": record.get("performance"),
        "quality": record.get("quality"),
        "overall_oee": record.get("overall_oee"),
        "downtime": record.get("downtime"),
        "planned": record.get("planned") or 0,
        "actual": (
            record.get("actual")
            if record.get("actual") is not None
            else record.get("total_parts") or 0
        ),
        "shift": record.get("shift"),
        "created_at": _fmt_field(record.get("created_at")),
        "date": _fmt_field(record.get("date")),
    }


def _fetch_oee_records(machine_report, query):
    """Fetch OEE records, preferring segment='full'; fall back to legacy docs."""
    # Exclude day/night partial segments — only want full-day or legacy (no segment).
    segment_filter = {
        "$or": [
            {"segment": "full"},
            {"segment": {"$exists": False}},
            {"segment": None},
        ]
    }
    # Merge with $and so both $or clauses (date range + segment) are preserved.
    # Simple dict merge would drop the date $or if query also uses $or.
    match_stage = {"$and": [query, segment_filter]}
    # Sort so segment='full' docs come first per machine+date; $first picks them.
    pipeline = [
        {"$match": match_stage},
        # Priority: "full" = 0, missing/null = 1
        {
            "$addFields": {
                "_seg_priority": {"$cond": [{"$eq": ["$segment", "full"]}, 0, 1]}
            }
        },
        {"$sort": {"_seg_priority": 1}},
        {
            "$group": {
                "_id": {"machine": "$machine", "date": "$date"},
                "availability": {"$first": "$availability"},
                "performance": {"$first": "$performance"},
                "quality": {"$first": "$quality"},
                "overall_oee": {"$first": "$overall_oee"},
                "downtime": {"$first": "$downtime"},
                "planned": {"$first": "$planned"},
                "actual": {"$first": {"$ifNull": ["$actual", "$total_parts"]}},
                "created_at": {"$first": "$created_at"},
            }
        },
        {
            "$project": {
                "_id": 0,
                "machine": "$_id.machine",
                "date": "$_id.date",
                "availability": 1,
                "performance": 1,
                "quality": 1,
                "overall_oee": 1,
                "downtime": 1,
                "planned": 1,
                "actual": 1,
                "created_at": 1,
            }
        },
        {"$sort": {"date": -1, "machine": 1}},
    ]

    cursor = machine_report.aggregate(pipeline)
    records = list(cursor)

    # Note: Since we are aggregating, the limit might need to be applied after aggregation
    # if the number of unique machine-date pairs exceeds MAX_ROWS.
    truncated = len(records) > MAX_ROWS
    if truncated:
        records = records[:MAX_ROWS]

    return [_serialize_record(r) for r in records], truncated


def _combined_daily_results(
    db,
    machine_report,
    query,
    start_date,
    end_date,
    plant_code,
    selected_machines,
    allowed_machines,
    request=None,
):
    """
    Daywise OEE: FANUC from mtlink_data, MBD/FOCAS from Mbd + machine_data.

    Each report date D uses [D shift1 start, D+1 shift1 start) from PMS_shift_config.
    FOCAS actual count = produced parts (delta of total_part_count), not snapshot.
    """
    fanuc_machines, live_machines = machines_by_oee_source(db, selected_machines)
    if selected_machines:
        if fanuc_machines:
            category = "FANUC"
            data_source = "mtlink_data"
        elif live_machines:
            category = "other"
            data_source = "Mbd/machine_data"
        else:
            category = "unknown"
            data_source = "none"
    else:
        category = "mixed"
        data_source = "mtlink_data+Mbd/machine_data"
    log_traceability(
        f"OEE Daily Report: date_range={start_date} to {end_date}, "
        f"selected_machines={selected_machines or 'all'}, category={category}, "
        f"data_source={data_source}, fanuc_machines={fanuc_machines}, "
        f"live_machines={live_machines}",
        level=1,
        request=request,
        plant_code=plant_code,
    )
    rows = []
    fanuc_count = 0
    if fanuc_machines:
        fanuc_rows = fetch_fanuc_daily_records(
            db, fanuc_machines, start_date, end_date, plant_code
        )
        rows.extend(fanuc_rows)
        fanuc_count = len(fanuc_rows)
        log_traceability(
            f"OEE Daily Report FANUC source=mtlink_data "
            f"machines={fanuc_machines} records={fanuc_count} "
            f"date_range={start_date} to {end_date}",
            level=1,
            request=request,
            plant_code=plant_code,
        )
    live_rows = fetch_live_daily_records(
        db, live_machines, start_date, end_date, plant_code
    )
    rows.extend(live_rows)
    rows = dedupe_daily_rows(rows)
    if allowed_machines:
        rows = [row for row in rows if row.get("machine") in allowed_machines]
    total_actual = _sum_actual_counts(rows)
    log_traceability(
        f"OEE Daily Report result: category={category}, data_source={data_source}, "
        f"machines={selected_machines or 'all'}, date_range={start_date} to {end_date}, "
        f"fanuc_records={fanuc_count}, live_records={len(live_rows)}, total={len(rows)}",
        level=1,
        request=request,
        plant_code=plant_code,
    )
    rows, truncated = merge_and_cap(rows, MAX_ROWS)
    return rows, truncated, total_actual


def oeedailyreport(request):
    """OEE Daily Report — filtered by business `date`, capped row count."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    selected_customer = (request.session.get("selected_customer_name") or "").strip()
    if not selected_customer:
        messages.info(request, "Please select a customer first.")
        return redirect("customer_select")
    selected_project = (request.session.get("selected_project") or "").strip()
    if not selected_project:
        messages.info(request, "Please select a project first.")
        return redirect("project_select")
    if selected_project.upper() != selected_customer.upper():
        messages.info(request, "Customer changed. Please pick a project again.")
        return redirect("project_select")

    db = get_db_connection_machine(plant_code)
    machine_report = db["daily_oee_report"]

    start_date = end_date = _default_yesterday_str()
    selected_machines = None
    selected_shift = None
    query = {}
    truncated = False
    oee_results = []

    # Scoped to session project
    all_machines = _get_project_scoped_machines(db, request)
    allowed_set = set(all_machines)

    if request.method == "POST":
        start_date = request.POST.get("start_date") or start_date
        end_date = request.POST.get("end_date") or end_date
        posted_machines = request.POST.getlist("machine")
        if not posted_machines:
            legacy_machine = request.POST.get("machine")
            posted_machines = [legacy_machine] if legacy_machine else []
        selected_machines = list(
            dict.fromkeys(
                machine.strip()
                for machine in posted_machines
                if machine and machine.strip() in allowed_set
            )
        )
        selected_machines = selected_machines or None
        selected_shift = request.POST.get("shift") or None

        try:
            start_date, end_date = _normalize_filter_dates(start_date, end_date)
            query.update(_date_range_query(start_date, end_date))
        except ValueError as exc:
            if request.headers.get("x-requested-with") == "XMLHttpRequest":
                return JsonResponse({"error": str(exc)}, status=400)
            messages.error(request, str(exc))
            start_date = end_date = _default_yesterday_str()
            query = _date_range_query(start_date, end_date)

        if selected_shift:
            query["shift"] = selected_shift

        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            try:
                oee_results, truncated, total_actual = _combined_daily_results(
                    db,
                    machine_report,
                    query,
                    start_date,
                    end_date,
                    plant_code,
                    selected_machines,
                    allowed_set,
                    request=request,
                )
                # Filter results to project machines and enrich with line
                machine_line_map = _build_machine_line_map(db)
                oee_results = [
                    dict(r, line=machine_line_map.get(r.get("machine"), ""))
                    for r in oee_results
                    if not allowed_set or r.get("machine") in allowed_set
                ]
            except Exception as exc:
                return JsonResponse({"error": str(exc)}, status=500)
            payload = {
                "oee_results": oee_results,
                "total_actual": total_actual,
                "selected_machines": selected_machines or [],
            }
            if truncated:
                payload["truncated"] = True
                payload["max_rows"] = MAX_ROWS
            return JsonResponse(payload)

    # GET — render immediately; table data loads via AJAX after page paint.
    return render(
        request,
        "Report/oeedailyreport.html",
        {
            "oee_results": oee_results,
            "report_truncated": truncated,
            "max_rows": MAX_ROWS,
            "all_machines": all_machines,
            "selected_machine": (
                selected_machines[0]
                if selected_machines and len(selected_machines) == 1
                else None
            ),
            "selected_machines": selected_machines or [],
            "selected_shift": selected_shift,
            "start_date": start_date,
            "end_date": end_date,
            "selected_project": request.session.get("selected_project", ""),
        },
    )
