"""Admin Role Module Settings — toggle navbar modules on/off per role."""

import json

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from core.nav_module_settings import is_nav_admin
from core.plants import get_plant_display
from core.role_module_settings import (
    list_modules_for_role_admin,
    list_roles_for_admin,
    set_role_module_enabled,
)
from core.utils import normalize_role_id
from core.views.mainviews import mongo_login_required
from core.views.module_settings import (
    _require_admin,
    _require_plant_session,
    _session_plant,
)


def _resolve_role_name(roles, role_id):
    """Return display name for a role id."""
    normalized = normalize_role_id(role_id)
    for role in roles:
        if normalize_role_id(role.get("role_id")) == normalized:
            return role.get("role_name") or f"Role {normalized}"
    return f"Role {normalized}"


def _role_payload(request, payload):
    """Ensure API body role_id is present and valid."""
    role_id = normalize_role_id(payload.get("role_id"))
    if not role_id:
        return None, JsonResponse({"error": "role_id required"}, status=400)

    plant_code, plant_name = _session_plant(request)
    if not plant_code:
        return None, JsonResponse({"error": "No plant selected"}, status=400)

    roles = list_roles_for_admin(plant_code)
    valid_ids = {normalize_role_id(item["role_id"]) for item in roles}
    if role_id not in valid_ids:
        return None, JsonResponse({"error": "Invalid role"}, status=400)

    return (plant_code, role_id, roles), None


@mongo_login_required
def role_module_settings_page(request):
    """Role Module Settings Page."""
    denied = _require_admin(request)
    if denied:
        return denied

    plant_code, plant_name, redirect_resp = _require_plant_session(request)
    if redirect_resp:
        return redirect_resp

    roles = list_roles_for_admin(plant_code)
    if not roles:
        messages.warning(
            request, "No roles found. Create roles before configuring access."
        )
        return redirect("createrole")

    selected_role_id = (
        normalize_role_id(request.GET.get("role_id")) or roles[0]["role_id"]
    )
    if selected_role_id not in {normalize_role_id(item["role_id"]) for item in roles}:
        selected_role_id = roles[0]["role_id"]

    modules = list_modules_for_role_admin(plant_code, selected_role_id)
    return render(
        request,
        "Settings/role_module_settings.html",
        {
            "roles": roles,
            "selected_role_id": selected_role_id,
            "selected_role_name": _resolve_role_name(roles, selected_role_id),
            "modules": modules,
            "plant_code": plant_code,
            "plant_name": get_plant_display(plant_code, plant_name),
        },
    )


@mongo_login_required
@require_GET
def role_module_settings_list(request):
    """Return module cards for one role."""
    denied = _require_admin(request)
    if denied:
        return JsonResponse({"error": "Forbidden"}, status=403)

    plant_code, plant_name, redirect_resp = _require_plant_session(request)
    if redirect_resp:
        return JsonResponse({"error": "No plant selected"}, status=400)

    role_id = normalize_role_id(request.GET.get("role_id"))
    if not role_id:
        return JsonResponse({"error": "role_id required"}, status=400)

    roles = list_roles_for_admin(plant_code)
    valid_ids = {normalize_role_id(item["role_id"]) for item in roles}
    if role_id not in valid_ids:
        return JsonResponse({"error": "Invalid role"}, status=400)

    return JsonResponse(
        {
            "plant_code": plant_code,
            "plant_name": get_plant_display(plant_code, plant_name),
            "role_id": role_id,
            "role_name": _resolve_role_name(roles, role_id),
            "modules": list_modules_for_role_admin(plant_code, role_id),
        }
    )


@mongo_login_required
@require_POST
def role_module_settings_toggle(request):
    """Toggle one module for one role."""
    denied = _require_admin(request)
    if denied:
        return JsonResponse({"error": "Forbidden"}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        payload = request.POST

    resolved, role_error = _role_payload(request, payload)
    if role_error:
        return role_error

    plant_code, role_id, roles = resolved

    module_key = (payload.get("module_key") or "").strip()
    if "enabled" not in payload:
        return JsonResponse({"error": "enabled required"}, status=400)

    enabled = payload.get("enabled")
    if isinstance(enabled, str):
        enabled = enabled.lower() in ("1", "true", "yes", "on")
    else:
        enabled = bool(enabled)

    employee_code = request.session.get("employee_code") or ""

    if not set_role_module_enabled(
        plant_code, role_id, module_key, enabled, employee_code
    ):
        return JsonResponse({"error": "Invalid module"}, status=400)

    return JsonResponse(
        {
            "ok": True,
            "plant_code": plant_code,
            "role_id": role_id,
            "role_name": _resolve_role_name(roles, role_id),
            "module_key": module_key,
            "enabled": bool(enabled),
        }
    )
