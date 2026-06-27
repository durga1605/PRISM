"""Require a navbar module to be enabled (non-admin users)."""

from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect

from core.nav_module_settings import _normalize_module_key
from core.plant_access import is_readonly_plant_view
from core.role_module_settings import get_nav_modules_for_user


def require_nav_module(module_key):
    """Redirect to home if module is disabled for this plant."""

    def decorator(view_func):
        """Wrap view to enforce module visibility."""

        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            """Call view when module is visible for plant and role."""
            role_id = request.session.get("role_id", "")
            plant_code = request.session.get("plant_code", "") or ""
            enabled = get_nav_modules_for_user(
                plant_code,
                role_id,
                is_cross_plant_view=is_readonly_plant_view(request),
            )
            if not enabled.get(_normalize_module_key(module_key), False):
                messages.error(request, "This module is not available.")
                return redirect("plant_data_screen")
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
