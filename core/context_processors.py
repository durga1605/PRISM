"""Custom context processors for Django templates."""

from core.nav_module_settings import get_enabled_map, is_nav_admin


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
    """
    return {"role_id": request.session.get("role_id")}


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
    Always show the sidebar on normal app pages and only hide it on the auth/login screens.
    """
    path = (request.path or "").lower().rstrip("/")
    is_auth_page = path in ("", "/", "/auth", "/signin", "/logout")

    return {
        "show_sidebar": not is_auth_page,
        "is_plant_picker": path.endswith("/home") or path == "/home",
    }


def nav_modules(request):
    """Navbar module toggles from Module Settings (per plant)."""

    plant_code = request.session.get("plant_code", "") or ""
    role_id = request.session.get("role_id", "")
    return {
        "nav_modules_enabled": get_enabled_map(plant_code),
        "is_nav_admin": is_nav_admin(role_id),
    }
