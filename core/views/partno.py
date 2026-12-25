# pylint: disable=R0801
"""Module for part number management and related views."""

import traceback

from bson import ObjectId
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.utils import log_event
from core.views.logs import PMS_logs
from core.views.mainviews import mongo_login_required


@mongo_login_required
def partno_list(request, project_id):
    """
    Renders a list of part numbers for a given project.
    Checks if cell data exists for each part number and adds a flag accordingly.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    project_collection = db["PMS_project"]
    partnos_collection = db["PMS_partno"]
    sapplant_collection = db["sapplant"]
    cells_collection = db["PMS_oee_cell"]  # <-- Add this

    try:
        project = project_collection.find_one({"_id": ObjectId(project_id)})
        if not project:
            return JsonResponse({"error": "Project not found"}, status=404)

        project["id"] = str(project.pop("_id"))
        plant_name = ""
        if "sap_plant_code" in project:
            plant = sapplant_collection.find_one(
                {"sap_plant_code": int(project["sap_plant_code"])}
            )
            if plant and "plant_name" in plant:
                plant_name = plant["plant_name"]

        project_cell_name = project.get("cell_name")
        partnos = list(partnos_collection.find({"project_id": ObjectId(project_id)}))
        for part in partnos:
            part_id = str(part["_id"])
            part["id"] = part_id
            part["customer_name"] = part.get("cell_name") or project_cell_name
            # Check if any cells exist for this part number
            has_cells = cells_collection.find_one({"partno_id": part_id}) is not None
            part["has_cells"] = has_cells  # Add the flag

        return render(
            request,
            "Partno/partlist.html",
            {"project": project, "partnos": partnos, "plant_name": plant_name},
        )
    except Exception:
        PMS_logs(
            module="Part Number",
            level="ERROR",
            message=f"Failed to load part number list for project {project_id}: {traceback.format_exc()}",
            request=request,
            extra_data={"project_id": project_id},
        )
        log_event(request, 3, traceback.format_exc())
        return JsonResponse({"error": "Internal server error"}, status=500)


@mongo_login_required
def add_partno(request, project_id):
    """
    Handles the addition of a new part number to a project.
    On POST: Validates and inserts the part number if it does not already exist.
    Returns a JSON response indicating success or failure.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    project_collection = db["PMS_project"]
    partnos_collection = db["PMS_partno"]

    try:
        project = project_collection.find_one({"_id": ObjectId(project_id)})
        if not project:
            return JsonResponse(
                {"success": False, "message": "Project not found"}, status=404
            )

        if request.method == "POST":
            part_number = request.POST.get("part_number")
            part_name = request.POST.get("part_name")
            project_name = project.get("project_name")

            existing_part = partnos_collection.find_one(
                {
                    "part_number": part_number,
                    "part_name": part_name,
                    "project_id": ObjectId(project_id),
                }
            )
            plant_code = project_collection.find_one({"project_name": project_name})
            if plant_code and "sap_plant_code" in plant_code:
                sap_plant_code = plant_code["sap_plant_code"]
            else:
                sap_plant_code = None

            cell_id = project.get("cell_id")
            cell_name = project.get("cell_name")

            if existing_part:
                PMS_logs(
                    module="Part Number",
                    level="WARNING",
                    message=f"Duplicate part '{part_number} - {part_name}' in project '{project_name}'",
                    request=request,
                    extra_data={
                        "project_id": project_id,
                        "part_number": part_number,
                        "part_name": part_name,
                        "project_name": project_name,
                    },
                )
                log_event(
                    request,
                    2,
                    f"Duplicate part '{part_number} - {part_name}' in project '{project_name}'.",
                )
                return JsonResponse(
                    {"success": False, "message": "Part number already exist"}
                )

            partnos_collection.insert_one(
                {
                    "part_number": part_number,
                    "part_name": part_name,
                    "sap_plant_code": sap_plant_code,
                    "project_name": project_name,
                    "project_id": ObjectId(project_id),
                    "cell_id": cell_id,
                    "cell_name": cell_name,
                }
            )
            PMS_logs(
                module="Part Number",
                level="INFO",
                message=f"Added part '{part_number} - {part_name}' to project '{project_name}'",
                request=request,
                extra_data={
                    "project_id": project_id,
                    "part_number": part_number,
                    "part_name": part_name,
                    "project_name": project_name,
                    "cell_name": cell_name,
                },
            )
            log_event(
                request,
                1,
                f"Added part '{part_number} - {part_name}' to project '{project_name}' "
                f"(cell: {cell_name or 'n/a'}).",
            )
            return JsonResponse(
                {"success": True, "message": "Part number added successfully!"}
            )

        return JsonResponse({"success": False, "message": "Invalid request method."})

    except Exception as e:
        PMS_logs(
            module="Part Number",
            level="ERROR",
            message=f"Failed to add part number for project {project_id}: {e}",
            request=request,
            extra_data={"project_id": project_id},
        )
        log_event(request, 3, traceback.format_exc())
        return JsonResponse({"success": False, "message": str(e)}, status=500)
