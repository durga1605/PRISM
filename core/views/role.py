"""Views for role creation, retrieval, and assignment."""

import traceback  # standard library import

from django.contrib import messages
from django.contrib.auth import logout
from django.http import JsonResponse  # third-party imports
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine  # local application imports
from core.utility.log import log_traceability
from core.utils import log_event
from core.views.mainviews import mongo_login_required


@mongo_login_required
def createrole(request):
    """
    Handles creation and editing of roles.
    On GET: Renders the role creation page.
    On POST: Creates or updates a role based on the form data.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    role_collection = db["PMS_role"]

    if request.session.get("role_id") != "2":
        logout(request)
        return redirect("logout")

    edit_role = None

    if request.method == "POST":
        try:
            role_name = request.POST.get("role_name")

            if "edit_mode" in request.POST:
                role_id = int(request.POST.get("role_id"))
                if role_name:
                    role_collection.update_one(
                        {"role_id": role_id}, {"$set": {"role_name": role_name}}
                    )
                    messages.success(request, "Role updated successfully.")
                    log_event(
                        request, 1, f"Role with ID {role_id} updated to '{role_name}'"
                    )
                    return redirect("createrole")

            role_id = request.POST.get("role_id")
            if role_id and role_name:
                try:
                    role_id = int(role_id)
                    if role_collection.find_one({"role_id": role_id}):
                        messages.error(request, "Role ID already exists.")
                        log_event(
                            request,
                            2,
                            f"Role creation failed: Duplicate role ID {role_id}",
                        )
                    else:
                        role_collection.insert_one(
                            {"role_id": role_id, "role_name": role_name}
                        )
                        log_event(
                            request,
                            1,
                            f"New role created: ID {role_id}, Name '{role_name}'",
                        )
                        messages.success(request, "Role created successfully.")
                        return redirect("createrole")
                except ValueError:
                    messages.error(request, "Invalid Role ID.")
                    log_event(request, 2, "Role creation failed: non-integer Role ID")
        except Exception:  # noqa: W0718
            log_event(request, 3, traceback.format_exc())
            messages.error(request, "Something went wrong.")

    if "edit" in request.GET:
        try:
            edit_role = role_collection.find_one(
                {"role_id": int(request.GET.get("edit"))}, {"_id": 0}
            )
        except Exception:  # noqa: W0718
            log_event(request, 2, "Error while fetching role for edit")

    roles = list(role_collection.find({}, {"_id": 0}))
    return render(
        request, "Role/createrole.html", {"roles": roles, "edit_role": edit_role}
    )


def get_role_name(request):
    """
    Returns the role name for a given role_id as JSON.
    """
    role_id = request.GET.get("role_id")
    if role_id:
        try:
            plant_code = ""
            if not plant_code:
                plant_code = request.session.get("plant_code")

            if not plant_code:
                # Cannot log without knowing which DB to use
                messages.error(
                    request, "Your session has expired. Please log in again."
                )
                return redirect("signin")
            db = get_db_connection_machine(plant_code)
            role_collection = db["PMS_role"]
            role = role_collection.find_one({"role_id": int(role_id)}, {"_id": 0})
            if role:
                return JsonResponse({"role_name": role["role_name"]})
        except Exception:  # noqa: W0718
            log_traceability(
                request,
                2,
                f"Error fetching role name for role_id {role_id}: {traceback.format_exc()}",
            )
    return JsonResponse({"role_name": ""})


@mongo_login_required
def assignrole(request):
    """
    Handles assignment of roles to employees.
    On GET: Renders the role assignment page.
    On POST: Assigns a role to an employee.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    users_collection = db["users.employees"]
    role_collection = db["PMS_role"]
    assignrole_collection = db["PMS_assignrole"]

    if request.session.get("role_id") not in ["2", "4"]:
        logout(request)
        return redirect("logout")
    if request.method == "POST":
        employee_code = request.POST.get("employee_code")
        role_name = request.POST.get("role_name")

        if employee_code and role_name:
            role_doc = role_collection.find_one(
                {"role_name": role_name}, {"_id": 0, "role_id": 1}
            )
            print(role_doc)

            if role_doc:
                role_id = role_doc["role_id"]

                assignrole_collection.update_one(
                    {"employee_code": employee_code},
                    {"$set": {"role_name": role_name}},
                    upsert=True,
                )

                users_collection.update_one(
                    {"employee_code": employee_code},
                    {"$set": {"role_id": str(role_id)}},
                )

                log_event(
                    request,
                    1,
                    f"Assigned role '{role_name}' (ID: {role_id}) to employee {employee_code}",
                )
                messages.success(
                    request, "Role assigned and user updated successfully!"
                )
                return redirect("assignrole")

            log_event(request, 2, f"Role not found for role name: {role_name}")
            messages.error(request, "Role not found.")

    employee_list = list(
        users_collection.find({}, {"_id": 0, "employee_name": 1, "employee_code": 1})
    )
    current_role = request.session.get("role_id")

    # If role 4 user logged in → hide admin role (2)
    if current_role == "4":
        role_filter = {"role_id": {"$ne": 2}}

    else:
        role_filter = {}

    role_list = list(
        role_collection.find(role_filter, {"_id": 0, "role_name": 1, "role_id": 1})
    )
    print(role_list)
    assign_roles = list(assignrole_collection.find({}, {"_id": 0}))

    return render(
        request,
        "Role/assignrole.html",
        {
            "employee": employee_list,
            "role": role_list,
            "assignerole": assign_roles,
        },
    )
