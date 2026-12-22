"""Custom context processors for Django templates."""

from core.customer_selection import get_selected_customer_for_user
from core.nav_module_settings import is_nav_admin
from core.plant_access import (
    ensure_home_plant_session,
    filter_cross_plant_nav_modules,
    get_home_plant_code,
    is_readonly_plant_view,
)
from core.role_module_settings import get_nav_modules_for_user
from core.utils import sync_session_role
from core.views.settings.nav_page_settings import get_nav_page_enabled_map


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
    ensure_home_plant_session(request)
    return {
        "plant_code": request.session.get("plant_code", "") or "",
        "plant_name": request.session.get("plant_name", "") or "",
        "home_plant_code": get_home_plant_code(request),
        "home_plant_name": request.session.get("home_plant_name", "") or "",
        "is_home_plant": not is_readonly_plant_view(request),
        "is_readonly_view": is_readonly_plant_view(request),
    }


def show_sidebar(request):
    """Hide sidebar while the user is choosing a plant or customer."""
    path = (request.path or "").rstrip("/")
    is_plant_picker = path == "/home" or path.endswith("/home")
    is_customer_picker = path == "/customer_select" or path.endswith("/customer_select")
    has_plant = bool((request.session.get("plant_code") or "").strip())
    return {
        "show_sidebar": has_plant and not is_plant_picker and not is_customer_picker,
        "is_plant_picker": is_plant_picker,
    }


def nav_modules(request):
    """Navbar module toggles for current plant, role, and context."""

    plant_code = request.session.get("plant_code", "") or ""
    role_id = sync_session_role(request)
    cross = is_readonly_plant_view(request)

    # Get module visibility
    enabled = get_nav_modules_for_user(
        plant_code,
        role_id,
        is_cross_plant_view=cross,
    )

    if cross and not is_nav_admin(role_id):
        enabled = filter_cross_plant_nav_modules(enabled)

    # Get individual page visibility
    page_map = get_nav_page_enabled_map(
        plant_code,
        role_id,
        is_cross_plant_view=cross,
        cell_name=get_selected_customer_for_user(request),
    )

    # DEBUG
    print("\n========== CURRENT USER NAV DEBUG ==========")
    print("EMPLOYEE:", request.session.get("employee_code"))
    print("SESSION ROLE:", request.session.get("role_id"))
    print("SYNCED ROLE:", role_id)
    print("PLANT:", plant_code)
    print("CELL:", get_selected_customer_for_user(request))
    print("PROJECT MODULE:", enabled.get("project"))
    print("PROJECT LIST PAGE:", page_map.get("/projectlist/"))
    print("CREATE PROJECT PAGE:", page_map.get("/project/"))
    print("CROSS PLANT:", cross)
    print("============================================\n")

    return {
        "nav_modules_enabled": enabled,
        "nav_pages_enabled": page_map,
        "is_nav_admin": is_nav_admin(role_id),
    }
