"""Utility functions for logging and other core helpers."""

from datetime import datetime
from core.mongo_connection import get_db_connection_machine


def log_event(request, level, message, username=None, name=None):
    """
    Logs an event to the PMS_logs collection.
    level: 0=info, 1=success, 2=warning, 3=error
    message: Log message
    username: Optional username
    name: Optional employee name
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging PMS")
    db = get_db_connection_machine(plant_code)
    logs_collection = db["PMS_logs"]
    log_entry = {
        "timestamp": datetime.now(),
        "level": level,
        "message": message,
        "ip": get_client_ip(request),
        "username": username or request.session.get("employee_code", "---"),
        "name": name or request.session.get("employee_name", "---"),
    }
    logs_collection.insert_one(log_entry)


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
