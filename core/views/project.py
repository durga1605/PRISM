"""Module for project management views."""

import traceback

from django.shortcuts import render, redirect
from django.contrib import messages
from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required
from core.utils import log_event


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
    projects = project_collection.find()

    project_list = []
    for project in projects:
        project["id"] = str(project.pop("_id"))
        project_list.append(project)

    return render(request, "Project/projectlist.html", {"project_list": project_list})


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
    plants = list(plant_collection.find())
    if request.method == "POST":
        project_name = request.POST.get("project_name")
        sap_plant_code = request.POST.get("sap_plant_code")

        if project_name and sap_plant_code:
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
                    existing_project = project_collection.find_one(
                        {"project_name": project_name, "sap_plant_code": sap_plant_code}
                    )

                    if existing_project:
                        log_event(
                            request,
                            2,
                            f"Duplicate project: project_name={project_name}, sap_plant_code={sap_plant_code}",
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
                            }
                        )
                        log_event(
                            request,
                            1,
                            f"Project created successfully: project_name={project_name}, sap_plant_code={sap_plant_code}",
                        )
                        messages.success(request, "Project created successfully!")
                        return redirect("projectlist")
            except Exception:
                log_event(request, 3, traceback.format_exc())
                messages.error(
                    request,
                    "An error occurred while creating the project. Please try again.",
                )
        else:
            log_event(
                request, 2, "Invalid input: missing project_name or sap_plant_code."
            )
            messages.error(
                request, "Invalid input. Please provide all necessary details."
            )

    return render(request, "Project/project.html", {"plants": plants})
