"""Views and utility functions for the Django application."""

import logging
import traceback
from datetime import datetime
from functools import wraps

import requests
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from pymongo import errors as pymongo_errors

from core.mongo_connection import get_db_connection_machine
from core.plant_access import set_login_plants
from core.utility.log import log_traceability
from core.utils import log_event, normalize_role_id, resolve_login_role_id

PLANT_CODE_ALIASES = {
    "002": "002",
    "045": "002",
    "001": "002",
}
COE_ROLE_ID = "11"


def resolve_plant_code(plant_code):
    """Map AMS location codes to the plant code used for DB access."""
    code = str(plant_code or "").strip()
    if not code:
        return code
    normalized = code.zfill(3) if code.isdigit() else code
    return PLANT_CODE_ALIASES.get(normalized, code)


def is_coe_plant(plant_code):
    """True for AMS location codes that map to COE (002 / 045)."""
    code = str(plant_code or "").strip()
    if not code:
        return False
    normalized = code.zfill(3) if code.isdigit() else code
    return normalized in PLANT_CODE_ALIASES


def default_role_for_new_user(ams_plant_code):
    """Default role for first-time login (no employee record yet). COE → 11."""
    return COE_ROLE_ID if is_coe_plant(ams_plant_code) else "1"


def SignOut(request):
    """Logs out the user and redirects to login."""
    logout(request)
    return redirect("signin")


def Authpage(request):
    """Authpage."""
    return render(request, "Authpage/authenticationpage.html")


def Dbnotconned(request):
    """Dbnotconned."""
    return render(request, "Authpage/dbnotconnected.html")


def _expects_json_response(request):
    """True when the client is calling an API/AJAX endpoint."""
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    accept = (request.headers.get("Accept") or "").lower()
    if "application/json" in accept:
        return True
    path = request.path or ""
    return "/ajax/" in path or "/api/" in path or path.rstrip("/").endswith("/data")


def mongo_login_required(view_func):
    """Decorator to require login for MongoDB-based views."""

    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        """Wrapped View."""
        if "user_id" not in request.session:
            if _expects_json_response(request):
                return JsonResponse(
                    {"error": "Session expired. Please sign in again."},
                    status=401,
                )
            next_path = request.path
            if not url_has_allowed_host_and_scheme(
                next_path,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                next_path = "/"
            return redirect("/?next=" + next_path)
        return view_func(request, *args, **kwargs)

    return _wrapped_view


def SignIn(request):
    """Renders the sign-in authentication page and handles login logic."""

    if request.session.get("user_id"):
        next_url = request.GET.get("next") or "/project_select/"
        if not url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            next_url = "/project_select/"
        return redirect(next_url)

    employee_code = False
    if request.method == "POST":
        try:
            employee_code = request.POST.get("username")
            password = request.POST.get("password")

            # API call for token
            login_api = settings.APILOGIN
            response = requests.post(
                login_api, json={"apitype": "accesstoken"}, timeout=10
            )

            if response.status_code != 200:
                messages.error(request, "AMS Api Failed")
                return render(request, "login/signin.html")

            token = response.json().get("token")
            if not token:
                messages.error(request, "Failed to retrieve authentication token")
                return render(request, "login/signin.html")

            # Authentication API call
            auth_response = requests.post(
                login_api,
                json={
                    "apitype": "login",
                    "username": employee_code,
                    "password": password,
                    "token": token,
                },
                timeout=10,
            )

            auth_status = auth_response.json()
            if auth_status.get("result"):
                user_data = {
                    "employee_name": auth_status.get("employeename"),
                    "gender": auth_status.get("gender"),
                    "doj": auth_status.get("employee_doj"),
                    "dob": auth_status.get("employee_dob"),
                    "approver_id": auth_status.get("approver_id"),
                    "department": {
                        "code": auth_status.get("departmentcode"),
                        "name": auth_status.get("departmentname"),
                    },
                    "designation": {
                        "code": auth_status.get("designationcode"),
                        "name": auth_status.get("designationname"),
                    },
                    "plant": {
                        "code": auth_status.get("locationcode"),
                        "name": auth_status.get("locationname"),
                    },
                    "division": {
                        "code": auth_status.get("division_code"),
                        "name": auth_status.get("division_name"),
                    },
                    "grade": {
                        "code": auth_status.get("grade_code"),
                        "name": auth_status.get("grade_name"),
                    },
                    "section": {
                        "code": auth_status.get("section_code"),
                        "name": auth_status.get("section_name"),
                    },
                    "mobile": auth_status.get("mobile"),
                    "email": auth_status.get("email_id"),
                }

                # Save plant_code in session (045 and 002 both use COE / 002 DB)
                ams_plant_code = user_data["plant"]["code"]
                plant_code = resolve_plant_code(ams_plant_code)
                set_login_plants(
                    request,
                    plant_code,
                    user_data["plant"].get("name") or "",
                )

                if not plant_code:
                    messages.error(
                        request, "Your session has expired. Please log in again."
                    )
                    return redirect("signin")
                try:
                    db = get_db_connection_machine(plant_code)
                    if db is None:
                        return render(
                            request,
                            "Authpage/dbnotconnected.html",
                            {
                                "error_message": (
                                    "Database not connected. "
                                    "Please contact your administrator."
                                )
                            },
                        )
                except ValueError:
                    return render(
                        request,
                        "Authpage/authenticationpage.html",
                        {
                            "error_message": (
                                f"Your plant code ({plant_code}) is not supported "
                                "in the system. Please contact administrator."
                            )
                        },
                    )

                try:
                    db = get_db_connection_machine(plant_code)

                    collection = db["users"]
                    employee_collection = db["users.employees"]

                    # Check existing user
                    existing_user = collection.find_one({"username": employee_code})
                    if existing_user:
                        request.session["user_id"] = str(existing_user["_id"])
                        # Always AMS login username (same as form username)
                        request.session["employee_code"] = str(employee_code).strip()
                        request.session["employee_name"] = user_data["employee_name"]

                        resolved_role = resolve_login_role_id(db, employee_code)
                        if resolved_role:
                            request.session["role_id"] = resolved_role
                            log_event(
                                request,
                                0,
                                f"Retrieved role_id {resolved_role} for {employee_code}",
                                username=employee_code,
                                name=auth_status.get("employeename", "---"),
                            )
                        else:
                            request.session.pop("role_id", None)

                        # Update profile fields only — never change role_id for existing users.
                        update_data = {
                            "plant": user_data["plant"],
                            "department": user_data["department"],
                            "division": user_data["division"],
                            "designation": user_data["designation"],
                            "grade": user_data["grade"],
                            "section": user_data["section"],
                            "employee_name": user_data["employee_name"],
                            "gender": user_data["gender"],
                            "doj": user_data["doj"],
                            "dob": user_data["dob"],
                        }
                        employee_collection.update_one(
                            {"employee_code": employee_code},
                            {"$set": update_data},
                            upsert=True,
                        )

                    else:
                        # First login — no users record yet; assign default role (11 for 045/002).
                        new_role_id = default_role_for_new_user(ams_plant_code)
                        user_id = collection.insert_one(
                            {
                                "username": employee_code,
                                "first_name": user_data["employee_name"],
                            }
                        ).inserted_id

                        employee_collection.insert_one(
                            {
                                "employee_code": employee_code,
                                "employee_name": user_data["employee_name"],
                                "role_id": new_role_id,
                                "plant": user_data["plant"],
                                "department": user_data["department"],
                                "division": user_data["division"],
                                "designation": user_data["designation"],
                                "grade": user_data["grade"],
                                "section": user_data["section"],
                                "gender": user_data["gender"],
                                "mobile": user_data["mobile"],
                                "email": (
                                    str(user_data["email"]).lower()
                                    if user_data["email"]
                                    else None
                                ),
                                "dob": user_data["dob"],
                                "doj": user_data["doj"],
                            }
                        )

                        request.session["user_id"] = str(user_id)
                        request.session["employee_code"] = str(employee_code).strip()
                        request.session["employee_name"] = user_data["employee_name"]
                        request.session["role_id"] = normalize_role_id(new_role_id)
                        log_event(
                            request,
                            1,
                            f"New user {employee_code} created and logged in",
                            username=employee_code,
                            name=auth_status.get("employeename", "---"),
                        )

                except (
                    pymongo_errors.ServerSelectionTimeoutError,
                    pymongo_errors.ConnectionFailure,
                    pymongo_errors.ConfigurationError,
                ):
                    messages.error(
                        request, f"MongoDB Connection Failed in plant - {plant_code}"
                    )
                    log_event(
                        request,
                        3,
                        f"MongoDB Connection Error for plant {plant_code}",
                    )
                    return render(request, "Authpage/dbnotconnected.html")

                except Exception:
                    return render(request, "Authpage/authenticationpage.html")

                # Role-based redirection
                role_id = str(normalize_role_id(request.session.get("role_id")) or "1")

                if role_id in {"2", "11"}:
                    return redirect("plant_data_screen")
                if role_id == "1":  # Regular user
                    response = redirect("auth")
                else:  # Any other role
                    response = redirect("machine_dashboard")

                response.set_cookie(
                    "prev_qmsUser",
                    employee_code,
                    max_age=60 * 60 * 60,
                    secure=False,
                    httponly=True,
                    samesite="Lax",
                )
                return response

            # Authentication failed
            if auth_status.get("message") == "Access Denied":
                log_event(request, 2, f"Access denied for user {employee_code}")
                messages.error(request, "Too Many Attempts. Try Again Later")
                return render(
                    request,
                    "login/signin.html",
                    {
                        "employee_code": (
                            employee_code or request.COOKIES.get("prev_qmsUser")
                        )
                    },
                )
            messages.error(request, "Invalid username or password")

        except Exception:
            # Only call log_traceability if plant_code is available and db connection is possible
            plant_code = request.session.get("plant_code")
            try:
                if plant_code:
                    db = get_db_connection_machine(plant_code)
                    log_event(request, 3, traceback.format_exc())
                else:
                    logging.error(traceback.format_exc())
            except Exception:
                logging.error(traceback.format_exc())
            messages.error(request, "Something Went Wrong Contact Admin")

    # For GET
    return render(
        request,
        "login/signin.html",
        {"employee_code": (employee_code or request.COOKIES.get("prev_qmsUser"))},
    )


# def fileimport(request):
#     """Imports data from an Excel file and processes each row."""
#     file = "ui/unplannedreason.xls"
#     if file.endswith(".xls"):
#         df = pd.read_excel(file, sheet_name="Sheet1", engine="xlrd")
#     elif file.endswith(".xlsx"):
#         df = pd.read_excel(file, sheet_name="Sheet1", engine="openpyxl")
#     else:
#         return JsonResponse({"error": "Invalid file format."}, status=400)

#     for index, row in df.iterrows():
#         try:
# code = str(row.get("Code", "")).strip()
# code_group = str(row.get("Code Group", "")).strip()
# short_text = str(row.get("Short Text for Code", "")).strip()
# # unplanned =  Unplannedreason(
# #     code=code,
# #     code_group=code_group,
# #     short_text=short_text
# # )
# # unplanned.save()
#         print("finished")
#     except Exception as row_error:
#         print(f"Error processing row {index}: {row_error}")

# return render(request, "fileimport.html")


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
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    logs_collection = db["PMS_logs"]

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
                log_traceability(
                    request=None,
                    level=2,
                    message=f"Invalid date format for logs filter: {start_date}, {end_date}",
                )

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
