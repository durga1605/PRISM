"""Views and utility functions for the Django application."""

import logging
import traceback
from datetime import datetime, timedelta, timezone
from functools import wraps

import requests
from bson import ObjectId
from bson.decimal128 import Decimal128
from bson.int64 import Int64
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from pymongo import errors as pymongo_errors

from core.mongo_connection import get_db_connection_machine
from core.plant_access import set_login_plants
from core.utils import normalize_role_id, resolve_login_role_id

PLANT_CODE_ALIASES = {
    "002": "002",
    "045": "002",
    "001": "002",
}
COE_ROLE_ID = "11"

IST = timezone(timedelta(hours=5, minutes=30))

LOG_DATETIME_FORMATS = (
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d",
)


def _parse_log_datetime(value, end=False):
    """Parse a date or datetime-local value into an IST-aware datetime."""
    value = str(value or "").strip()
    if not value:
        return None
    has_time = "T" in value or " " in value
    parsed = None
    for fmt in LOG_DATETIME_FORMATS:
        try:
            parsed = datetime.strptime(value, fmt)
            break
        except ValueError:
            continue
    if parsed is None:
        raise ValueError("invalid")
    if end and not has_time:
        parsed = parsed.replace(hour=23, minute=59, second=59)
    return parsed.replace(tzinfo=IST)


_LOG_LEVEL_BY_VALUE = {
    0: "INFO",
    1: "SUCCESS",
    2: "WARNING",
    3: "ERROR",
    4: "DEBUG",
}


def _parse_log_timestamp(value):
    """Parse a log timestamp (Date, numeric string, or text) into IST."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=IST)
        return value.astimezone(IST)
    text = str(value).strip()
    if not text:
        return None
    for fmt in (
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%f%z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d",
    ):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=IST)
        return parsed.astimezone(IST)
    return None


def _log_level_query(level):
    """Build a MongoDB query matching a log level across int and string forms."""
    level = str(level or "ALL").strip().upper()
    if level == "ALL":
        return None
    mapping = {
        "INFO": ([0], ["INFO", "0"]),
        "SUCCESS": ([1], ["SUCCESS", "1"]),
        "WARNING": ([2], ["WARNING", "WARN", "2"]),
        "ERROR": ([3], ["ERROR", "3"]),
        "DEBUG": ([4], ["DEBUG", "4"]),
    }
    if level not in mapping:
        raise ValueError("invalid")
    int_values, str_values = mapping[level]
    return {"level": {"$in": int_values + str_values}}


def _normalize_log_level(value):
    if isinstance(value, int):
        return _LOG_LEVEL_BY_VALUE.get(value, "UNKNOWN")
    text = str(value or "").strip().upper()
    if text.isdigit() and int(text) in _LOG_LEVEL_BY_VALUE:
        return _LOG_LEVEL_BY_VALUE[int(text)]
    if text == "WARN":
        text = "WARNING"
    if text not in ("INFO", "SUCCESS", "WARNING", "ERROR", "DEBUG"):
        return "UNKNOWN"
    return text


def _build_log_conditions(timestamp_field, start_dt, end_dt, level, module, search):
    conditions = []
    if timestamp_field:
        conditions.append({timestamp_field: {"$gte": start_dt, "$lte": end_dt}})
    level_query = _log_level_query(level)
    if level_query:
        conditions.append(level_query)
    if module:
        conditions.append(
            {
                "$or": [
                    {"module": module},
                    {"component": module},
                    {"logger": module},
                    {"service": module},
                ]
            }
        )
    if search:
        import re

        pattern = re.escape(str(search).strip())
        conditions.append(
            {
                "$or": [
                    {field: {"$regex": pattern, "$options": "i"}}
                    for field in (
                        "message",
                        "msg",
                        "description",
                        "error",
                        "exception",
                        "module",
                        "component",
                        "logger",
                        "service",
                        "username",
                        "user",
                        "name",
                        "employee_code",
                        "ip",
                        "ip_address",
                    )
                ]
            }
        )
    return conditions


def _summarize_logs(normalized_logs):
    return {
        "total": len(normalized_logs),
        "error": sum(1 for l in normalized_logs if l["level_name"] == "ERROR"),
        "warning": sum(1 for l in normalized_logs if l["level_name"] == "WARNING"),
        "info": sum(1 for l in normalized_logs if l["level_name"] == "INFO"),
        "success": sum(1 for l in normalized_logs if l["level_name"] == "SUCCESS"),
    }


def _normalize_logs_for_display(logs, plant_code=None):
    normalized = []
    for log in logs:
        timestamp = log.get("timestamp")
        parsed_timestamp = _parse_log_timestamp(timestamp)
        if parsed_timestamp is not None:
            timestamp_display = parsed_timestamp.strftime("%Y-%m-%d %H:%M:%S")
        elif hasattr(timestamp, "strftime"):
            timestamp_display = timestamp.strftime("%Y-%m-%d %H:%M:%S")
        else:
            timestamp_display = str(timestamp or "-")
        normalized.append(
            {
                "timestamp_display": timestamp_display,
                "timestamp": str(timestamp or "-"),
                "module": log.get("module") or "-",
                "method": log.get("method") or "-",
                "level_name": _normalize_log_level(log.get("level")),
                "level": _normalize_log_level(log.get("level")),
                "plant_code": log.get("plant_code") or plant_code or "-",
                "ip_address": log.get("ip_address") or log.get("ip") or "-",
                "username": log.get("username")
                or log.get("user")
                or log.get("name")
                or "-",
                "message": log.get("message") or "-",
                "path": log.get("path") or log.get("url") or "-",
            }
        )
    return normalized


def _available_modules(collection):
    modules = set()
    for field in ("module", "component", "logger", "service"):
        try:
            for value in collection.distinct(field):
                if value is not None and str(value).strip():
                    modules.add(str(value).strip())
        except Exception:
            continue
    return sorted(modules)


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

                except (
                    pymongo_errors.ServerSelectionTimeoutError,
                    pymongo_errors.ConnectionFailure,
                    pymongo_errors.ConfigurationError,
                ):
                    messages.error(
                        request, f"MongoDB Connection Failed in plant - {plant_code}"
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
    Renders the logs page with optional date/time filtering.
    Supports AJAX (JSON) responses for interactive filtering.
    Defaults to today's logs when no filter is provided.
    """
    plant_code = str(request.session.get("plant_code") or "").strip()
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    logs_collection = db["PMS_logs"]

    is_ajax = (
        request.GET.get("ajax") == "1"
        or request.headers.get("x-requested-with") == "XMLHttpRequest"
    )

    raw_start = request.POST.get("start_date") or request.GET.get("start_date") or ""
    raw_end = request.POST.get("end_date") or request.GET.get("end_date") or ""
    level = request.POST.get("level") or request.GET.get("level") or "ALL"
    module = request.POST.get("module") or request.GET.get("module") or ""
    search = request.POST.get("search") or request.GET.get("search") or ""

    now_ist = datetime.now(IST)
    today_start_ist = now_ist.replace(hour=0, minute=0, second=0, microsecond=0)

    try:
        start_dt = _parse_log_datetime(raw_start) if raw_start else today_start_ist
        end_dt = _parse_log_datetime(raw_end, end=True) if raw_end else now_ist
    except ValueError:
        start_dt = today_start_ist
        end_dt = now_ist

    if start_dt > end_dt:
        start_dt, end_dt = end_dt, start_dt

    display_start = start_dt.strftime("%Y-%m-%dT%H:%M")
    display_end = end_dt.strftime("%Y-%m-%dT%H:%M")

    try:
        conditions = _build_log_conditions(
            "timestamp", start_dt, end_dt, level, module, search
        )
    except ValueError:
        conditions = _build_log_conditions(
            "timestamp", today_start_ist, now_ist, "ALL", "", ""
        )
    filter_query = {"$and": conditions}

    if is_ajax:
        print(f"[DEBUG view_logs] plant_code={plant_code}, filter_query={filter_query}")
        logs = list(logs_collection.find(filter_query).sort("timestamp", -1))
        print(f"[DEBUG view_logs] Found {len(logs)} raw logs")
        if logs:
            print(f"[DEBUG view_logs] First log sample: {logs[0]}")
        normalized_logs = _normalize_logs_for_display(logs, plant_code)
        print(f"[DEBUG view_logs] Normalized {len(normalized_logs)} logs")
        if normalized_logs:
            print(f"[DEBUG view_logs] First normalized: {normalized_logs[0]}")
        return JsonResponse(
            {
                "status": "success",
                "logs": normalized_logs,
                "modules": _available_modules(logs_collection),
                "start_date": display_start,
                "end_date": display_end,
            }
        )

    return render(
        request,
        "logs/prism_logs.html",
        {
            "start_date": display_start,
            "end_date": display_end,
            "modules": _available_modules(logs_collection),
        },
    )


@mongo_login_required
def operator_buddy_logs(request):
    """Render or (AJAX) return Operator Buddy logs (app_logs) with filters."""
    plant_code = str(request.session.get("plant_code") or "").strip()
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    is_ajax = (
        request.GET.get("ajax") == "1"
        or request.headers.get("x-requested-with") == "XMLHttpRequest"
    )

    db = get_db_connection_machine(plant_code)
    logs_collection = db["app_logs"]

    raw_start = request.POST.get("start_date") or request.GET.get("start_date") or ""
    raw_end = request.POST.get("end_date") or request.GET.get("end_date") or ""
    level = request.POST.get("level") or request.GET.get("level") or "ALL"
    module = request.POST.get("module") or request.GET.get("module") or ""
    search = request.POST.get("search") or request.GET.get("search") or ""

    now_ist = datetime.now(IST)
    today_start_ist = now_ist.replace(hour=0, minute=0, second=0, microsecond=0)

    try:
        start_dt = _parse_log_datetime(raw_start) if raw_start else today_start_ist
        end_dt = _parse_log_datetime(raw_end, end=True) if raw_end else now_ist
    except ValueError:
        start_dt = today_start_ist
        end_dt = now_ist

    if start_dt > end_dt:
        start_dt, end_dt = end_dt, start_dt

    display_start = start_dt.strftime("%Y-%m-%dT%H:%M")
    display_end = end_dt.strftime("%Y-%m-%dT%H:%M")

    try:
        conditions = _build_log_conditions(
            "timestamp", start_dt, end_dt, level, module, search
        )
    except ValueError:
        conditions = _build_log_conditions(
            "timestamp", today_start_ist, now_ist, "ALL", "", ""
        )

    conditions = [{"plant_code": plant_code}] + conditions

    # Add timestamp range that handles both datetime and string formats
    start_str = start_dt.strftime("%Y-%m-%d %H:%M:%S")
    end_str = end_dt.strftime("%Y-%m-%d %H:%M:%S")
    conditions.append(
        {
            "$or": [
                {"timestamp": {"$gte": start_dt, "$lte": end_dt}},
                {
                    "timestamp": {
                        "$type": "string",
                        "$gte": start_str,
                        "$lte": end_str,
                    },
                },
            ]
        }
    )
    filter_query = {"$and": conditions}

    if is_ajax:
        print(
            f"[DEBUG operator_buddy_logs] plant_code={plant_code}, filter_query={filter_query}"
        )
        # Debug: check total docs and sample timestamps
        total_count = logs_collection.count_documents({"plant_code": plant_code})
        print(f"[DEBUG operator_buddy_logs] Total docs for plant_code: {total_count}")
        sample = logs_collection.find_one(
            {"plant_code": plant_code}, {"timestamp": 1, "_id": 0}
        )
        print(f"[DEBUG operator_buddy_logs] Sample timestamp: {sample}")

        # Try with the full filter first
        logs = list(logs_collection.find(filter_query).sort("timestamp", -1))
        print(f"[DEBUG operator_buddy_logs] Found {len(logs)} raw logs with filter")

        # Fallback: if no results, try just plant_code (no timestamp filter)
        if not logs:
            print(
                "[DEBUG operator_buddy_logs] Fallback: querying without timestamp filter"
            )
            logs = list(
                logs_collection.find({"plant_code": plant_code})
                .sort("timestamp", -1)
                .limit(100)
            )
            print(f"[DEBUG operator_buddy_logs] Fallback found {len(logs)} logs")

        if logs:
            print(f"[DEBUG operator_buddy_logs] First log sample: {logs[0]}")
        normalized_logs = _normalize_logs_for_display(logs, plant_code)
        print(f"[DEBUG operator_buddy_logs] Normalized {len(normalized_logs)} logs")
        if normalized_logs:
            print(f"[DEBUG operator_buddy_logs] First normalized: {normalized_logs[0]}")
        return JsonResponse(
            {
                "status": "success",
                "logs": normalized_logs,
                "modules": _available_modules(logs_collection),
                "start_date": display_start,
                "end_date": display_end,
            }
        )

    return render(
        request,
        "logs/operator_buddy_logs.html",
        {
            "start_date": display_start,
            "end_date": display_end,
            "modules": _available_modules(logs_collection),
        },
    )


def _mqtt_json_value(value):
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=IST)
        return value.astimezone(IST).isoformat()
    if isinstance(value, (ObjectId, Decimal128)):
        return str(value)
    if isinstance(value, Int64):
        return int(value)
    if isinstance(value, dict):
        return {str(key): _mqtt_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_mqtt_json_value(item) for item in value]
    return value


@mongo_login_required
def kpm_mqtt_logs(request):
    """Render or return KPM MQTT command logs from kpm_mqtt_logs."""
    plant_code = str(request.session.get("plant_code") or "").strip()
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    is_ajax = (
        request.GET.get("ajax") == "1"
        or request.headers.get("x-requested-with") == "XMLHttpRequest"
    )
    db = get_db_connection_machine(plant_code)
    logs_collection = db["kpm_mqtt_logs"]

    raw_start = request.POST.get("start_date") or request.GET.get("start_date") or ""
    raw_end = request.POST.get("end_date") or request.GET.get("end_date") or ""
    machine = request.POST.get("machine") or request.GET.get("machine") or ""
    status = request.POST.get("status") or request.GET.get("status") or ""
    command = request.POST.get("command") or request.GET.get("command") or ""
    search = request.POST.get("search") or request.GET.get("search") or ""

    now_ist = datetime.now(IST)
    today_start_ist = now_ist.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        start_dt = _parse_log_datetime(raw_start) if raw_start else today_start_ist
        end_dt = _parse_log_datetime(raw_end, end=True) if raw_end else now_ist
    except ValueError:
        start_dt = today_start_ist
        end_dt = now_ist
    if start_dt > end_dt:
        start_dt, end_dt = end_dt, start_dt

    display_start = start_dt.strftime("%Y-%m-%dT%H:%M")
    display_end = end_dt.strftime("%Y-%m-%dT%H:%M")
    start_utc = start_dt.astimezone(timezone.utc)
    end_utc = end_dt.astimezone(timezone.utc)

    conditions = [{"created_at": {"$gte": start_utc, "$lte": end_utc}}]
    if machine:
        conditions.append({"machine_id": machine})
    if status:
        conditions.append({"status": status})
    if command:
        conditions.append({"command": command})
    if search:
        escaped = __import__("re").escape(search)
        regex = {"$regex": escaped, "$options": "i"}
        conditions.append(
            {
                "$or": [
                    {"machine_id": regex},
                    {"command": regex},
                    {"topic": regex},
                    {"source": regex},
                    {"reason": regex},
                    {"status": regex},
                    {"broker": regex},
                ]
            }
        )

    if is_ajax:
        logs = list(logs_collection.find({"$and": conditions}).sort("created_at", -1))
        normalized_logs = []
        for log in logs:
            created_at = log.get("created_at")
            if isinstance(created_at, datetime):
                if created_at.tzinfo is None:
                    parsed_created = created_at.replace(tzinfo=timezone.utc).astimezone(
                        IST
                    )
                else:
                    parsed_created = created_at.astimezone(IST)
            else:
                parsed_created = _parse_log_timestamp(created_at)
            normalized_logs.append(
                {
                    "machine_id": log.get("machine_id") or "-",
                    "signal": _mqtt_json_value(log.get("signal")),
                    "command": log.get("command") or "-",
                    "topic": log.get("topic") or "-",
                    "request_payload": _mqtt_json_value(log.get("request_payload")),
                    "source": log.get("source") or "-",
                    "reason": log.get("reason") or "-",
                    "status": log.get("status") or "-",
                    "broker": log.get("broker") or "-",
                    "created_at": (
                        parsed_created.strftime("%Y-%m-%d %H:%M:%S")
                        if parsed_created
                        else str(created_at or "-")
                    ),
                }
            )
        return JsonResponse(
            {
                "status": "success",
                "logs": normalized_logs,
                "machines": sorted(
                    {
                        str(value)
                        for value in logs_collection.distinct("machine_id")
                        if value
                    }
                ),
                "statuses": sorted(
                    {
                        str(value)
                        for value in logs_collection.distinct("status")
                        if value
                    }
                ),
                "commands": sorted(
                    {
                        str(value)
                        for value in logs_collection.distinct("command")
                        if value
                    }
                ),
            }
        )

    return render(
        request,
        "logs/kpm_mqtt_logs.html",
        {
            "start_date": display_start,
            "end_date": display_end,
            "machines": sorted(
                {
                    str(value)
                    for value in logs_collection.distinct("machine_id")
                    if value
                }
            ),
            "statuses": sorted(
                {str(value) for value in logs_collection.distinct("status") if value}
            ),
            "commands": sorted(
                {str(value) for value in logs_collection.distinct("command") if value}
            ),
        },
    )
