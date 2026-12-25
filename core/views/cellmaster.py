"""Views for cell creation, retrieval, and assignment."""

import traceback  # standard library import

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.utils import log_event
from core.views.logs import PMS_logs


def cellmaster(request):
    """Cellmaster."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    cell_collection = db["PMS_cellmaster"]

    edit_cell = None

    if request.method == "POST":
        try:
            cell_name = request.POST.get("cell_name")

            # UPDATE MODE
            if "edit_mode" in request.POST:
                cell_id = int(request.POST.get("cell_id"))
                cell_collection.update_one(
                    {"cell_id": cell_id}, {"$set": {"cell_name": cell_name}}
                )
                PMS_logs(
                    module="Master - Cell",
                    level="INFO",
                    message=f"Cell updated: ID {cell_id}",
                    request=request,
                    extra_data={"cell_id": cell_id, "cell_name": cell_name},
                )
                messages.success(request, "Cell updated successfully.")
                log_event(request, 1, f"Cell updated: ID {cell_id}")
                return redirect("cellmaster")

            # CREATE MODE
            cell_id = request.POST.get("cell_id")
            if cell_id and cell_name:
                cell_id = int(cell_id)

                if cell_collection.find_one({"cell_id": cell_id}):
                    PMS_logs(
                        module="Master - Cell",
                        level="WARNING",
                        message=f"Duplicate cell ID attempted: {cell_id}",
                        request=request,
                        extra_data={"cell_id": cell_id, "cell_name": cell_name},
                    )
                    messages.error(request, "Cell ID already exists.")
                    log_event(request, 2, f"Duplicate cell ID {cell_id}")
                else:
                    cell_collection.insert_one(
                        {"cell_id": cell_id, "cell_name": cell_name}
                    )
                    PMS_logs(
                        module="Master - Cell",
                        level="INFO",
                        message=f"Cell created: ID {cell_id}",
                        request=request,
                        extra_data={"cell_id": cell_id, "cell_name": cell_name},
                    )
                    messages.success(request, "Cell created successfully.")
                    log_event(request, 1, f"Created cell ID {cell_id}")
                    return redirect("cellmaster")

        except Exception:
            PMS_logs(
                module="Master - Cell",
                level="ERROR",
                message=f"Error in cell operation: {traceback.format_exc()}",
                request=request,
            )
            messages.error(request, "Something went wrong.")

    # EDIT MODE FETCH
    if "edit" in request.GET:
        try:
            edit_id = int(request.GET.get("edit"))
            edit_cell = cell_collection.find_one({"cell_id": edit_id}, {"_id": 0})
        except Exception:
            PMS_logs(
                module="Master - Cell",
                level="ERROR",
                message="Error fetching cell for edit",
                request=request,
            )

    cells = list(cell_collection.find({}, {"_id": 0}).sort("cell_id", -1))

    return render(
        request, "Cellmaster/cellmaster.html", {"cells": cells, "edit_cell": edit_cell}
    )


def get_cell_name(request):
    """Get Cell Name."""
    cell_id = request.GET.get("cell_id")

    if not cell_id:
        return JsonResponse({"cell_name": ""})

    try:
        plant_code = request.session.get("plant_code")
        if not plant_code:
            return JsonResponse({"cell_name": ""})

        db = get_db_connection_machine(plant_code)
        cell_collection = db["PMS_cellmaster"]

        cell = cell_collection.find_one({"cell_id": int(cell_id)}, {"_id": 0})

        return JsonResponse({"cell_name": cell["cell_name"] if cell else ""})

    except Exception:
        PMS_logs(
            module="Master - Cell",
            level="ERROR",
            message=f"Error fetching cell name for ID {cell_id}",
            request=request,
            extra_data={"cell_id": cell_id},
        )
        return JsonResponse({"cell_name": ""})
