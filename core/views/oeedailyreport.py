"""Package/module `core.views.oeedailyreport`."""

from datetime import datetime
from datetime import time as dtime
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.oee_report_source import (
    apply_fanuc_machine_filter,
    fetch_live_daily_records,
    machines_by_oee_source,
    merge_and_cap,
)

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
    "planned": 1,
    "actual": 1,
    "total_parts": 1,
    "shift": 1,
    "created_at": 1,
    "date": 1,
}


def _default_yesterday_str():
    """Default Yesterday Str."""
    yesterday = datetime.now(ist).date() - timedelta(days=1)
    return yesterday.strftime("%Y-%m-%d")


def _normalize_filter_dates(start_date, end_date):
    """Keep the dates the user picked (including today, 08:00 → now)."""
    return start_date, end_date


def _date_range_query(start_date, end_date):
    """Date Range Query."""
    start_d = datetime.strptime(start_date, "%Y-%m-%d").date()
    end_d = datetime.strptime(end_date, "%Y-%m-%d").date()
    if end_d < start_d:
        raise ValueError("End date must be on or after start date.")
    if (end_d - start_d).days > MAX_REPORT_DAYS:
        raise ValueError(f"Date range cannot exceed {MAX_REPORT_DAYS} days.")

    start_bound = datetime.combine(start_d, dtime(0, 0), tzinfo=ist)
    end_exclusive = datetime.combine(end_d + timedelta(days=1), dtime(0, 0), tzinfo=ist)

    # Strictly filter on the business `date` field to avoid including records
    # from adjacent days that might have been created at the boundaries.
    return {
        "$or": [
            {"date": {"$gte": start_bound, "$lt": end_exclusive}},
            {"date": {"$gte": start_date, "$lte": end_date}},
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
    """Fetch and aggregate OEE records."""
    # We use an aggregation pipeline to group by machine and date.
    # This handles cases where multiple segments (day, night, etc.) exist for the same machine/date.
    pipeline = [
        {"$match": {**query, "segment": "full"}},  # Only full segment records
        {
            "$group": {
                "_id": {"machine": "$machine", "date": "$date"},
                "availability": {"$avg": "$availability"},
                "performance": {"$avg": "$performance"},
                "quality": {"$avg": "$quality"},
                "overall_oee": {"$avg": "$overall_oee"},
                "downtime": {"$sum": "$downtime"},
                "planned": {"$sum": "$planned"},
                "actual": {"$sum": {"$ifNull": ["$actual", "$total_parts"]}},
                "created_at": {"$max": "$created_at"},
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
    db, machine_report, query, start_date, end_date, plant_code, selected_machine
):
    """Fanuc rows from daily_oee_report + live 08:00–08:00 MBD / FOCAS rows."""
    fanuc_machines, live_machines = machines_by_oee_source(db, selected_machine)
    rows = []
    if apply_fanuc_machine_filter(query, fanuc_machines, selected_machine):
        fanuc_rows, _truncated = _fetch_oee_records(machine_report, query)
        rows.extend(fanuc_rows)
    rows.extend(
        fetch_live_daily_records(db, live_machines, start_date, end_date, plant_code)
    )
    return merge_and_cap(rows, MAX_ROWS)


def oeedailyreport(request):
    """OEE Daily Report — filtered by business `date`, capped row count."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    machine_report = db["daily_oee_report"]

    start_date = end_date = _default_yesterday_str()
    selected_machine = selected_shift = None
    query = {}
    truncated = False
    oee_results = []

    if request.method == "POST":
        start_date = request.POST.get("start_date") or start_date
        end_date = request.POST.get("end_date") or end_date
        selected_machine = request.POST.get("machine") or None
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

        if selected_machine:
            selected_machine = selected_machine.strip()
        if selected_shift:
            query["shift"] = selected_shift

        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            try:
                oee_results, truncated = _combined_daily_results(
                    db,
                    machine_report,
                    query,
                    start_date,
                    end_date,
                    plant_code,
                    selected_machine,
                )
            except Exception as exc:
                return JsonResponse({"error": str(exc)}, status=500)
            payload = {"oee_results": oee_results}
            if truncated:
                payload["truncated"] = True
                payload["max_rows"] = MAX_ROWS
            return JsonResponse(payload)
    else:
        query = _date_range_query(start_date, end_date)

    oee_results, truncated = _combined_daily_results(
        db,
        machine_report,
        query,
        start_date,
        end_date,
        plant_code,
        selected_machine,
    )

    return render(
        request,
        "Report/oeedailyreport.html",
        {
            "oee_results": oee_results,
            "report_truncated": truncated,
            "max_rows": MAX_ROWS,
            "selected_machine": selected_machine,
            "selected_shift": selected_shift,
            "start_date": start_date,
            "end_date": end_date,
        },
    )
