"""Views for cell creation, retrieval, and assignment."""

import traceback  # standard library import

from django.http import JsonResponse
from django.shortcuts import render, redirect
from django.contrib import messages


from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required
from core.utils import log_event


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
                messages.success(request, "Cell updated successfully.")
                log_event(request, 1, f"Cell updated: ID {cell_id}")
                return redirect("createcell")

            # CREATE MODE
            cell_id = request.POST.get("cell_id")
            if cell_id and cell_name:
                cell_id = int(cell_id)

                if cell_collection.find_one({"cell_id": cell_id}):
                    messages.error(request, "Cell ID already exists.")
                    log_event(request, 2, f"Duplicate cell ID {cell_id}")
                else:
                    cell_collection.insert_one(
                        {"cell_id": cell_id, "cell_name": cell_name}
                    )
                    messages.success(request, "Cell created successfully.")
                    log_event(request, 1, f"Created cell ID {cell_id}")
                    return redirect("createcell")

        except Exception:
            log_event(request, 3, traceback.format_exc())
            messages.error(request, "Something went wrong.")

    # EDIT MODE FETCH
    if "edit" in request.GET:
        try:
            edit_id = int(request.GET.get("edit"))
            edit_cell = cell_collection.find_one({"cell_id": edit_id}, {"_id": 0})
        except Exception:
            log_event(request, 2, "Error fetching cell for edit")

    cells = list(cell_collection.find({}, {"_id": 0}))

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
        return JsonResponse({"cell_name": ""})
