"""Package/module `core.views.setup_inspection`."""

import json
import traceback
from django.shortcuts import render, redirect
from django.http import JsonResponse
from datetime import datetime
from core.mongo_connection import get_db_connection_machine
from django.contrib import messages


def setup_inspection_report(request):
    """Setup Inspection Report."""
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    # Fetch only required fields
    data = list(
        db["setup_inspection"].find(
            {},
            {
                "_id": 0,
                "operator_id": 1,
                "machine_id": 1,
                "work_order": 1,
                "shift": 1,
                "setup_count": 1,
                "approved_count": 1,
                "rejected_count": 1,
                "status": 1,
                "timestamp": 1,
            },
        )
    )
    # Convert timestamp for template
    for item in data:
        if isinstance(item.get("timestamp"), datetime):
            item["timestamp"] = item["timestamp"].strftime("%Y-%m-%d %H:%M:%S")

    return render(request, "Quality/setup_inspection.html", {"setup_report": data})


def setup_inspection_filter(request):
    """Setup Inspection Filter."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    start_date = request.POST.get("start_date")
    end_date = request.POST.get("end_date")
    work_order = request.POST.get("work_order")

    query = {}

    if start_date and end_date:
        query["timestamp"] = {
            "$gte": datetime.strptime(start_date, "%Y-%m-%d"),
            "$lte": datetime.strptime(end_date + " 23:59:59", "%Y-%m-%d %H:%M:%S"),
        }

    if work_order:
        query["work_order"] = work_order

    data = list(
        db["setup_inspection"].find(
            query,
            {
                "_id": 0,
                "operator_id": 1,
                "machine_id": 1,
                "work_order": 1,
                "shift": 1,
                "setup_count": 1,
                "approved_count": 1,
                "rejected_count": 1,
                "status": 1,
                "timestamp": 1,
            },
        )
    )

    for d in data:
        if isinstance(d.get("timestamp"), datetime):
            d["timestamp"] = d["timestamp"].strftime("%Y-%m-%d %H:%M:%S")

    return JsonResponse({"setup_report": data})


def approve_setup_workorder(request):
    """Approve Setup Workorder."""
    try:
        if request.method == "POST":

            plant_code = request.session.get("plant_code")
            if not plant_code:
                return JsonResponse(
                    {"error": "Your session has expired. Please log in again."},
                    status=400,
                )

            work_order = request.POST.get("work_order")
            machine_id = request.POST.get("machine_id")
            date = request.POST.get("date")

            setup_count = int(request.POST.get("setup_count", 0))
            approved_count = int(request.POST.get("approved_count", 0))
            rejected_count = int(request.POST.get("rejected_count", 0))

            if not all([work_order, machine_id, date]):
                return JsonResponse({"error": "Missing required fields"}, status=400)

            employee_code = request.session.get("employee_name", "Unknown")

            db = get_db_connection_machine(plant_code)

            collection = db["setup_inspection"]

            result = collection.update_one(
                {
                    "work_order": work_order,
                    "machine_id": machine_id,
                },
                {
                    "$set": {
                        "setup_count": setup_count,
                        "approved_count": approved_count,
                        "rejected_count": rejected_count,
                        "status": "Approved",
                        "approved_by": employee_code,
                        "approved_at": datetime.now(),
                    }
                },
            )

            return JsonResponse(
                {
                    "message": "Setup inspection approved successfully",
                    "modified_count": result.modified_count,
                }
            )

        return JsonResponse({"error": "Invalid request method"}, status=400)

    except Exception as e:
        return JsonResponse({"error": f"Server error: {str(e)}"}, status=500)
