"""Require a navbar module to be enabled (non-admin users)."""

from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect

from core.nav_module_settings import get_enabled_map, is_nav_admin, module_visible
from core.role_module_settings import get_role_enabled_map


def require_nav_module(module_key):
    """Redirect to home if module is disabled for this plant."""

    def decorator(view_func):
        """Wrap view to enforce module visibility."""

        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            """Call view when module is visible for plant and role."""
            role_id = request.session.get("role_id", "")
            plant_code = request.session.get("plant_code", "") or ""
            enabled = get_enabled_map(plant_code)
            role_enabled = get_role_enabled_map(plant_code, role_id)
            if not module_visible(enabled, role_id, module_key, role_enabled):
                messages.error(request, "This module is not available.")
                return redirect("plant_data_screen")
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
