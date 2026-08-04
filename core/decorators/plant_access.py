"""Block writes when user is viewing another plant."""

from functools import wraps

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme

from core.plant_access import is_readonly_plant_view


def _wants_json(request):
    if (request.content_type or "").startswith("application/json"):
        return True
    if request.GET.get("ajax") == "1":
        return True
    accept = request.headers.get("Accept", "")
    return "application/json" in accept


def readonly_denied_response(request, fallback_url_name="tool_fixture_master_list"):
    """JSON or redirect response for cross-plant write denial."""
    if _wants_json(request):
        return JsonResponse(
            {"error": "Read-only access when viewing another plant."},
            status=403,
        )
    messages.error(request, "Read-only access when viewing another plant.")
    referer = request.META.get("HTTP_REFERER")
    if referer and url_has_allowed_host_and_scheme(
        referer,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(referer)
    return redirect(fallback_url_name)


def block_if_readonly_view(view_func):
    """Deny entire view in cross-plant read-only mode."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if is_readonly_plant_view(request):
            return readonly_denied_response(request)
        return view_func(request, *args, **kwargs)

    return _wrapped


def require_home_plant_write(view_func):
    """Allow GET/HEAD; block mutating methods in cross-plant read-only mode."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if is_readonly_plant_view(request) and request.method not in (
            "GET",
            "HEAD",
        ):
            return readonly_denied_response(request)
        return view_func(request, *args, **kwargs)

    return _wrapped
