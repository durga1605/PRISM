"""Admin Module Settings — toggle navbar modules on/off (per plant)."""

import json

from django.contrib import messages
from django.contrib.auth import logout
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from core.nav_module_settings import (
    is_nav_admin,
    list_modules_for_admin,
    set_module_enabled,
)
from core.plants import get_plant_display
from core.views.mainviews import mongo_login_required


def _require_admin(request):
    """Require Admin."""
    if not is_nav_admin(request.session.get("role_id")):
        logout(request)
        return redirect("logout")
    return None


def _session_plant(request):
    """Session Plant."""
    plant_code = (request.session.get("plant_code") or "").strip()
    plant_name = (request.session.get("plant_name") or "").strip()
    return plant_code, plant_name


def _require_plant_session(request):
    """Require Plant Session."""
    plant_code, plant_name = _session_plant(request)
    if not plant_code:
        messages.warning(
            request,
            "Select a plant on the Home screen before opening Module Settings.",
        )
        return None, None, redirect("plant_data_screen")
    return plant_code, plant_name, None


def _plant_payload(request, payload):
    """Ensure API body plant_code matches session (per-plant toggles)."""
    plant_code, plant_name = _session_plant(request)
    if not plant_code:
        return None, JsonResponse({"error": "No plant selected"}, status=400)

    body_plant = (payload.get("plant_code") or "").strip()
    if body_plant and body_plant != plant_code:
        return None, JsonResponse(
            {"error": "Plant mismatch. Select the plant on Home and try again."},
            status=400,
        )
    return plant_code, None


@mongo_login_required
def module_settings_page(request):
    """Module Settings Page."""
    denied = _require_admin(request)
    if denied:
        return denied

    plant_code, plant_name, redirect_resp = _require_plant_session(request)
    if redirect_resp:
        return redirect_resp

    modules = list_modules_for_admin(plant_code)
    return render(
        request,
        "Settings/module_settings.html",
        {
            "modules": modules,
            "plant_code": plant_code,
            "plant_name": get_plant_display(plant_code, plant_name),
        },
    )


@mongo_login_required
@require_GET
def module_settings_list(request):
    """Module Settings List."""
    denied = _require_admin(request)
    if denied:
        return JsonResponse({"error": "Forbidden"}, status=403)

    plant_code, plant_name, redirect_resp = _require_plant_session(request)
    if redirect_resp:
        return JsonResponse({"error": "No plant selected"}, status=400)

    return JsonResponse(
        {
            "plant_code": plant_code,
            "plant_name": get_plant_display(plant_code, plant_name),
            "modules": list_modules_for_admin(plant_code),
        }
    )


@mongo_login_required
@require_POST
def module_settings_toggle(request):
    """Module Settings Toggle."""
    denied = _require_admin(request)
    if denied:
        return JsonResponse({"error": "Forbidden"}, status=403)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        payload = request.POST

    plant_code, plant_error = _plant_payload(request, payload)
    if plant_error:
        return plant_error

    module_key = (payload.get("module_key") or "").strip()
    if "enabled" not in payload:
        return JsonResponse({"error": "enabled required"}, status=400)

    enabled = payload.get("enabled")
    if isinstance(enabled, str):
        enabled = enabled.lower() in ("1", "true", "yes", "on")
    else:
        enabled = bool(enabled)

    employee_code = request.session.get("employee_code") or ""

    if not set_module_enabled(plant_code, module_key, enabled, employee_code):
        return JsonResponse({"error": "Invalid module"}, status=400)

    _, plant_name = _session_plant(request)
    return JsonResponse(
        {
            "ok": True,
            "plant_code": plant_code,
            "plant_name": get_plant_display(plant_code, plant_name),
            "module_key": module_key,
            "enabled": bool(enabled),
        }
    )
