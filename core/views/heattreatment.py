"""Package/module `core.views.heattreatment`."""

import datetime
import json
from datetime import datetime

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from core.utils import get_db_connection_machine


@csrf_exempt
def add_heattreatment(request):
    """Add Heattreatment."""
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            heat_data = data.get("heat_data", [])

            plant_code = ""
            if not plant_code:
                plant_code = request.session.get("plant_code")

            if not plant_code:
                messages.error(
                    request, "Your session has expired. Please log in again."
                )
                return redirect("signin")

            db = get_db_connection_machine(plant_code)
            collection = db["PMS_heattreatment"]

            for process in heat_data:
                serial_no = process.get("serial_no")
                process_name = process.get("process_name")
                machines = process.get("machines", [])

                record = {
                    "serial_no": serial_no,
                    "process_name": process_name,
                    "machines": machines,
                }

                collection.insert_one(record)

            return JsonResponse({"message": "Heat treatment data saved successfully!"})
        except Exception as e:
            print("Error:", e)
            return JsonResponse({"error": "Failed to save data"}, status=500)
    return JsonResponse({"error": "Invalid request method"}, status=400)


def heattreatment(request):
    """Heattreatment."""
    plant_code = request.session.get("plant_code")
    machine_names = []

    if plant_code:
        db = get_db_connection_machine(plant_code)
        machine_collection = db["PMS_machine_info"]
        machine_data = machine_collection.find({}, {"machine_name": 1, "_id": 0})
        machine_names = [m["machine_name"] for m in machine_data]

    return render(
        request, "Heattreatment/addheattreatment.html", {"machines": machine_names}
    )


def list_heattreatment(request):
    """Render the report view with saved heat treatment data"""
    plant_code = request.session.get("plant_code")
    heat_data = []

    if plant_code:
        db = get_db_connection_machine(plant_code)
        collection = db["PMS_heattreatment"]
        records = collection.find({})
        for doc in records:
            heat_data.append(
                {
                    "serial_no": doc.get("serial_no"),
                    "process_name": doc.get("process_name"),
                    "machines": doc.get("machines", []),
                }
            )

    return render(
        request, "Heattreatment/heattreatmentlist.html", {"heat_data": heat_data}
    )


def heat_treatment_report(request):
    """Heat Treatment Report."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        raise ValueError("Plant code is required")

    db = get_db_connection_machine(plant_code)
    collection = db["heat_treatment"]

    query = {}

    if request.method == "POST":
        operator_id = request.POST.get("operator_id")
        scanned_machine = request.POST.get("scanned_machine")
        chargeno = request.POST.get("chargeno")
        batch_no = request.POST.get("batch_no")
        process_name = request.POST.get(
            "process_name",
        )
        work_order = request.POST.get("work_order")
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")
    else:
        operator_id = scanned_machine = chargeno = batch_no = process_name = (
            work_order
        ) = None
        start_date = end_date = None

    if operator_id:
        query["operator_id"] = operator_id

    if scanned_machine:
        query["scanned_machine"] = scanned_machine

    if chargeno:
        query["chargeno"] = chargeno

    if process_name:
        query["process_name"] = process_name

    if batch_no:
        query["batch_no.batch_no"] = batch_no

    if work_order:
        query["work_orders.workorder_no"] = {"$regex": work_order, "$options": "i"}

    # Default → today data
    if not start_date and not end_date:
        today = datetime.now().date()
        start_dt = datetime.combine(today, datetime.min.time())
        end_dt = datetime.combine(today, datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}

    elif start_date and end_date:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        start_dt = datetime.combine(start_dt.date(), datetime.min.time())
        end_dt = datetime.combine(end_dt.date(), datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}

    records = list(collection.find(query))

    return render(
        request,
        "Heattreatment/heattreatmentreport.html",
        {
            "records": records,
            "filters": request.POST if request.method == "POST" else {},
        },
    )


@csrf_exempt
@require_POST
def heat_treatment_report_filter(request):
    """Heat Treatment Report Filter."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["heat_treatment"]

    query = {}

    operator_id = request.POST.get("operator_id")
    scanned_machine = request.POST.get("scanned_machine")
    chargeno = request.POST.get("chargeno")
    batch_no = request.POST.get("batch_no")
    process_name = request.POST.get("process_name")
    work_order = request.POST.get("work_order")
    start_date = request.POST.get("start_date")
    end_date = request.POST.get("end_date")

    if operator_id:
        query["operator_id"] = operator_id
    if scanned_machine:
        query["scanned_machine"] = scanned_machine
    if chargeno:
        query["chargeno"] = chargeno
    if process_name:
        query["process_name"] = process_name
    if batch_no:
        query["batch_no.batch_no"] = batch_no
    if work_order:
        query["work_orders.workorder_no"] = {"$regex": work_order, "$options": "i"}

    # Default → today data
    if not start_date and not end_date:
        today = datetime.now().date()
        start_dt = datetime.combine(today, datetime.min.time())
        end_dt = datetime.combine(today, datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}
    elif start_date and end_date:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        start_dt = datetime.combine(start_dt.date(), datetime.min.time())
        end_dt = datetime.combine(end_dt.date(), datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}

    records = list(collection.find(query))

    # Prepare data for JSON response
    result = []
    for doc in records:
        result.append(
            {
                "chargeno": doc.get("chargeno", ""),
                "batch_no": [b.get("batch_no", "") for b in doc.get("batch_no", [])],
                "operator_id": doc.get("operator_id", ""),
                "scanned_machine": doc.get("scanned_machine", ""),
                "process_name": doc.get("process_name", ""),
                "start_time": (
                    doc.get("start_time").strftime("%Y-%m-%d %H:%M:%S")
                    if doc.get("start_time")
                    else ""
                ),
                "end_time": (
                    doc.get("end_time").strftime("%Y-%m-%d %H:%M:%S")
                    if doc.get("end_time")
                    else ""
                ),
                "work_orders": [
                    wo.get("workorder_no", "") for wo in doc.get("work_orders", [])
                ],
            }
        )

    return JsonResponse({"records": result})
