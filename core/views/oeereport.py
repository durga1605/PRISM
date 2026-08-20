"""Package/module `core.views.oeereport`."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from datetime import time as dtime
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.oee_report_source import (
    fetch_fanuc_shift_records,
    fetch_live_shift_records,
    log_traceability,
    machines_by_oee_source,
    merge_and_cap,
)
from core.utility.shift_utils import get_shift_dropdown_options

ist = ZoneInfo("Asia/Kolkata")
MAX_REPORT_DAYS = 31
MAX_ROWS = 5000

OEE_PROJECTION = {
    "_id": 0,
    "machine": 1,
    "availability": 1,
    "performance": 1,
    "quality": 1,
    "overall_oee": 1,
    "downtime": 1,
    "total_parts": 1,
    "shift": 1,
    "created_at": 1,
    "date": 1,
}


def _default_range():
    """Default Range."""
    today = datetime.now(ist).date()
    yesterday = today - timedelta(days=1)
    return yesterday.strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d")


def _date_range_query(start_date, end_date):
    start_d = datetime.strptime(start_date, "%Y-%m-%d").date()
    end_d = datetime.strptime(end_date, "%Y-%m-%d").date()

    if end_d < start_d:
        raise ValueError("End date must be on or after start date.")

    if (end_d - start_d).days > MAX_REPORT_DAYS:
        raise ValueError(f"Date range cannot exceed {MAX_REPORT_DAYS} days.")

    start_bound = datetime.combine(start_d, dtime.min, tzinfo=ist)
    end_bound = datetime.combine(
        end_d + timedelta(days=1),
        dtime.min,
        tzinfo=ist,
    )

    return {
        "date": {
            "$gte": start_bound,
            "$lt": end_bound,
        }
    }


def _fmt_field(value):
    """Convert MongoDB UTC datetime to IST."""
    if isinstance(value, datetime):
        # Mongo returned a naive datetime (actually UTC)
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)

        return value.astimezone(ist).strftime("%Y-%m-%d")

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
        "total_count": record.get("total_parts") or 0,
        "shift": record.get("shift"),
        "created_at": _fmt_field(record.get("created_at")),
        "date": _fmt_field(record.get("date")),
    }


def _fetch_oee_records(machine_report, query):
    """Serialize Record."""
    cursor = (
        machine_report.find(query, OEE_PROJECTION)
        .sort([("date", -1), ("shift", 1), ("machine", 1)])
        .limit(MAX_ROWS + 1)
    )
    records = list(cursor)
    truncated = len(records) > MAX_ROWS
    if truncated:
        records = records[:MAX_ROWS]
    return [_serialize_record(r) for r in records], truncated


def _combined_shift_results(
    db,
    machine_report,
    query,
    start_date,
    end_date,
    plant_code,
    selected_machine,
    selected_shift,
    request=None,
):
    """Fanuc rows from mtlink_data + live MBD / FOCAS shift rows."""
    fanuc_machines, live_machines = machines_by_oee_source(db, selected_machine)
    if selected_machine:
        if fanuc_machines:
            category, data_source = "FANUC", "mtlink_data"
        elif live_machines:
            category, data_source = "other", "Mbd/machine_data"
        else:
            category, data_source = "unknown", "none"
    else:
        category, data_source = "mixed", "mtlink_data+Mbd/machine_data"
    log_traceability(
        f"OEE Shiftwise Report: date_range={start_date} to {end_date}, "
        f"selected_machine={selected_machine}, selected_shift={selected_shift}, "
        f"category={category}, data_source={data_source}, "
        f"fanuc_machines={fanuc_machines}, live_machines={live_machines}",
        level=1,
        request=request,
        plant_code=plant_code,
    )
    rows = []
    fanuc_count = 0
    live_rows = []

    def _fetch_fanuc():
        if not fanuc_machines:
            return []
        return fetch_fanuc_shift_records(
            db,
            fanuc_machines,
            start_date,
            end_date,
            plant_code,
            selected_shift=selected_shift,
        )

    def _fetch_live():
        return fetch_live_shift_records(
            db,
            live_machines,
            start_date,
            end_date,
            plant_code,
            selected_shift=selected_shift,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        fanuc_future = pool.submit(_fetch_fanuc) if fanuc_machines else None
        live_future = pool.submit(_fetch_live) if live_machines else None
        if fanuc_future:
            fanuc_rows = fanuc_future.result()
            rows.extend(fanuc_rows)
            fanuc_count = len(fanuc_rows)
        if live_future:
            live_rows = live_future.result()
            rows.extend(live_rows)
    log_traceability(
        f"OEE Shiftwise Report result: category={category}, data_source={data_source}, "
        f"machine_id={selected_machine}, date_range={start_date} to {end_date}, "
        f"fanuc_records={fanuc_count}, live_records={len(live_rows)}, total={len(rows)}",
        level=1,
        request=request,
        plant_code=plant_code,
    )
    return merge_and_cap(rows, MAX_ROWS, include_shift=True)


def oeereport(request):
    """OEE Shiftwise Report — same layout/query pattern as daily report."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    machine_report = db["PMS_shiftwise_oee"]

    start_date, end_date = _default_range()
    selected_machine = selected_shift = None
    query = {}
    truncated = False
    oee_results = []

    all_machines = sorted(
        doc["machine_name"]
        for doc in db["PMS_machine_info"].find(
            {"machine_name": {"$exists": True, "$ne": ""}},
            {"machine_name": 1, "_id": 0},
        )
        if doc.get("machine_name")
    )
    all_shifts = get_shift_dropdown_options(plant_code, db=db)
    shift_ids = {item[0] for item in all_shifts}

    if request.method == "POST":
        start_date = request.POST.get("start_date") or start_date
        end_date = request.POST.get("end_date") or end_date
        selected_machine = (request.POST.get("machine") or "").strip() or None
        selected_shift = (request.POST.get("shift") or "").strip() or None
        if selected_shift and selected_shift not in shift_ids:
            selected_shift = None

        try:
            query.update(_date_range_query(start_date, end_date))
        except ValueError as exc:
            if request.headers.get("x-requested-with") == "XMLHttpRequest":
                return JsonResponse({"error": str(exc)}, status=400)
            messages.error(request, str(exc))
            start_date, end_date = _default_range()

        if selected_machine:
            query["machine"] = selected_machine
        if selected_shift:
            query["shift"] = selected_shift

        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            try:
                oee_results, truncated = _combined_shift_results(
                    db,
                    machine_report,
                    query,
                    start_date,
                    end_date,
                    plant_code,
                    selected_machine,
                    selected_shift,
                    request=request,
                )
            except Exception as exc:
                return JsonResponse({"error": str(exc)}, status=500)
            payload = {
                "oee_results": oee_results,
                "all_shifts": [
                    {"id": shift_id, "label": shift_label}
                    for shift_id, shift_label in all_shifts
                ],
            }
            if truncated:
                payload["truncated"] = True
                payload["max_rows"] = MAX_ROWS
            return JsonResponse(payload)

    # GET request — render the page immediately with an empty table.
    # Data is fetched only when the user clicks Filter (AJAX POST).
    return render(
        request,
        "Report/oeereport.html",
        {
            "oee_results": oee_results,
            "report_truncated": truncated,
            "max_rows": MAX_ROWS,
            "all_machines": all_machines,
            "all_shifts": all_shifts,
            "selected_machine": selected_machine,
            "selected_shift": selected_shift,
            "start_date": start_date,
            "end_date": end_date,
        },
    )
