"""Views for daily production planning and related operations."""

import json
import traceback
from datetime import date, datetime, timedelta

from bson import ObjectId
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability
from core.utils import log_event


def Dailyplanproduction(request):  # pylint: disable=too-many-nested-blocks
    """
    Handle creation of daily production plans, including validation, insertion,
    and updating of related machine/process information.
    """

    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)

    # Load parts
    partno_collection = db["PMS_partno"]
    dailydata_collection = db["PMS_dailydata"]
    parts_cursor = partno_collection.find()
    parts = [
        {"id": str(part["_id"]), "part_name": part.get("part_name", "")}
        for part in parts_cursor
    ]

    if request.method == "POST":
        plan_date = request.POST.get("plan_date")
        start_time = request.POST.get("start_time")
        end_time = request.POST.get("end_time")
        part_name = request.POST.get("part_name")
        partno_id = request.POST.get("partno_id")
        employee_name = request.session.get("employee_name", "Unknown")
        process_count = int(request.POST.get("process_count", 0))

        try:
            plan_date_obj = datetime.strptime(plan_date, "%Y-%m-%d")
        except ValueError:
            messages.error(request, "Invalid date format.")
            return render(request, "Dailyplan/add_todayplan.html", {"parts": parts})

        try:
            # If partno_id is missing, look it up by part_name
            if not partno_id:
                matched = partno_collection.find_one({"part_name": part_name})
                partno_id = str(matched["_id"]) if matched else None

            if not partno_id:
                messages.error(request, "Part number ID not found.")
                return render(request, "Dailyplan/add_todayplan.html", {"parts": parts})

            # Check for duplicate plan
            dailydata_collection = db["PMS_dailydata"]
            existing_plan = dailydata_collection.find_one(
                {"plan_date": plan_date_obj, "part_name": part_name}
            )
            if existing_plan:
                messages.error(
                    request,
                    f"A plan for part '{part_name}' already exists on {plan_date}.",
                )
                return render(request, "Dailyplan/add_todayplan.html", {"parts": parts})

            process_updates = []
            now = datetime.utcnow()

            for i in range(process_count):
                process_name = request.POST.get(f"process_name_{i}")
                old_process_name = request.POST.get(f"old_process_name_{i}")
                machine_description = request.POST.get(f"machine_description_{i}")
                planned_qty_raw = request.POST.get(f"planned_qty_{i}", "0")

                try:
                    planned_qty = int(planned_qty_raw)
                except ValueError:
                    planned_qty = 0

                # Insert daily plan record
                dailydata_collection.insert_one(
                    {
                        "plan_date": plan_date_obj,
                        "start_time": start_time,
                        "end_time": end_time,
                        "part_name": part_name,
                        "process_name": process_name,
                        "machine_description": machine_description,
                        "planned_quantity": planned_qty,
                        "employee_name": employee_name,
                        "created_at": now,
                    }
                )

                # Prepare process update
                process_updates.append(
                    {
                        "processName": process_name,
                        "oldProcessName": old_process_name,
                        "machine_description": machine_description,
                        "updatedAt": now,
                    }
                )

            # Update machine descriptions in cell_collection
            cell_collection = db["PMS_oee_cell"]
            document = cell_collection.find_one(
                {"$or": [{"_id": ObjectId(partno_id)}, {"part_name": part_name}]}
            )

            if not document:
                messages.error(request, "Cell data not found for the selected part.")
                return render(request, "Dailyplan/add_todayplan.html", {"parts": parts})

            for proc in process_updates:
                found = False
                for i, cell in enumerate(document.get("processes", [])):
                    for j, sub_proc in enumerate(cell.get("process", [])):
                        if (
                            sub_proc.get("machine_description")
                            == proc["machine_description"]
                            and sub_proc.get("processName") == proc["oldProcessName"]
                        ):
                            update_path = f"processes.{i}.process.{j}"
                            update_fields = {
                                f"{update_path}.updatedAt": proc["updatedAt"],
                                f"{update_path}.processName": proc["processName"],
                            }
                            cell_collection.update_one(
                                {"_id": document["_id"]}, {"$set": update_fields}
                            )
                            found = True
                            break
                    if found:
                        break

                if not found:
                    new_process = {
                        "processName": proc["processName"],
                        "machine_description": proc["machine_description"],
                        "processStatus": "Active",
                        "createdAt": now,
                        "updatedAt": proc["updatedAt"],
                    }
                    cell_collection.update_one(
                        {"_id": document["_id"]},
                        {"$push": {"processes.0.process": new_process}},
                    )

            messages.success(request, "Plan saved and machine info updated!")
            return redirect("daily_planlist")

        except Exception:
            log_event(
                request,
                3,
                f"An error occurred while updating plan status:\n{traceback.format_exc()}",
            )
            messages.error(request, f"An error occurred: {traceback.format_exc()}")
            return render(request, "Dailyplan/add_todayplan.html", {"parts": parts})

    return render(request, "Dailyplan/add_todayplan.html", {"parts": parts})


def get_machines_by_partname(request):
    """Retrieve machines associated with a given part name."""
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    part_name = request.POST.get("part_name")
    cell_collection = db["PMS_oee_cell"]
    part_doc = cell_collection.find_one({"part_name": part_name})
    results = []

    if part_doc and "processes" in part_doc:
        for process_group in part_doc["processes"]:
            for process in process_group.get("process", []):
                description = process.get("description", "")
                for machine in process.get("machines", []):
                    results.append(
                        {
                            "description": description,
                            "machine_name": machine.get("machineName", ""),
                        }
                    )
    print(results, "resultsssssssssssssssssss")
    return JsonResponse({"data": results})


@require_POST
def get_processes_by_part(request):
    """Get distinct processes associated with a given part."""
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    part_name = request.POST.get("part_name")
    cell_collection = db["PMS_oee_cell"]
    part_doc = cell_collection.find_one({"part_name": part_name})

    process_names = set()
    if part_doc and "processes" in part_doc:
        for process_group in part_doc["processes"]:
            for process in process_group.get("process", []):
                process_names.add(process.get("processName"))

    data = [{"id": name, "name": name} for name in sorted(process_names)]
    return JsonResponse(data, safe=False)


@require_POST
def get_machines_by_process(request):
    """Get Machines By Process."""
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    # Get machines associated with a specific process of a part.
    part_name = request.POST.get("part_name")
    process_name = request.POST.get("process_name")
    cell_collection = db["PMS_oee_cell"]
    part_doc = cell_collection.find_one({"part_name": part_name})

    machine_descriptions = set()
    if part_doc and "processes" in part_doc:
        for process_group in part_doc["processes"]:
            for process in process_group.get("process", []):
                if process.get("processName") == process_name:
                    machine_descriptions.add(process.get("machine_description"))

    data = [{"id": m, "description": m} for m in sorted(machine_descriptions)]
    return JsonResponse(data, safe=False)


def daily_planlist(request):
    """
    Renders a list of daily production plans with optional filtering,
    including process name and machine description.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    dailydata_collection = db["PMS_dailydata"]
    status_collection = db["statusdailyplan"]
    partno_collection = db["PMS_partno"]
    start_date_str = request.GET.get("start_date", "")
    end_date_str = request.GET.get("end_date", "")

    query = {}

    if start_date_str and end_date_str:
        try:
            start = datetime.strptime(start_date_str, "%Y-%m-%d")
            end = datetime.strptime(end_date_str, "%Y-%m-%d")
            end = end.replace(hour=23, minute=59, second=59)
            query["updated_date"] = {"$gte": start, "$lte": end}
        except ValueError:
            log_traceability(
                request=None,
                level=2,
                message=(
                    "Invalid date format for start_date or end_date: "
                    f"{start_date_str}, {end_date_str}"
                ),
            )

    plan_id_str = request.GET.get("plan_id", "")
    if plan_id_str:
        try:
            query["plan_id"] = ObjectId(plan_id_str)
        except Exception:
            log_traceability(
                request=None,
                level=2,
                message=f"Invalid plan_id format: {plan_id_str}",
            )

    part_id_to_name = {}
    dailydata_collection = db["PMS_dailydata"]
    all_part_ids = dailydata_collection.distinct("part_id")
    for pid in all_part_ids:
        try:
            part = partno_collection.find_one({"_id": ObjectId(pid)})
            if part:
                part_id_to_name[str(pid)] = part.get("part_name", "Unknown")
        except Exception:
            part_id_to_name[str(pid)] = "Unknown"

    data_cursor = status_collection.find(query)

    plan_list = []
    for doc in data_cursor:
        plan_id = doc.get("plan_id")
        part_name = doc.get("part_name")
        planned_quantity = doc.get("planned_quantity")
        status = doc.get("status")
        updated_date = doc.get("updated_at")
        process_name = doc.get("process_name", "N/A")
        machine_description = doc.get("machine_description", "N/A")
        start_time = doc.get("start_time")
        end_time = doc.get("end_time")

        plan_list.append(
            {
                "plan_id": plan_id,
                "status": status,
                "part_name": part_name,
                "planned_quantity": planned_quantity,
                "updated_date": updated_date,
                "process_name": process_name,
                "machine_description": machine_description,
                "start_time": start_time,
                "end_time": end_time,
            }
        )

    return render(
        request,
        "Dailyplan/dailyplan_list.html",
        {
            "plan_list": plan_list,
            "start_date": start_date_str,
            "end_date": end_date_str,
        },
    )


def policy(request):
    """
    Renders the policy page showing plans for the current week (Monday to Sunday).
    Filters plans based on their plan_date.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    partno_collection = db["PMS_partno"]
    status_collection = db["statusdailyplan"]
    today = date.today()
    start_of_week = today - timedelta(days=today.weekday())  # Monday
    end_of_week = start_of_week + timedelta(days=6)  # Sunday

    plans = list(db["PMS_dailydata"].find())
    part_names = {plan.get("part_name") for plan in plans if "part_name" in plan}
    part_id_to_name = {}

    for pid in part_names:
        if pid:
            try:
                part_obj = partno_collection.find_one({"part_name": pid})
                if part_obj:
                    part_id_to_name[pid] = part_obj.get("part_name", "Unknown")
                else:
                    part_id_to_name[pid] = "Unknown"
            except Exception:
                part_id_to_name[pid] = "Unknown"

    filtered_plans = []
    for plan in plans:
        plan_date = plan.get("plan_date")
        if plan_date:
            plan_date_only = (
                plan_date.date() if hasattr(plan_date, "date") else plan_date
            )
            if start_of_week <= plan_date_only <= end_of_week:
                part_name = plan.get("part_name")
                plan["part_name"] = part_id_to_name.get(part_name, "Unknown")
                plan["plan_date"] = plan_date_only
                plan["process_name"] = plan.get("process_name", "N/A")
                plan["machine_description"] = plan.get("machine_description", "N/A")
                filtered_plans.append(plan)

    statuses = status_collection.find(
        {
            "plan_id": {
                "$in": [
                    plan["plan_date"].strftime("%Y-%m-%d") for plan in filtered_plans
                ]
            }
        }
    )
    status_map = {doc["plan_id"]: doc["status"] for doc in statuses}

    return render(
        request,
        "Dailyplan/policy.html",
        {"plan_list": filtered_plans, "today": today, "status_map": status_map},
    )


def update_plan_status(request):  # pylint: disable=too-many-nested-blocks
    """
    Adds a new plan status record (accept/reject) into the status_collection,
    and removes the plan from dailydata_collection if needed.
    Also stores process_name and machine_description.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    dailydata_collection = db["PMS_dailydata"]
    status_collection = db["statusdailyplan"]
    partno_collection = db["PMS_partno"]
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            plan_id = data.get("plan_id")
            status = data.get("status")
            part_name = data.get("part_name")
            planned_qty = data.get("planned_quantity")
            process_name = data.get("process_name")
            machine_description = data.get("machine_description")
            start_time = data.get("start_time")
            end_time = data.get("end_time")
            created_at = data.get("created_at")

            if not plan_id or status not in ["accepted", "rejected"]:
                log_event(
                    request,
                    level=3,
                    message="Invalid data provided for plan status update.",
                )
                return JsonResponse({"error": "Invalid data"}, status=400)

            # Add new document
            insert_new_doc = {
                "plan_id": plan_id,
                "status": status,
                "part_name": part_name,
                "planned_quantity": planned_qty,
                "process_name": process_name,
                "machine_description": machine_description,
                "start_time": start_time,
                "end_time": end_time,
                "created_date": datetime.now(),
                "updated_at": created_at,
            }

            status_collection.insert_one(insert_new_doc)

            # Remove from dailydata_collection if exists
            if plan_id and part_name:
                part_doc = partno_collection.find_one({"part_name": part_name})
                if part_doc and "_id" in part_doc:
                    try:
                        plan_date_obj = datetime.strptime(plan_id, "%Y-%m-%d")
                    except ValueError:
                        plan_date_obj = None

                    if plan_date_obj:
                        match_doc = dailydata_collection.find_one(
                            {"plan_date": plan_date_obj, "part_name": part_name}
                        )
                        if match_doc:
                            dailydata_collection.delete_one(
                                {"plan_date": plan_date_obj, "part_name": part_name}
                            )
                        else:
                            return JsonResponse(
                                {"error": "No matching plan found for deletion"},
                                status=404,
                            )
            log_event(request, level=1, message="Plan status updated successfully.")
            return JsonResponse(
                {"message": "Status added and plan removed successfully"}
            )

        except Exception:
            log_event(
                request,
                level=3,
                message=f"Error updating plan status: {traceback.format_exc()}",
            )
            return JsonResponse({"error": str(traceback.format_exc())}, status=500)
    log_event(
        request, level=3, message="Invalid request method for update_plan_status."
    )
    return JsonResponse({"error": "Invalid method"}, status=405)
