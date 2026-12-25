"""
Views for handling pre-packing operations in the Traceability application.

Provides endpoints for displaying pre-packing page, retrieving subprocesses,
and saving pre-packing sequences, including BAPI integration and logging.
"""

import json
import logging
import traceback

from bson import ObjectId
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse

from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability
from core.views.logs import PMS_logs

from ..Callbapi import call_bapi
from .mainviews import mongo_login_required


@mongo_login_required
def prepacking_list(request):
    """Render the prepacking sequence list page."""
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging PRISM")
    db = get_db_connection_machine(plant_code)
    collection = db["prepacking_sequence"]

    # Fetch all documents and add 'id' (string version of ObjectId)
    try:
        raw_processes = list(collection.find())
        for p in raw_processes:
            p["id"] = str(p["_id"])  # required for reverse URL to work

    except Exception as e:
        PMS_logs(
            module="Prepacking",
            level="ERROR",
            message=f"Failed to load prepacking sequence list: {e}",
            request=request,
        )
        raw_processes = []

    return render(
        request, "Prepacking/pre_packing_list.html", {"processes": raw_processes}
    )


@mongo_login_required
def view_prepacking_process(request, project_id):
    """View Prepacking Process."""
    print("view_prepacking_process called with project_id:", project_id)
    # Render the view for a specific prepacking process by project ID.
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["prepacking_sequence"]

    try:
        process = collection.find_one({"_id": ObjectId(project_id)})

    except Exception as e:
        PMS_logs(
            module="Prepacking",
            level="ERROR",
            message=f"Error viewing prepacking process {project_id}: {e}",
            request=request,
            extra_data={"project_id": project_id},
        )
        log_traceability(
            request,
            2,
            traceback.format_exc(),
        )
        process = None

    return render(request, "Prepacking/pre_packing_view.html", {"process": process})


logger = logging.getLogger(__name__)


@mongo_login_required
def pre_packing(request):
    """
    Render the pre-packing page with:
    - All processes table
    - Process dropdown
    - Existing pre-packing sequences for the selected process
    """
    try:
        plant_code = request.session.get("plant_code")
        if not plant_code:
            raise ValueError("Plant code is required")

        db = get_db_connection_machine(plant_code)

        # All processes for table and dropdown
        project_collection = db["PMS_project"]
        processes = list(
            project_collection.find(
                {}, {"_id": 1, "project_name": 1, "sap_plant_code": 1}
            )
        )

        # All existing prepacking sequences
        prepacking_col = db["prepacking_sequence"]
        all_sequences = list(
            prepacking_col.find({}, {"_id": 0, "process_name": 1, "processseq": 1})
        )

        return render(
            request,
            "Prepacking/prepacking_master.html",
            {"processes": processes, "all_sequences": all_sequences},
        )

    except Exception as e:
        PMS_logs(
            module="Prepacking",
            level="ERROR",
            message=f"Failed to load pre-packing page: {e}",
            request=request,
        )
        return render(
            request,
            "Prepacking/prepacking_master.html",
            {
                "processes": [],
                "all_sequences": [],
                "error": "Unexpected error occurred",
            },
        )


@mongo_login_required
def pre_packing_list(request):
    """
    Render the pre-packing sequence list page with all prepacking sequences.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["prepacking_sequence"]
    try:
        all_process = list(collection.find({}))

    except Exception as e:
        PMS_logs(
            module="Prepacking",
            level="ERROR",
            message=f"Failed to load pre-packing sequence list: {e}",
            request=request,
        )
        all_process = []
    return render(
        request, "Prepacking/pre_packing_view.html", {"processes": all_process}
    )


def fetch_bapi_workcenter_details(material_code, sap_plant_code):
    """
    Helper to call BAPI and return process_result list and status.
    """
    bapi_params = {
        "NEW_MATERIAL": material_code,
        "PLANT": str(sap_plant_code),
        "LV_FLAG": "B",
    }
    bapi_response = call_bapi("ZPP_FM_MATWORKCENTER_DET", bapi_params)
    if not isinstance(bapi_response, dict):
        return None, None, "Invalid response from BAPI"

    process_data = bapi_response.get("data", {}).get("IT_BOM_OUT_FINAL", [])
    process_result = [
        {
            "MATERIAL": item.get("MATNR"),
            "WORK_CENTER": item.get("IDNRK"),
            "DESCRIPTION": item.get("IP_MAKTX", ""),
        }
        for item in process_data
    ]
    return process_result, bapi_response.get("status", "unknown"), None


def get_prepacking_processes(request):
    """Fetch prepacking sequence for a selected process (DB first, else SAP)"""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Plant code missing"}, status=400)

    db = get_db_connection_machine(plant_code)
    try:
        data = json.loads(request.body)
        material_code = data.get("material_code")
        project_name = data.get("process_name")

        if not project_name:
            return JsonResponse({"error": "Missing process name"}, status=400)

        # 1️⃣ Check existing sequence in DB
        prepacking_col = db["prepacking_sequence"]
        existing = prepacking_col.find_one(
            {"process_name": project_name}, {"_id": 0, "processseq": 1}
        )
        if existing:
            return JsonResponse(
                {"source": "DB", "bapi_result": existing.get("processseq", [])}
            )

        # 2️⃣ If not exists → fetch from SAP
        project_col = db["PMS_project"]
        project_doc = project_col.find_one({"project_name": project_name})
        if not project_doc:
            return JsonResponse({"error": "Project not found"}, status=404)

        sap_plant_code = project_doc.get("sap_plant_code")
        process_result, _, error = fetch_bapi_workcenter_details(
            material_code, sap_plant_code
        )
        if error:
            PMS_logs(
                module="Prepacking",
                level="ERROR",
                message=f"Error fetching prepacking processes from SAP: {error}",
                request=request,
                extra_data={
                    "material_code": material_code,
                    "process_name": project_name,
                },
            )
            return JsonResponse({"error": error}, status=500)

        return JsonResponse({"source": "SAP", "bapi_result": process_result})

    except Exception as e:
        PMS_logs(
            module="Prepacking",
            level="ERROR",
            message=f"Error fetching prepacking processes: {e}",
            request=request,
            extra_data={"material_code": material_code, "process_name": project_name},
        )
        return JsonResponse({"error": "Server error"}, status=500)


def handle_json_exceptions(func):
    """
    Decorator to handle JSONDecodeError and generic Exception for JSON-based views.
    Returns a standardized JSON error response.
    """

    def wrapper(*args, **kwargs):
        """Wrapper."""
        try:
            return func(*args, **kwargs)
        except json.JSONDecodeError:
            return JsonResponse(
                {"success": False, "error": "Invalid JSON format"}, status=400
            )
        except Exception as e:  # pylint: disable=broad-exception-caught
            logging.critical("Unexpected error: %s\n%s", str(e), traceback.format_exc())
            return JsonResponse(
                {"error": "An unexpected server error occurred."}, status=500
            )

    return wrapper


@mongo_login_required
def add_prepacking_sequence(request):
    """Save or update prepacking sequence"""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Plant code missing"}, status=400)
    db = get_db_connection_machine(plant_code)
    prepacking_col = db["prepacking_sequence"]

    if request.method == "POST":
        try:
            data = json.loads(request.body)
            process_name = data.get("process_name")
            processseq = data.get("processseq", [])

            if not process_name or not processseq:
                PMS_logs(
                    module="Prepacking",
                    level="WARNING",
                    message="Add prepacking sequence failed: missing data",
                    request=request,
                    extra_data={
                        "process_name": process_name,
                        "processseq_count": len(processseq) if processseq else 0,
                    },
                )
                return JsonResponse(
                    {"success": False, "error": "Missing data"}, status=400
                )

            existing = prepacking_col.find_one({"process_name": process_name})
            if existing:
                prepacking_col.update_one(
                    {"process_name": process_name}, {"$set": {"processseq": processseq}}
                )
                PMS_logs(
                    module="Prepacking",
                    level="INFO",
                    message=f"Updated prepacking sequence for {process_name}",
                    request=request,
                    extra_data={
                        "process_name": process_name,
                        "processseq_count": len(processseq),
                    },
                )
            else:
                prepacking_col.insert_one(
                    {"process_name": process_name, "processseq": processseq}
                )
                PMS_logs(
                    module="Prepacking",
                    level="INFO",
                    message=f"Created prepacking sequence for {process_name}",
                    request=request,
                    extra_data={
                        "process_name": process_name,
                        "processseq_count": len(processseq),
                    },
                )

            redirect_url = reverse("pre_packing")
            return JsonResponse({"success": True, "redirect_url": redirect_url})

        except Exception as e:
            PMS_logs(
                module="Prepacking",
                level="ERROR",
                message=f"Error saving prepacking sequence: {e}",
                request=request,
                extra_data={
                    "process_name": (
                        data.get("process_name") if "data" in locals() else "unknown"
                    )
                },
            )
            return JsonResponse({"success": False, "error": "Server error"}, status=500)

    return JsonResponse({"error": "Invalid method"}, status=405)
