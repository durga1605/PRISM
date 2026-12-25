"""Module for project management views."""

import traceback

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.customer_selection import (
    get_selected_customer_for_user,
    set_selected_customer_for_user,
)
from core.mongo_connection import get_db_connection_machine
from core.utils import log_event
from core.views.logs import PMS_logs
from core.views.mainviews import mongo_login_required


@mongo_login_required
def Project_list(request):
    """
    Renders a list of all projects.
    Fetches project data from the database and passes it to the template.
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
    selected_customer = get_selected_customer_for_user(request)

    query = {"cell_name": selected_customer} if selected_customer else {}
    projects = project_collection.find(query)

    project_list = []
    for project in projects:
        project["id"] = str(project.pop("_id"))
        project_list.append(project)

    return render(
        request,
        "Project/projectlist.html",
        {"project_list": project_list, "selected_customer_name": selected_customer},
    )


@mongo_login_required
def customer_select(request):
    """Select customer card (cell master) before opening project list."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    cell_collection = db["PMS_cellmaster"]
    customers = sorted(
        {
            (doc.get("cell_name") or "").strip()
            for doc in cell_collection.find({}, {"_id": 0, "cell_name": 1})
            if (doc.get("cell_name") or "").strip()
        }
    )

    return render(
        request,
        "Project/customer_select.html",
        {"customer_cards": customers},
    )


@mongo_login_required
def set_selected_customer(request):
    """Persist selected customer (cell name) in MongoDB."""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request method"}, status=405)

    customer_name = (request.POST.get("customer_name") or "").strip()
    if not customer_name:
        return JsonResponse({"error": "No customer selected"}, status=400)

    if not set_selected_customer_for_user(request, customer_name):
        return JsonResponse({"error": "Could not save selected customer"}, status=400)

    request.session.pop("selected_project", None)
    return JsonResponse({"success": True})


@mongo_login_required
def ProjectCreation(request):
    """
    Handles the creation of a new project.
    On GET: Renders the project creation form with available plants.
    On POST: Validates and inserts the project if it does not already exist.
    Shows success or error messages as appropriate.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    plant_collection = db["sapplant"]
    project_collection = db["PMS_project"]
    cell_collection = db["PMS_cellmaster"]
    plants = list(plant_collection.find())
    cells = list(cell_collection.find({}, {"_id": 0}).sort("cell_id", 1))

    if request.method == "POST":
        project_name = request.POST.get("project_name")
        sap_plant_code = request.POST.get("sap_plant_code")
        cell_id_raw = request.POST.get("cell_id")

        if project_name and sap_plant_code and cell_id_raw:
            try:
                plant = plant_collection.find_one(
                    {"sap_plant_code": int(sap_plant_code)}
                )

                if not plant:
                    log_event(
                        request, 2, f"Plant with code {sap_plant_code} does not exist."
                    )
                    messages.error(
                        request, "Plant does not exist. Please check the provided code."
                    )
                else:
                    try:
                        cell_id = int(cell_id_raw)
                    except (TypeError, ValueError):
                        cell_id = None

                    cell_doc = (
                        cell_collection.find_one({"cell_id": cell_id}, {"_id": 0})
                        if cell_id is not None
                        else None
                    )
                    if not cell_doc:
                        PMS_logs(
                            module="Project",
                            level="WARNING",
                            message="Project creation failed: selected cell does not exist",
                            request=request,
                            extra_data={
                                "project_name": project_name,
                                "sap_plant_code": sap_plant_code,
                                "cell_id": cell_id_raw,
                            },
                        )
                        messages.error(
                            request,
                            "Selected cell does not exist. Refresh the page or pick another cell.",
                        )
                        return render(
                            request,
                            "Project/project.html",
                            {"plants": plants, "cells": cells},
                        )

                    existing_project = project_collection.find_one(
                        {"project_name": project_name, "sap_plant_code": sap_plant_code}
                    )

                    if existing_project:
                        PMS_logs(
                            module="Project",
                            level="WARNING",
                            message=f"Duplicate project: {project_name} / {sap_plant_code}",
                            request=request,
                            extra_data={
                                "project_name": project_name,
                                "sap_plant_code": sap_plant_code,
                            },
                        )
                        log_event(
                            request,
                            2,
                            (
                                f"Duplicate project: project_name={project_name}, "
                                f"sap_plant_code={sap_plant_code}"
                            ),
                        )
                        messages.error(
                            request,
                            "Project with this name already exists for the selected plant.",
                        )
                    else:
                        project_collection.insert_one(
                            {
                                "project_name": project_name,
                                "sap_plant_code": sap_plant_code,
                                "cell_id": cell_doc["cell_id"],
                                "cell_name": cell_doc["cell_name"],
                            }
                        )
                        PMS_logs(
                            module="Project",
                            level="INFO",
                            message=f"Project created: {project_name}",
                            request=request,
                            extra_data={
                                "project_name": project_name,
                                "sap_plant_code": sap_plant_code,
                                "cell_id": cell_doc["cell_id"],
                                "cell_name": cell_doc["cell_name"],
                            },
                        )
                        log_event(
                            request,
                            1,
                            f"Project created: project_name={project_name}, "
                            f"sap_plant_code={sap_plant_code}, cell_id={cell_doc['cell_id']}",
                        )
                        messages.success(
                            request,
                            f'Project "{project_name}" saved successfully '
                            f'(cell: {cell_doc["cell_name"]}).',
                        )
                        return redirect("projectlist")
            except Exception:
                PMS_logs(
                    module="Project",
                    level="ERROR",
                    message=f"Error creating project: {traceback.format_exc()}",
                    request=request,
                    extra_data={
                        "project_name": project_name,
                        "sap_plant_code": sap_plant_code,
                    },
                )
                log_event(request, 3, traceback.format_exc())
                messages.error(
                    request,
                    "An error occurred while creating the project. Please try again.",
                )
        else:
            PMS_logs(
                module="Project",
                level="WARNING",
                message="Project creation failed: missing required fields",
                request=request,
                extra_data={
                    "project_name": project_name,
                    "sap_plant_code": sap_plant_code,
                    "cell_id": cell_id_raw,
                },
            )
            log_event(
                request,
                2,
                "Invalid input: missing project_name, sap_plant_code, or cell.",
            )
            messages.error(
                request,
                "Invalid input. Please select plant, project name, and cell.",
            )

    return render(request, "Project/project.html", {"plants": plants, "cells": cells})
