"""
Main views for machine and process management in the Traceability application.

This module provides views for listing, adding, and managing machines, processes,
sub-processes, and related SAP data, including AJAX endpoints for dynamic data retrieval.
"""

import json
import logging
import sys
import traceback  # Moved above third-party imports
from datetime import datetime

import pymongo
from bson import ObjectId
from bson.errors import InvalidId
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from pymongo.errors import PyMongoError

from core.mongo_connection import get_db_connection_machine
from core.views.logs import PMS_logs

from .mainviews import mongo_login_required
from .prepacking import fetch_bapi_workcenter_details, handle_json_exceptions

logger = logging.getLogger(__name__)


@mongo_login_required
def index(request):
    """
    Render the main index page.
    """
    return render(request, "index.html")


# @mongo_login_required
# def Process_list(request):
#     """
#     Display the list of main processes.
#     Handles database errors and suspicious operations.
#     """
#     plant_code = ""
#     try:
#         if not plant_code:
#             plant_code = request.session.get("plant_code")

#         if not plant_code:
#             # Cannot log without knowing which DB to use
#             raise ValueError("Plant code is required for logging traceability")
#         db = get_db_connection(plant_code)
#         collection = db["PMS_project"]

#         pipeline = [
#             {
#                 "$project": {
#                     "_id": 0,
#                     "project_id": {"$toString": "$_id"},
#                     "project_name": 1,
#                 }
#             }
#         ]

#         process_list = list(collection.aggregate(pipeline))
#         return render(
#             request, "process/main_process.html", {"process_list": process_list}
#         )

#     except pymongo.errors.PyMongoError as e:
#         logger.error("Database error while fetching processes: %s", e)
#         error_msg = "Database error occurred while fetching processes."
#         return render(request, "process/main_process.html", {"error": error_msg})

#     except SuspiciousOperation as e:
#         logger.warning("Suspicious operation detected: %s", e)
#         error_msg = "Invalid request."
#         return render(request, "process/main_process.html", {"error": error_msg})

#     except Exception as e:  # pylint: disable=broad-exception-caught
#         logging.critical("Unexpected error: %s\n%s", str(e), traceback.format_exc())
#         if isinstance(e, (KeyboardInterrupt, SystemExit)):
#             raise

#         logger.exception("Unexpected error in Process_list")
#         error_msg = "An unexpected error occurred."
#         return render(request, "process/main_process.html", {"error": error_msg})


@mongo_login_required
def sub_process_list(request):
    """Sub Process List."""
    print("In subprocess list view")
    # Display the list of sub-processes (alternative implementation).
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["sub_process"]
    raw_list = collection.find()

    process_list = []
    for doc in raw_list:
        doc["id"] = str(doc["_id"])
        del doc["_id"]
        process_list.append(doc)
    return render(
        request, "subprocess/sub_process_list.html", {"process_list": process_list}
    )


@mongo_login_required
def processseq(request, project_id):
    """Processseq."""
    print("In process sequence view")
    # Display the process sequence page for a given project ID.
    # Handles invalid ObjectId format.
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["sub_process"]

    try:
        project_obj_id = ObjectId(project_id)
    except InvalidId:
        PMS_logs(
            module="Final Assembly",
            level="ERROR",
            message=f"Invalid project_id in processseq: {project_id}",
            request=request,
            extra_data={"project_id": project_id},
        )
        # Invalid ObjectId format
        return render(
            request,
            "Finalassembly/edit_final_Ass.html",
            {"project_id": project_id, "project_name": "Invalid Project ID"},
        )

    process_data = collection.find_one({"_id": project_obj_id}, {"sub_process_name": 1})
    project_name = (
        process_data["sub_process_name"] if process_data else "Unknown Process"
    )

    return render(
        request,
        "Finalassembly/edit_final_Ass.html",
        {"project_id": project_id, "project_name": project_name},
    )


logger = logging.getLogger(__name__)


def _fetch_process_details(material_code, sap_plant_code):
    """
    Helper to fetch BAPI workcenter details and handle value errors.
    Returns process result, status, and error message if any.
    """
    try:
        return fetch_bapi_workcenter_details(material_code, sap_plant_code)
    except ValueError:
        logger.exception("Value error during BAPI fetch.")
        # Return a tuple indicating error state
        return None, None, "Invalid value encountered."


def _handle_unexpected_exception(e):
    """
    Handle unexpected exceptions by logging and returning a generic error response.
    """
    exc_type, exc_value, exc_traceback = sys.exc_info()
    tb_str = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
    logger.error("Unexpected error in get_sap_data_subprocess: %s\n%s", e, tb_str)
    return JsonResponse({"error": "An unexpected error occurred."}, status=500)


def get_sap_data_subprocess(request, object_id):
    """
    Retrieve SAP data for a subprocess using the provided object ID and material code.
    Handles invalid ObjectId, database errors, and unexpected exceptions.
    """
    material_code = request.GET.get("material_code")
    plant_code = ""
    if not material_code:
        return JsonResponse({"error": "Missing material_code parameter"}, status=400)

    try:
        if not plant_code:
            plant_code = request.session.get("plant_code")

        if not plant_code:
            # Cannot log without knowing which DB to use
            raise ValueError("Plant code is required for logging traceability")
        db = get_db_connection_machine(plant_code)
        collection = db["sub_process"]
        try:
            doc = collection.find_one({"_id": ObjectId(object_id)})
        except InvalidId:
            PMS_logs(
                module="Final Assembly",
                level="ERROR",
                message=f"Invalid ObjectId in get_sap_data_subprocess: {object_id}",
                request=request,
                extra_data={"object_id": object_id, "material_code": material_code},
            )
            logger.exception("Invalid ObjectId provided: %s", object_id)
            return JsonResponse({"error": "Invalid Object ID format."}, status=400)

        if not doc:
            return JsonResponse({"error": "Object not found"}, status=404)

        sap_plant_code = doc.get("sap_plant_code")
        sub_process_name = doc.get("sub_process_name")

        process_result, bapi_status, bapi_error = _fetch_process_details(
            material_code, sap_plant_code
        )

        if bapi_error:
            return JsonResponse(
                {"error": bapi_error},
                status=400 if bapi_error == "Invalid value encountered." else 500,
            )
        return _build_bapi_response(sub_process_name, process_result, bapi_status)

    except PyMongoError:
        PMS_logs(
            module="Final Assembly",
            level="ERROR",
            message="MongoDB error in get_sap_data_subprocess",
            request=request,
            extra_data={"object_id": object_id, "material_code": material_code},
        )
        logger.exception("MongoDB error occurred.")
        return JsonResponse({"error": "Database error occurred."}, status=500)

    except (KeyboardInterrupt, SystemExit):  # pylint: disable=try-except-raise
        raise

    except Exception as e:  # pylint: disable=broad-exception-caught
        PMS_logs(
            module="Final Assembly",
            level="ERROR",
            message=f"Unexpected error in get_sap_data_subprocess: {e}",
            request=request,
            extra_data={"object_id": object_id, "material_code": material_code},
        )
        return _handle_unexpected_exception(e)


def _build_bapi_response(sub_process_name, process_result, bapi_status):
    """
    Helper to build the BAPI JsonResponse for both mainviews and prepacking.
    """
    return JsonResponse(
        {
            "subprocess": (
                [{"sub_process_name": sub_process_name}] if sub_process_name else []
            ),
            "bapi_result": process_result,
            "status": bapi_status,
        }
    )


@mongo_login_required
def add_process(request):
    """Add Process."""
    print("In add process view")
    # Add a new process to the sub_process collection for a selected plant.
    # Handles duplicate and invalid entries, and logs traceability events.
    plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")

    db = get_db_connection_machine(plant_code)
    process_collection = db["sub_process"]
    project_collection = db["sapplant"]
    plant = list(project_collection.find())

    # Fetch the current list of subprocesses to always display in the table
    raw_list = process_collection.find()
    process_list = [{**doc, "id": str(doc["_id"])} for doc in raw_list]

    if request.method == "POST":
        plant_name_input = request.POST.get("plant_name")
        process_name = request.POST.get("process_name")
        sap_plant_code = None

        if plant_name_input and process_name:
            project = project_collection.find_one({"plant_name": plant_name_input})

            if project:
                sap_plant_code = project.get("sap_plant_code")
            else:
                messages.error(request, "Plant code not found...")

            if not project:

                messages.error(
                    request,
                    "Project name does not exist. Please check the provided name.",
                )
                return render(
                    request,
                    "Finalassembly/add_process.html",
                    {"plant": plant, "process_list": process_list},
                )

            existing_project = process_collection.find_one(
                {"plant_name": plant_name_input, "sub_process_name": process_name}
            )

            if existing_project:
                PMS_logs(
                    module="Final Assembly",
                    level="WARNING",
                    message=f"Duplicate sub-process '{process_name}' for plant '{plant_name_input}'",
                    request=request,
                    extra_data={
                        "plant_name": plant_name_input,
                        "sub_process_name": process_name,
                    },
                )

                messages.error(
                    request,
                    "Project with this name already exists for the selected plant.",
                )
                return render(
                    request,
                    "Finalassembly/add_process.html",
                    {"plant": plant, "process_list": process_list},
                )

            if sap_plant_code is not None:
                process_collection.insert_one(
                    {
                        "plant_name": plant_name_input,
                        "sub_process_name": process_name,
                        "sap_plant_code": sap_plant_code,
                    }
                )
                messages.success(request, "Process created successfully!")
                PMS_logs(
                    module="Final Assembly",
                    level="INFO",
                    message=f"Sub-process created: {process_name}",
                    request=request,
                    extra_data={
                        "plant_name": plant_name_input,
                        "sub_process_name": process_name,
                        "sap_plant_code": sap_plant_code,
                    },
                )

                # After inserting the new process, fetch the updated list of subprocesses
                raw_list = process_collection.find()
                process_list = [{**doc, "id": str(doc["_id"])} for doc in raw_list]
                return render(
                    request,
                    "Finalassembly/add_process.html",
                    {"plant": plant, "process_list": process_list},
                )

            messages.error(request, "SAP plant code missing. Cannot create process.")
            return render(
                request,
                "Finalassembly/add_process.html",
                {"plant": plant, "process_list": process_list},
            )

        messages.error(request, "Invalid input. Please provide all necessary details.")
        return render(
            request,
            "Finalassembly/add_process.html",
            {"plant": plant, "process_list": process_list},
        )

    # For GET request or when no process is added, render the process list
    return render(
        request,
        "Finalassembly/add_process.html",
        {"plant": plant, "process_list": process_list},
    )


@mongo_login_required
def add_process_list(request):
    """Add Process List."""
    print("In add process list view")
    # Display the list of all processes.
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    process_collection = db["sub_process"]
    process_list = list(process_collection.find())
    return render(request, "process/process_list.html", {"process_list": process_list})


@mongo_login_required
def add_process_sequence(request):
    """Add Process Sequence."""
    print("In add process sequence view")
    # Add or retrieve process sequence for a given sub-process.
    # Handles both GET (retrieve) and POST (add/update) requests.
    # Returns JSON response.
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["sub_process"]
    seq_collection = db["subprocess_sequence"]
    if request.method == "GET":
        process_name = request.GET.get("process_name")
        if not process_name:
            return JsonResponse(
                {"success": False, "error": "Missing process_name"}, status=400
            )
        existing_entry = collection.find_one(
            {"process_name": process_name}, {"_id": 0, "processseq": 1}
        )
        if existing_entry:

            return JsonResponse(
                {"success": True, "machines": existing_entry.get("processseq", [])}
            )
        return JsonResponse({"success": True, "machines": []})
    if request.method == "POST":

        @handle_json_exceptions
        def inner(request):
            """Inner."""
            raw_body = request.body.decode("utf-8")
            data = json.loads(raw_body)
            process_name = data.get("process_name")
            processseq_inner = data.get("processseq", [])
            if not process_name:
                return JsonResponse(
                    {"success": False, "error": "Missing process_name"}, status=400
                )

            if not processseq_inner:
                return JsonResponse(
                    {"success": False, "error": "No machines provided"}, status=400
                )
            existing_entry = seq_collection.find_one({"sub_process_name": process_name})

            if existing_entry:
                PMS_logs(
                    module="Final Assembly",
                    level="INFO",
                    message=f"Updated subprocess sequence for '{process_name}'",
                    request=request,
                    extra_data={
                        "process_name": process_name,
                        "step_count": len(processseq_inner),
                    },
                )

                seq_collection.update_one(
                    {"process_name": process_name},
                    {"$set": {"processseq": processseq_inner}},
                )
            else:
                PMS_logs(
                    module="Final Assembly",
                    level="INFO",
                    message=f"Created subprocess sequence for '{process_name}'",
                    request=request,
                    extra_data={
                        "process_name": process_name,
                        "step_count": len(processseq_inner),
                    },
                )

                seq_collection.insert_one(
                    {"process_name": process_name, "processseq": processseq_inner}
                )

            return JsonResponse(
                {
                    "success": True,
                    "message": "Planned Machines saved successfully",
                    "redirect_url": reverse("add_process"),
                }
            )

        return inner(request)
    return JsonResponse({"error": "Invalid request method"}, status=400)


@mongo_login_required
def view_process(request, project_id):
    """View Process."""
    print("In view process view")
    # View details of a specific sub-process and its sequence by project ID.
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    sub_process_collection = db["sub_process"]
    sub_process = sub_process_collection.find_one({"_id": ObjectId(project_id)})

    if not sub_process:
        return render(
            request,
            "Finalassembly/view_final_Ass_list.html",
            {"error": "Subprocess not found"},
        )

    sub_process_name = sub_process.get("sub_process_name")
    if not sub_process_name:
        return render(
            request,
            "Finalassembly/view_final_Ass_list.html",
            {"error": "Subprocess name not available"},
        )
    subprocess_sequence_collection = db["subprocess_sequence"]
    process = subprocess_sequence_collection.find_one(
        {"process_name": sub_process_name}
    )

    if not process:
        return render(
            request,
            "Finalassembly/view_final_Ass_list.html",
            {"error": "Process not found"},
        )
    return render(
        request, "Finalassembly/view_final_Ass_list.html", {"process": process}
    )


logger = logging.getLogger(__name__)


@mongo_login_required
def delete_process(request, project_id):
    """Delete Process."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        raise ValueError("Plant code is required")

    db = get_db_connection_machine(plant_code)
    collection = db["sub_process"]

    try:
        result = collection.delete_one({"_id": ObjectId(project_id)})

        if result.deleted_count == 0:
            PMS_logs(
                module="Final Assembly",
                level="WARNING",
                message=f"Delete process failed: not found {project_id}",
                request=request,
                extra_data={"project_id": project_id},
            )
            messages.error(request, "Process not found.")
        else:
            PMS_logs(
                module="Final Assembly",
                level="INFO",
                message=f"Sub-process deleted: {project_id}",
                request=request,
                extra_data={"project_id": project_id},
            )
            messages.success(request, "Process deleted successfully.")

        return redirect("add_process")

    except InvalidId:
        PMS_logs(
            module="Final Assembly",
            level="ERROR",
            message=f"Invalid process ID for delete: {project_id}",
            request=request,
            extra_data={"project_id": project_id},
        )
        return render(
            request, "process/error.html", {"error": "Invalid process ID provided."}
        )

    except pymongo.errors.PyMongoError as e:
        PMS_logs(
            module="Final Assembly",
            level="ERROR",
            message=f"Database error deleting process {project_id}: {e}",
            request=request,
            extra_data={"project_id": project_id},
        )
        return render(
            request,
            "process/error.html",
            {"error": "Database error occurred while deleting."},
        )


@mongo_login_required
def view_logs(request):
    """
    Renders the logs page with optional date filtering.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    logs_collection = db["traceability_log"]

    start_date = None
    end_date = None
    filter_query = {}

    if request.method == "POST":
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")

        if start_date and end_date:
            try:
                start_dt = datetime.strptime(start_date, "%Y-%m-%d")
                end_dt = datetime.strptime(end_date, "%Y-%m-%d")
                # Include whole day till 23:59:59
                end_dt = end_dt.replace(hour=23, minute=59, second=59)
                filter_query["timestamp"] = {"$gte": start_dt, "$lte": end_dt}
            except ValueError:
                # Invalid date format - ignore filter or handle error
                pass

    logs = list(logs_collection.find(filter_query).sort("timestamp", -1))

    return render(
        request,
        "logs/logs.html",
        {
            "logs": logs,
            "start_date": start_date,
            "end_date": end_date,
        },
    )
