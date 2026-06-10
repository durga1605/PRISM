"""
Views for handling packing operations in the Traceability application.

Provides endpoints for displaying packing page and adding packing details.
"""

import json
import traceback
from bson import ObjectId
from django.shortcuts import render
from django.http import JsonResponse
from django.urls import reverse
from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability
from .mainviews import mongo_login_required


@mongo_login_required
def packing(request):
    """
    Render the packing page with the list of available processes.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["PMS_project"]
    data = [
        {"$project": {"_id": 0, "process_id": {"$toString": "$_id"}, "project_name": 1}}
    ]
    process = list(collection.aggregate(data))
    return render(request, "packing/packing_inspection.html", {"process": process})


def add_packing(request):
    """
    Handle POST requests to add packing details for a process.
    Validates input and returns JSON response.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["packing"]
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            process_name = data.get("process_name")
            packings = data.get("packings")
            inspection_type = data.get("inspection_type")
            existing_process = collection.find_one({"process_name": process_name})
            if existing_process:
                log_traceability(
                    request,
                    0,
                    f"This '{process_name}' Already Exist",
                )
                return JsonResponse(
                    {
                        "status": "error",
                        "message": "Process Already Exist",
                    },
                    status=400,
                )

            if not process_name or not packings:
                return JsonResponse(
                    {
                        "status": "error",
                        "message": "Process name and packing data are required.",
                    },
                    status=400,
                )

            if not isinstance(packings, list) or any(
                "type" not in p or "count" not in p for p in packings
            ):
                return JsonResponse(
                    {
                        "status": "error",
                        "message": "Each packing item must contain type and count.",
                    },
                    status=400,
                )

            packing_details = []
            for p in packings:
                packing_details.append(
                    {
                        "type": p.get("type"),
                        "count": p.get("count"),
                        "ip_address": p.get("ip_address", ""),
                    }
                )

            collection.insert_one(
                {
                    "process_name": process_name,
                    "inspection_type": inspection_type,
                    "packing_details": packing_details,
                }
            )
            log_traceability(
                request,
                1,
                f"Success '{process_name}' Packing details saved successfully {packings}",
            )
            return JsonResponse(
                {
                    "status": "success",
                    "message": "Packing details saved successfully.",
                    "redirect_url": reverse("packing_list"),
                }
            )
        except Exception:
            log_traceability(
                request,
                2,
                traceback.format_exc(),
            )
            return JsonResponse(
                {"status": "error", "message": "Invalid JSON data."}, status=400
            )
    return JsonResponse(
        {"status": "error", "message": "Invalid request method."}, status=405
    )


@mongo_login_required
def packing_list(request):
    """Render the packing list page with all packing processes."""
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["packing"]

    # Fetch all documents and add 'id' (string version of ObjectId)
    raw_processes = list(collection.find())
    for p in raw_processes:
        p["id"] = str(p["_id"])  # required for reverse URL to work

    return render(request, "packing/packing_list.html", {"processes": raw_processes})


@mongo_login_required
def view_packing_process(request, project_id):
    """Render the view for a specific packing process by project ID."""
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["packing"]

    try:
        # Check ObjectId validity
        if not ObjectId.is_valid(project_id):
            raise ValueError("Invalid ObjectId format")

        object_id = ObjectId(project_id)

        process = collection.find_one({"_id": object_id})
    except Exception:
        log_traceability(
            request,
            2,
            traceback.format_exc(),
        )
        process = None

    return render(request, "packing/packing_view.html", {"process": process})
