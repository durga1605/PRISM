"""Admin settings for enabling sidebar pages per plant and role."""

import json

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from core.customer_selection import get_selected_customer_for_user
from core.plants import get_plant_display
from core.role_module_settings import list_modules_for_role_admin, list_roles_for_admin
from core.utils import normalize_role_id
from core.views.mainviews import mongo_login_required
from core.views.module_settings import (
    _require_admin,
    _require_plant_session,
    _session_plant,
)
from core.views.settings.nav_page_settings import (
    list_page_settings_for_role,
    set_role_page_enabled,
)


def _validated_role(plant_code, role_id):
    normalized = normalize_role_id(role_id)
    if not normalized:
        return None
    valid_ids = {
        normalize_role_id(role["role_id"]) for role in list_roles_for_admin(plant_code)
    }
    return normalized if normalized in valid_ids else None


@mongo_login_required
def page_settings_page(request):
    """Render the page-level navigation settings page."""
    denied = _require_admin(request)
    if denied:
        return denied

    plant_code, plant_name, redirect_resp = _require_plant_session(request)
    if redirect_resp:
        return redirect_resp

    roles = list_roles_for_admin(plant_code)
    if not roles:
        messages.warning(
            request, "No roles found. Create roles before configuring page access."
        )
        return redirect("createrole")

    selected_role_id = (
        normalize_role_id(request.GET.get("role_id")) or roles[0]["role_id"]
    )
    if not _validated_role(plant_code, selected_role_id):
        selected_role_id = roles[0]["role_id"]

    selected_cell = get_selected_customer_for_user(request)
    if not selected_cell:
        messages.warning(request, "Select a cell before configuring page settings.")
        return redirect("customer_select")

    modules = list_modules_for_role_admin(plant_code, selected_role_id)
    selected_module_key = request.GET.get("module_key", "")
    if selected_module_key not in {module["key"] for module in modules}:
        selected_module_key = modules[0]["key"] if modules else ""

    page_data = (
        list_page_settings_for_role(
            plant_code,
            selected_role_id,
            selected_module_key,
            selected_cell,
        )
        if selected_module_key
        else None
    )
    categories = page_data["categories"] if page_data else []
    selected_category = request.GET.get("category", "")
    if selected_category not in categories:
        selected_category = categories[0] if categories else ""
    return render(
        request,
        "Settings/plant_based_nav_settings.html",
        {
            "roles": roles,
            "modules": modules,
            "selected_role_id": selected_role_id,
            "selected_module_key": selected_module_key,
            "selected_category": selected_category,
            "selected_role_name": next(
                (
                    role["role_name"]
                    for role in roles
                    if normalize_role_id(role["role_id"]) == selected_role_id
                ),
                "",
            ),
            "categories": categories,
            "pages": page_data["pages"] if page_data else [],
            "plant_code": plant_code,
            "plant_name": get_plant_display(plant_code, plant_name),
            "selected_cell": selected_cell,
        },
    )


@mongo_login_required
@require_GET
def page_settings_list(request):
    """Return modules, categories, and page states for one role."""
    denied = _require_admin(request)
    if denied:
        return JsonResponse({"error": "Forbidden"}, status=403)

    plant_code, plant_name = _session_plant(request)
    if not plant_code:
        return JsonResponse({"error": "No plant selected"}, status=400)

    role_id = _validated_role(plant_code, request.GET.get("role_id"))
    if not role_id:
        return JsonResponse({"error": "Invalid role"}, status=400)

    cell_name = get_selected_customer_for_user(request)
    if not cell_name:
        return JsonResponse({"error": "No cell selected"}, status=400)

    modules = list_modules_for_role_admin(plant_code, role_id)
    module_key = (request.GET.get("module_key") or "").strip()
    page_data = (
        list_page_settings_for_role(plant_code, role_id, module_key, cell_name)
        if module_key
        else None
    )
    if module_key and page_data is None:
        return JsonResponse({"error": "Invalid module"}, status=400)

    role_name = next(
        (
            role["role_name"]
            for role in list_roles_for_admin(plant_code)
            if normalize_role_id(role["role_id"]) == role_id
        ),
        role_id,
    )
    return JsonResponse(
        {
            "plant_code": plant_code,
            "plant_name": get_plant_display(plant_code, plant_name),
            "role_id": role_id,
            "role_name": role_name,
            "modules": modules,
            "categories": page_data["categories"] if page_data else [],
            "pages": page_data["pages"] if page_data else [],
            "cell_name": cell_name,
        }
    )


@mongo_login_required
@require_POST
def page_settings_toggle(request):
    """Update one page setting for a role."""
    denied = _require_admin(request)
    if denied:
        return JsonResponse({"error": "Forbidden"}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON body"}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "JSON body must be an object"}, status=400)

    plant_code, _ = _session_plant(request)
    if not plant_code:
        return JsonResponse({"error": "No plant selected"}, status=400)
    body_plant = (payload.get("plant_code") or "").strip()
    if body_plant and body_plant != plant_code:
        return JsonResponse(
            {"error": "Plant mismatch. Select the plant on Home and try again."},
            status=400,
        )

    role_id = _validated_role(plant_code, payload.get("role_id"))
    if not role_id:
        return JsonResponse({"error": "Invalid role"}, status=400)

    module_key = (payload.get("module_key") or "").strip()
    page_key = (payload.get("page_key") or "").strip()
    if not module_key or not page_key or "enabled" not in payload:
        return JsonResponse(
            {"error": "module_key, page_key, and enabled are required"}, status=400
        )

    enabled_value = payload["enabled"]
    if isinstance(enabled_value, str):
        enabled = enabled_value.lower() in ("1", "true", "yes", "on")
    elif isinstance(enabled_value, bool):
        enabled = bool(enabled_value)
    else:
        return JsonResponse({"error": "enabled must be a boolean"}, status=400)

    cell_name = get_selected_customer_for_user(request)
    if not cell_name:
        return JsonResponse({"error": "No cell selected"}, status=400)

    if not set_role_page_enabled(
        plant_code,
        role_id,
        module_key,
        page_key,
        enabled,
        request.session.get("employee_code") or "",
        cell_name,
    ):
        return JsonResponse({"error": "Invalid module or page"}, status=400)

    return JsonResponse(
        {
            "ok": True,
            "role_id": role_id,
            "module_key": module_key,
            "page_key": page_key,
            "enabled": enabled,
            "cell_name": cell_name,
        }
    )
