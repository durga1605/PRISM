"""Views for cell/process management and related AJAX endpoints."""

import json
import traceback
from datetime import datetime

from bson import ObjectId
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.utils import log_event
from core.views.logs import PMS_logs
from core.views.mainviews import mongo_login_required

from ..Callbapi import call_bapi


@mongo_login_required
def add_process(request, partno_id):
    """
    Saves process data where each process contains a list of machine descriptions,
    and each machine description contains a list of machines.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:

        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    collection = db["PMS_oee_cell"]
    parts_collection = db["PMS_partno"]

    part_name = None
    try:
        data = json.loads(request.body)
        controlplanno = data.get("controlplanno")
        processes = data.get("processes", [])

        part_doc = parts_collection.find_one({"_id": ObjectId(partno_id)})
        part_name = part_doc.get("part_name") if part_doc else None
        sap_plant_code = part_doc.get("sap_plant_code") if part_doc else None

        doc = {
            "partno_id": partno_id,
            "part_name": part_name,
            "sap_plant_code": sap_plant_code,
            "controlplanno": controlplanno,
            "processes": [],
        }

        for cell in processes:
            cell_entry = {
                "cell_id": cell.get("cell_id"),
                "cell_name": cell.get("cell_name"),
                "process": [],
            }

            for proc in cell.get("process", []):
                description = proc.get("description")
                sno = proc.get("sno")
                is_checked = proc.get("isChecked", 0)

                machines = []
                for m in proc.get("machines", []):
                    machines.append(
                        {
                            "machineName": m.get("processName"),
                            "processStatus": m.get("processStatus"),
                            "cycleTime": m.get("cycleTime"),
                            "setupTime": m.get("setupTime"),
                            "createdAt": datetime.now(),
                        }
                    )

                cell_entry["process"].append(
                    {
                        "sno": sno,
                        "description": description,
                        "isChecked": is_checked,
                        "machines": machines,
                    }
                )

            doc["processes"].append(cell_entry)

        collection.insert_one(doc)

        PMS_logs(
            module="Cell/Process",
            level="INFO",
            message=f"Process data saved for part '{part_name}'",
            request=request,
            extra_data={
                "partno_id": partno_id,
                "part_name": part_name,
                "controlplanno": controlplanno,
                "process_count": len(processes),
            },
        )
        log_event(request, 1, "Create Master Process added")
        return JsonResponse(
            {
                "success": True,
                "message": "Process data saved successfully!",
                "redirect_url": "/projectlist/",
            }
        )
    except Exception:
        PMS_logs(
            module="Cell/Process",
            level="ERROR",
            message=f"Error adding process for partno {partno_id}: {traceback.format_exc()}",
            request=request,
            extra_data={"partno_id": partno_id},
        )
        log_event(
            request,
            3,
            "Error adding process:\n" + traceback.format_exc(),
        )
        return JsonResponse(
            {
                "success": False,
                "message": "An error occurred while saving process data.",
            },
            status=400,
        )


def get_process_machine_data(request):
    """Get process and machine data from SAP material code."""

    if request.method == "POST":
        try:
            material = request.POST.get("material")
            plantCode = request.POST.get("sap_plant_code")
            process_input_data = call_bapi(
                "ZPP_FM_MATWORKCENTER_DET",
                {"PLANT": plantCode, "OLD_MATERIAL": material, "LV_FLAG": "M"},
            )
            print(process_input_data, "process_input_data")
            process_data = process_input_data["data"].get("IT_WORKCENTER_DET", [])
            process_result = [
                {
                    "MATERIAL": item["MATERIAL"],
                    "WORK_CENTER": item["WORK_CENTER"],
                    "DESCRIPTION": item.get("DESCRIPTION", ""),
                }
                for item in process_data
            ]
            print(process_result, "process_result")
            machine_data = []
            process_dict = {}

            for entry in process_result:
                process_name = entry["MATERIAL"]
                machine_no = entry["WORK_CENTER"]
                description = entry.get("DESCRIPTION", "")

                if process_name not in process_dict:
                    process_dict[process_name] = {
                        "machine_nos": [],
                        "description": description,
                    }

                process_dict[process_name]["machine_nos"].append(machine_no)

            for process, details in process_dict.items():
                machine_data.append(
                    {
                        "process_name": process,
                        "machine_nos": details["machine_nos"],
                        "description": details.get("description", ""),
                    }
                )

            return JsonResponse({"machine_data": machine_data})

        except Exception:
            PMS_logs(
                module="Cell/Process",
                level="ERROR",
                message=f"Error fetching process/machine data: {traceback.format_exc()}",
                request=request,
                extra_data={"material": material, "sap_plant_code": plantCode},
            )
            log_event(request, 1, traceback.format_exc())
            return JsonResponse({"error": "Something Went Wrong"}, status=500)

    return JsonResponse({"error": "Invalid request method"}, status=400)


@mongo_login_required
def Station(request, partno_id):
    """
    Renders the station page for a given part number.
    Fetches the project details from the database and passes them to the template.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:

        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    project_collection = db["PMS_partno"]
    project = project_collection.find_one({"_id": ObjectId(partno_id)})
    part_number = project.get("part_number")
    sap_plant_code = project.get("sap_plant_code")
    log_event(request, 1, "Create Master Process accessed")

    return render(
        request,
        "Cell/station.html",
        {
            "project": project,
            "partno_id": partno_id,
            "part_number": part_number,
            "sap_plant_code": sap_plant_code,
        },
    )


def machine_dropdown(request):
    """
    Returns a JSON response containing a list of all machine names.
    Used to populate machine dropdowns in the UI.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:

        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    machine_collection = db["PMS_machine_info"]
    machines = machine_collection.find(
        {}, {"_id": 0, "serial_number": 1, "machine_name": 1}
    )

    machine_names = []
    for machine in machines:
        serial_number = str(machine.get("serial_number", "")).strip()
        machine_name = str(machine.get("machine_name", "")).strip()

        # Prefer human-readable machine name for dropdowns (planning, filters).
        # Fallback to serial_number only when machine_name is missing.
        if machine_name:
            machine_names.append(machine_name)
        elif serial_number:
            machine_names.append(serial_number)

    machine_names = sorted({m for m in machine_names if m})
    return JsonResponse({"machines": machine_names})


def machine_status(request, machine_name):
    """
    Returns the status of a machine given its name as a JSON response.

    """
    try:
        plant_code = ""
        if not plant_code:
            plant_code = request.session.get("plant_code")

        if not plant_code:

            messages.error(request, "Your session has expired. Please log in again.")
            return redirect("signin")
        db = get_db_connection_machine(plant_code)
        machine_collection = db["PMS_machine_info"]
        machine = machine_collection.find_one(
            {"machine_name": machine_name}, {"_id": 0, "status": 1}
        )

        if machine:
            return JsonResponse({"machine_status": machine.get("status", "Unknown")})
        return JsonResponse({"machine_status": "Not Found"})
    except (TypeError, ValueError) as e:
        PMS_logs(
            module="Cell/Process",
            level="ERROR",
            message=f"Invalid input for machine status '{machine_name}': {e}",
            request=request,
            extra_data={"machine_name": machine_name},
        )
        return JsonResponse({"error": f"Invalid input: {e}"}, status=400)
    except Exception:
        PMS_logs(
            module="Cell/Process",
            level="ERROR",
            message=f"Error fetching machine status for '{machine_name}': {traceback.format_exc()}",
            request=request,
            extra_data={"machine_name": machine_name},
        )
        log_event(request, 3, traceback.format_exc())
        return JsonResponse({"error": str(traceback.format_exc())}, status=400)


@mongo_login_required
def editstation(request, partno_id):
    """
    Renders the station edit page for a given part number ID.
    Loads existing process and station data from MongoDB.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    partno_collection = db["PMS_partno"]
    process_collection = db["PMS_oee_cell"]

    part_doc = partno_collection.find_one({"_id": ObjectId(partno_id)})
    _ = part_doc.get("part_name", "")
    if not part_doc:
        return JsonResponse({"error": "Part number not found."}, status=404)
    station_data = process_collection.find_one({"partno_id": str(partno_id)})
    print(station_data, "station_data")
    log_event(request, 1, "Master Process edit page accessed")
    context = {
        "partno_id": str(partno_id),
        "project": {
            "part_name": part_doc.get("part_name", ""),
        },
        "part_number": part_doc.get("part_number", ""),
        "station_data": station_data if station_data else {},
        "station_data_json": json.dumps(
            station_data if station_data else {}, default=str
        ),
    }

    return render(request, "Cell/editstation.html", context)


@mongo_login_required
def update_process(request, partno_id):
    """Update Process."""
    part_name = "Unknown"
    if request.method == "POST":
        try:
            data = json.loads(request.body.decode("utf-8"))
            print(data, "sdddddddddddd")

            controlplanno = data.get("controlplanno")
            processes = data.get("processes", [])

            if not controlplanno:
                return JsonResponse(
                    {"success": False, "message": "Control Plan No is required"},
                    status=400,
                )

            plant_code = request.session.get("plant_code")
            if not plant_code:
                return JsonResponse(
                    {
                        "success": False,
                        "message": "Session expired. Please log in again.",
                    },
                    status=401,
                )

            db = get_db_connection_machine(plant_code)
            collection = db["PMS_oee_cell"]
            parts_collection = db["PMS_partno"]

            part_doc = parts_collection.find_one({"_id": ObjectId(partno_id)})
            part_name = part_doc.get("part_name") if part_doc else None

            new_processes = []
            for process_data in processes:
                cell_entry = {
                    "cell_id": process_data.get("cell_id"),
                    "cell_name": process_data.get("cell_name"),
                    "process": [],
                }

                for p in process_data.get("process", []):
                    machines = p.get("machines", [])

                    process_entry = {
                        "processno": p.get("sno"),
                        "description": p.get("description"),
                        "isChecked": p.get("isChecked", 0),
                        "machines": [],
                    }

                    for m in machines:
                        process_entry["machines"].append(
                            {
                                "machineName": m.get("machineName"),
                                "processStatus": m.get("processStatus"),
                                "cycleTime": m.get("cycleTime"),
                                "setupTime": m.get("setupTime"),
                                "createdAt": datetime.now(),
                            }
                        )

                    cell_entry["process"].append(process_entry)

                new_processes.append(cell_entry)

            collection.update_one(
                {"partno_id": str(partno_id)},
                {
                    "$set": {
                        "controlplanno": controlplanno,
                        "part_name": part_name,
                        "processes": new_processes,
                    }
                },
                upsert=True,
            )
            PMS_logs(
                module="Cell/Process",
                level="INFO",
                message=f"Process data updated for part '{part_name}'",
                request=request,
                extra_data={
                    "partno_id": partno_id,
                    "part_name": part_name,
                    "controlplanno": controlplanno,
                    "process_count": len(processes),
                },
            )
            log_event(
                request,
                1,
                "Master Process editpage updated",
            )

            return JsonResponse(
                {"success": True, "message": "Process data updated successfully!"},
                status=200,
            )

        except Exception:
            PMS_logs(
                module="Cell/Process",
                level="ERROR",
                message=f"Error updating process for partno {partno_id}: {traceback.format_exc()}",
                request=request,
                extra_data={"partno_id": partno_id},
            )
            log_event(
                request,
                3,
                "Error updating process:\n" + traceback.format_exc(),
            )
            return JsonResponse(
                {"success": False, "message": traceback.format_exc()},
                status=500,
            )

    return JsonResponse(
        {"success": False, "message": "Invalid request method"},
        status=405,
    )
