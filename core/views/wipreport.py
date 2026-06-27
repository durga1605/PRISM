"""Package/module `core.views.wipreport`."""

import json
from django.contrib import messages
import traceback
from django.shortcuts import redirect, render
from django.http import JsonResponse
from datetime import datetime, time, timedelta
from core.mongo_connection import get_db_connection_machine
from django.shortcuts import render
from collections import defaultdict


def wipreport(request):
    """Wipreport."""
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:

        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    # Default: show today's data on initial page load
    today = datetime.now().date()
    start_of_today = datetime.combine(today, time(0, 0, 0))
    end_of_today = datetime.combine(today, time(23, 59, 59))

    filters = {"timestamp": {"$gte": start_of_today, "$lte": end_of_today}}
    data = list(db["PCB_Trace"].find(filters, {"_id": 0}))

    for item in data:
        # Timestamp
        if isinstance(item.get("timestamp"), datetime):
            item["timestamp"] = item["timestamp"].strftime("%Y-%m-%d %H:%M:%S")

        # Start Time
        start = _coerce_trace_datetime(item.get("start_time"))
        if start:
            item["start_time"] = start.strftime("%Y-%m-%d %H:%M:%S")
        else:
            item["start_time"] = "-"

        # Complete Time
        completed = _coerce_trace_datetime(item.get("completed_time"))
        if completed:
            item["completed_time"] = completed.strftime("%Y-%m-%d %H:%M:%S")
        else:
            item["completed_time"] = "-"

        # Time Difference
        if start and completed:
            diff = completed - start

            total_seconds = int(diff.total_seconds())
            hours = total_seconds // 3600
            minutes = (total_seconds % 3600) // 60
            seconds = total_seconds % 60

            item["time_difference"] = f"{hours:02}:{minutes:02}:{seconds:02}"
        else:
            item["time_difference"] = "-"

    # Calculate total OK qty for initial load
    total_count = sum(int(item.get("ok_qty") or 0) for item in data)

    return render(
        request,
        "WipReport/wipreport.html",
        {"wipreport": data, "total_count": total_count},
    )


def wipreport_filter(request):
    """Wipreport Filter."""
    if request.method == "POST":
        plant_code = ""
        if not plant_code:
            plant_code = request.session.get("plant_code")

        if not plant_code:

            messages.error(request, "Your session has expired. Please log in again.")
            return redirect("signin")
        db = get_db_connection_machine(plant_code)
        collection = db["PCB_Trace"]

        filters = {}
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")
        process_name = request.POST.get("process_name")
        machine_id = request.POST.get("machine_id")
        work_order = request.POST.get("work_order")
        shift = (request.POST.get("shift") or "").strip()

        # If user provided any non-date filter and did not provide dates, do not
        # restrict by date so the user can see all related data for that criteria.
        has_non_date_filter = any([process_name, machine_id, work_order, shift])

        date_filter = {}
        # Parse provided dates and set time to start/end of day
        if start_date:
            sd = datetime.strptime(start_date, "%Y-%m-%d")
            date_filter["$gte"] = sd.replace(hour=0, minute=0, second=0, microsecond=0)
        if end_date:
            ed = datetime.strptime(end_date, "%Y-%m-%d")
            date_filter["$lte"] = ed.replace(
                hour=23, minute=59, second=59, microsecond=999999
            )

        # If no dates provided and no non-date filters, default to today's data
        if not start_date and not end_date and not has_non_date_filter:
            today = datetime.now().date()
            date_filter["$gte"] = datetime.combine(today, time(0, 0, 0))
            date_filter["$lte"] = datetime.combine(today, time(23, 59, 59))

        # Only add timestamp filter if we have at least one bound
        if date_filter:
            filters["timestamp"] = date_filter

        if process_name:
            filters["process_name"] = process_name
        if machine_id:
            filters["machine_id"] = machine_id
        if work_order:
            filters["work_order"] = work_order
        if shift:
            filters["shift"] = shift

        data = list(collection.find(filters, {"_id": 0}))
        for item in data:
            if isinstance(item.get("timestamp"), datetime):
                item["timestamp"] = item["timestamp"].strftime("%Y-%m-%d %H:%M:%S")

            start = _coerce_trace_datetime(item.get("start_time"))
            completed = _coerce_trace_datetime(item.get("completed_time"))

            item["start_time"] = start.strftime("%Y-%m-%d %H:%M:%S") if start else "-"

            item["completed_time"] = (
                completed.strftime("%Y-%m-%d %H:%M:%S") if completed else "-"
            )

            if start and completed:
                diff = completed - start

                total_seconds = int(diff.total_seconds())
                hours = total_seconds // 3600
                minutes = (total_seconds % 3600) // 60
                seconds = total_seconds % 60

                item["time_difference"] = f"{hours:02}:{minutes:02}:{seconds:02}"
            else:
                item["time_difference"] = "-"

        # Calculate total OK qty count (ensure integer conversion)
        total_count = sum(int(item.get("ok_qty") or 0) for item in data)
        return JsonResponse({"wipreport": data, "total_count": total_count})
    else:
        return JsonResponse({"error": "Invalid request"}, status=400)


def _coerce_trace_datetime(value):
    """Normalize PCB_Trace datetime fields for status checks and templates."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, dict) and "$date" in value:
        try:
            return datetime.fromisoformat(value["$date"].replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    return datetime.strptime(text[:19], fmt)
                except ValueError:
                    continue
    return None


def _parttrace_status(item, start_time, completed_time):
    """Derive timeline badge from actual start/complete timestamps."""
    if completed_time is not None:
        return "completed"
    if item.get("rejected_count") is not None:
        return "completed"
    if start_time is not None or item.get("timestamp"):
        return "in progress"
    return "pending"


def parttrace(request):
    """Parttrace."""
    plant_code = request.session.get("plant_code", "")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    # Read filters from POST params when the form is submitted (initial page load is GET)
    if request.method == "POST":
        start_date = request.POST.get("start_date", "").strip()
        end_date = request.POST.get("end_date", "").strip()
        work_order = request.POST.get("work_order", "").strip()
    else:
        start_date = ""
        end_date = ""
        work_order = ""

    # Build timestamp filter bounds
    date_filter = {}
    try:
        if start_date:
            sd = datetime.strptime(start_date, "%Y-%m-%d")
            date_filter["$gte"] = sd.replace(hour=0, minute=0, second=0, microsecond=0)
        if end_date:
            ed = datetime.strptime(end_date, "%Y-%m-%d")
            date_filter["$lte"] = ed.replace(
                hour=23, minute=59, second=59, microsecond=999999
            )
    except ValueError:
        messages.error(request, "Invalid date format. Use YYYY-MM-DD")
        return redirect(request.path)

    # Default to today's data if no date filters and no workorder provided
    if not start_date and not end_date and not work_order:
        today = datetime.now().date()
        date_filter["$gte"] = datetime.combine(today, time.min)
        date_filter["$lte"] = datetime.combine(today, time.max)

    # Build Mongo filters
    filters = {}
    if date_filter:
        filters["timestamp"] = date_filter
    if work_order:
        filters["$or"] = [{"Wo": work_order}, {"work_order": work_order}]

    # Query DB
    raw_data = list(db["PCB_Trace"].find(filters))

    timeline = {}
    for item in raw_data:
        part = item.get("Wo", item.get("work_order", "Unknown Part"))
        start_time = _coerce_trace_datetime(item.get("start_time"))
        completed_time = _coerce_trace_datetime(item.get("completed_time"))
        status = _parttrace_status(item, start_time, completed_time)

        process = {
            "process_name": item.get("machine_description", ""),
            "machine": item.get("machine_id", ""),
            "status": status,
            "start_time": start_time,
            "completed_time": completed_time,
            "date": _coerce_trace_datetime(item.get("timestamp")),
            "operator": item.get("operator_id", ""),
        }

        if part not in timeline:
            timeline[part] = {"Wo": part, "machines": []}

        timeline[part]["machines"].append(process)

    # Sort machines by datetime (use datetime.min when missing)
    for part_data in timeline.values():
        part_data["machines"].sort(key=lambda x: x["date"] or datetime.min)

    context = {
        "timeline": list(timeline.values()),
        "start_date": start_date,
        "end_date": end_date,
        "work_order": work_order,
    }
    return render(request, "WipReport/wiptrace.html", context)
