"""First stage work order entry views."""

from datetime import datetime
from datetime import time as dtime
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.utils import log_event
from core.views.mainviews import mongo_login_required

ist = ZoneInfo("Asia/Kolkata")


def _today_str():
    """Today's date as YYYY-MM-DD in IST."""
    return datetime.now(ist).strftime("%Y-%m-%d")


def _parse_date(value):
    """Parse YYYY-MM-DD into an IST-aware datetime (midnight)."""
    return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=ist)


@mongo_login_required
def first_stage_entry(request):
    """List work order entry records from MongoDB for first stage approval."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    collection = db["work_order_entry"]

    from_date = (request.GET.get("from_date") or "").strip() or _today_str()
    to_date = (request.GET.get("to_date") or "").strip() or _today_str()

    start = _parse_date(from_date)
    end_exclusive = _parse_date(to_date) + timedelta(days=1)
    query = {"timestamp": {"$gte": start, "$lt": end_exclusive}}

    records = []
    for doc in collection.find(query).sort("timestamp", -1):
        doc["id"] = str(doc.pop("_id"))
        doc["timestamp"] = _fmt_date(doc.get("timestamp"))
        doc["work_start_time"] = _fmt_date(doc.get("work_start_time"))
        doc["work_end_time"] = _fmt_date(doc.get("work_end_time"))
        records.append(doc)

    return render(
        request,
        "pressmachine/firststageentry.html",
        {
            "work_orders": records,
            "from_date": from_date,
            "to_date": to_date,
            "total_count": len(records),
        },
    )


@mongo_login_required
def first_stage_approve(request):
    """Approve a first stage work order entry by reference id."""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request method"}, status=405)

    reference_id = request.POST.get("reference_id")
    if not reference_id:
        return JsonResponse({"error": "Missing reference_id"}, status=400)

    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["work_order_entry"]

    try:
        ref_id = int(reference_id)
    except (TypeError, ValueError):
        return JsonResponse({"error": "Invalid reference_id"}, status=400)

    result = collection.update_one(
        {"reference_id": ref_id},
        {"$set": {"flag": 1, "approved": True}},
    )

    if result.matched_count == 0:
        return JsonResponse({"error": "Record not found"}, status=404)

    log_event(request, 1, f"First stage entry approved: reference_id={ref_id}")
    return JsonResponse({"success": True, "reference_id": ref_id})


def _fmt_date(value):
    """Format a Mongo `$date` dict or datetime to ISO string."""
    if isinstance(value, dict) and "$date" in value:
        return value["$date"]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value
