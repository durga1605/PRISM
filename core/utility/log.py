"""
Logging utilities for the Core application of the Traceability project.
"""

from datetime import datetime

from core.mongo_connection import get_db_connection_machine


def log_traceability(request=None, level=0, message="", **kwargs):
    """Write a traceability log entry to the plant MongoDB."""

    username = kwargs.get("username")
    name = kwargs.get("name")
    plant_code = kwargs.get("plant_code")

    if request is not None:
        plant_code = plant_code or request.session.get("plant_code")

    if not plant_code:
        raise ValueError("Plant code is required for logging traceability")

    db = get_db_connection_machine(plant_code)

    log_entry = {
        "timestamp": datetime.now(),
        "level": level,
        "message": message,
        "url_path": request.path if request else "CELERY_TASK",
        "ip": get_client_ip(request) if request else "",
        "username": username
        or (request.session.get("employee_code", "") if request else "SYSTEM"),
        "name": name
        or (request.session.get("employee_name", "") if request else "SYSTEM"),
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
