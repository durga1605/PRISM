"""
Logging utilities for the Core application of the Traceability project.
"""

from datetime import datetime

from django.http import request

from core.mongo_connection import get_db_connection_machine


def log_traceability(message="", request=None, level=0, **kwargs):
    """Write a traceability log entry to the plant MongoDB."""

    # Back-compat: some callers passed message as the first positional arg.
    if isinstance(request, str):
        message = request
        request = None

    username = kwargs.get("username")
    name = kwargs.get("name")
    plant_code = kwargs.get("plant_code")

    if request is not None and hasattr(request, "session"):
        plant_code = plant_code or request.session.get("plant_code")

    if not plant_code:
        return

    db = get_db_connection_machine(plant_code)

    has_session = request is not None and hasattr(request, "session")
    log_entry = {
        "timestamp": datetime.now(),
        "level": level,
        "message": message,
        "url_path": (
            getattr(request, "path", "CELERY_TASK") if request else "CELERY_TASK"
        ),
        "ip": get_client_ip(request) if request and hasattr(request, "META") else "",
        "username": username
        or (request.session.get("employee_code", "") if has_session else "SYSTEM"),
        "name": name
        or (request.session.get("employee_name", "") if has_session else "SYSTEM"),
    }

    db["traceability_log"].insert_one(log_entry)


def get_client_ip(request):
    """
    Returns the client IP address from the request.
    """
    x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if x_forwarded_for:
        ip = x_forwarded_for.split(",")[0]
    else:
        ip = request.META.get("REMOTE_ADDR")
    return ip
