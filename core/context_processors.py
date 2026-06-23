"""Custom context processors for Django templates."""

from core.nav_module_settings import is_nav_admin
from core.role_module_settings import get_effective_enabled_map
from core.utils import sync_session_role


def custom_context(request):
    """
    Example custom context processor.
    Returns a dictionary to be added to the template context.
    """
    return {}


def another_context(request):
    """
    Another example context processor.
    """
    return {}


def employee_name(request):
    """
    Adds the employee name from the session to the template context.
    """
    return {"employee_name": request.session.get("employee_name", "")}


def user_role(request):
    """
    Adds the user's role_id from the session to the template context.
    Syncs from MongoDB so admin (role 2) is recognized after assignment.
    """
    return {"role_id": sync_session_role(request)}


def plant_code(request):
    """
    Adds the user's plant code and name from the session to the template context.
    """
    return {
        "plant_code": request.session.get("plant_code", "") or "",
        "plant_name": request.session.get("plant_name", "") or "",
    }


def show_sidebar(request):
    """
    Hide sidebar on plant picker (/home/). Show elsewhere once a plant is in session.
    """
    path = (request.path or "").rstrip("/")
    is_plant_picker = path == "/home" or path.endswith("/home")
    has_plant = bool((request.session.get("plant_code") or "").strip())
    return {
        "show_sidebar": has_plant and not is_plant_picker,
        "is_plant_picker": is_plant_picker,
    }


def nav_modules(request):
    """Navbar module toggles merged for current plant and user role."""

    plant_code = request.session.get("plant_code", "") or ""
    role_id = sync_session_role(request)
    return {
        "nav_modules_enabled": get_effective_enabled_map(plant_code, role_id),
        "is_nav_admin": is_nav_admin(role_id),
    }
