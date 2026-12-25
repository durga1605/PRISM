"""Module for machine cost calculations and reporting."""

# pylint: disable=R0801

import json
from datetime import datetime

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.dateparse import parse_date

from core.mongo_connection import get_db_connection_machine
from core.utils import log_event
from core.views.logs import PMS_logs


def calculate_hours_from_db(request, machine_name, start_date=None, end_date=None):
    """
    Calculates running hours, total cost, record count, and downtime cost for a machine
    between the specified start and end dates.
    Fetches data from MongoDB collections and computes the required metrics.
    Returns running_hours, total_cost, total_count, and total_cost_loss.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    collection = db["PMS_machine"]
    cost_perhr = db["PMS_costing"]

    cost_doc = cost_perhr.find_one(
        {"machine_name": machine_name}, {"_id": 0, "cost": 1}
    )
    cost_per_hr = cost_doc["cost"] if cost_doc and "cost" in cost_doc else 0

    current_date = datetime.now()

    # Too many local variables warning suppressed by keeping logic concise
    if start_date is None and end_date is None:
        start_time = current_date.replace(hour=0, minute=0, second=0, microsecond=0)
        end_time = current_date.replace(
            hour=23, minute=59, second=59, microsecond=999999
        )
    else:
        start_date = datetime.strptime(start_date, "%Y-%m-%d")
        end_date = datetime.strptime(end_date, "%Y-%m-%d")
        start_time = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
        end_time = end_date.replace(hour=23, minute=59, second=59, microsecond=999999)

    query = {
        "timestamp": {"$gte": start_time, "$lte": end_time},
        "relay_status": 1,
        "machinename": machine_name,
    }
    fields = {"relay_status": 1, "timestamp": 1, "_id": 0}
    results = collection.find(query, fields).sort("timestamp", 1)

    first_record = None
    last_record = None
    total_count = 0

    first_record_loss = None
    last_record_loss = None
    total_count_loss = 0
    running_hours = 0
    total_cost = 0
    total_cost_loss = 0

    losquery = {
        "timestamp": {"$gte": start_time, "$lte": end_time},
        "relay_status": 0,
        "machinename": machine_name,
    }
    losfields = {"timestamp": 1, "_id": 0}
    losresults = collection.find(losquery, losfields).sort("timestamp", 1)
    for record1 in losresults:
        if first_record_loss is None:
            first_record_loss = record1
        last_record_loss = record1
        total_count_loss += 1

    if first_record_loss and last_record_loss:
        time_difference = last_record_loss["timestamp"] - first_record_loss["timestamp"]
        Downtime_hours = round(time_difference.total_seconds() / 3600, 2)
        cost_per_hour = cost_per_hr
        total_cost_loss = Downtime_hours * cost_per_hour

    for record in results:
        if first_record is None:
            first_record = record
        last_record = record
        total_count += 1

    if first_record and last_record:
        time_difference = last_record["timestamp"] - first_record["timestamp"]
        running_hours = round(time_difference.total_seconds() / 3600, 2)
        cost_per_hour = cost_per_hr
        total_cost = running_hours * cost_per_hour

    return running_hours, total_cost, total_count, total_cost_loss


def calculate_running_hours(request):
    """
    Handles POST requests to calculate running hours and costs for a machine.
    Expects JSON data with machine_name, start_date, and end_date.
    Returns a JSON response with calculated metrics or an error message.
    Renders the machine cost page on GET requests.
    """
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            machine_name = data.get("machine_name")
            start_date = data.get("start_date")
            end_date = data.get("end_date")

            if not machine_name or not start_date or not end_date:
                return JsonResponse(
                    {
                        "error": "Missing required fields: machine_name, start_date, or end_date"
                    },
                    status=400,
                )
            running_hours, total_cost, total_count, total_cost_loss = (
                calculate_hours_from_db(machine_name, start_date, end_date)
            )
            context = {
                "running_hours": running_hours,
                "total_cost": total_cost,
                "total_count": total_count,
                "total_cost_loss": total_cost_loss,
            }
            return JsonResponse(context)
        except Exception as e:
            PMS_logs(
                module="Machine Cost",
                level="ERROR",
                message=f"Error calculating running hours: {e}",
                request=request,
                extra_data={
                    "machine_name": machine_name,
                    "start_date": start_date,
                    "end_date": end_date,
                },
            )
            return JsonResponse({"error": str(e)}, status=400)

    return render(request, "MachineCost/machinecost.html")


def add_cost(request):
    """
    Handles the addition of cost information for a machine.
    On GET: Renders the add cost form with available machines.
    On POST: Validates and inserts cost data, or shows error messages.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    costing = db["PMS_costing"]
    machine = db["PMS_machine_info"]
    machines = list(machine.find({}, {"_id": 0, "machine_name": 1}))

    if request.method == "POST":
        machine_name = request.POST.get("machine_name")
        cost = request.POST.get("cost")

        if machine_name and cost:
            if costing.find_one({"machine_name": machine_name}):
                log_event(
                    request,
                    2,
                    f"Duplicate cost entry attempt for machine: {machine_name}",
                )
                PMS_logs(
                    module="Machine Cost",
                    level="WARNING",
                    message=f"Duplicate cost entry attempt for machine: {machine_name}",
                    request=request,
                    extra_data={"machine_name": machine_name, "cost": cost},
                )
                messages.error(request, "Cost for this machine has already been added.")
            else:
                try:
                    costing.insert_one(
                        {
                            "machine_name": machine_name,
                            "cost": float(cost),
                            "updated_date": datetime.now(),
                        }
                    )
                    log_event(
                        request, 1, f"Added cost ₹{cost} for machine: {machine_name}"
                    )
                    PMS_logs(
                        module="Machine Cost",
                        level="INFO",
                        message=f"Added cost ₹{cost} for machine: {machine_name}",
                        request=request,
                        extra_data={"machine_name": machine_name, "cost": cost},
                    )
                    messages.success(request, "Cost added successfully!")
                    return redirect("add_cost")
                except Exception as e:
                    PMS_logs(
                        module="Machine Cost",
                        level="ERROR",
                        message=f"Failed to add cost for machine {machine_name}: {e}",
                        request=request,
                        extra_data={"machine_name": machine_name, "cost": cost},
                    )
                    messages.error(request, f"Failed to add cost: {e}")
        else:
            PMS_logs(
                module="Machine Cost",
                level="WARNING",
                message="Add cost failed: missing required fields",
                request=request,
            )
            messages.error(request, "all fields are required")
    return render(request, "MachineCost/add_cost.html", {"machines": machines})


def machinecost_report(request):
    """
    Renders the machine cost report page.

    Handles GET and POST requests to filter the machine cost report
    based on process name and date range. Connects to the MongoDB
    database to retrieve and display cost-related data for machines.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    costing_collection = db["PMS_costing"]
    start_date = None
    end_date = None

    # Default: fetch all
    query = {}

    if request.method == "POST":
        start_date_str = request.POST.get("start_date")
        end_date_str = request.POST.get("end_date")

        if start_date_str:
            start_date = parse_date(start_date_str)
        if end_date_str:
            end_date = parse_date(end_date_str)

        if start_date and end_date:
            query["updated_date"] = {
                "$gte": datetime.combine(start_date, datetime.min.time()),
                "$lte": datetime.combine(end_date, datetime.max.time()),
            }

    # Fetch filtered or all documents
    try:
        machines = list(
            costing_collection.find(
                query, {"_id": 0, "machine_name": 1, "cost": 1, "updated_date": 1}
            )
        )
        PMS_logs(
            module="Machine Cost",
            level="INFO",
            message="Machine cost report generated",
            request=request,
            extra_data={
                "start_date": start_date_str if start_date else "",
                "end_date": end_date_str if end_date else "",
                "record_count": len(machines),
            },
        )
    except Exception as e:
        PMS_logs(
            module="Machine Cost",
            level="ERROR",
            message=f"Failed to generate machine cost report: {e}",
            request=request,
            extra_data={
                "start_date": start_date_str if start_date else "",
                "end_date": end_date_str if end_date else "",
            },
        )
        machines = []

    return render(
        request,
        "MachineCost/machinecostreport.html",
        {
            "machines": machines,
            "start_date": start_date_str if start_date else "",
            "end_date": end_date_str if end_date else "",
        },
    )
