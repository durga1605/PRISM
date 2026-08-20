"""Custom HTTP error handlers — DB disconnect vs simple 500 page."""

from __future__ import annotations

import platform
import re
import subprocess
import sys
from urllib.parse import urlparse

from django.conf import settings
from django.http import HttpResponseServerError
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.csrf import requires_csrf_token

from core.plants import PLANT_NAMES, get_plant_display

# plant_code -> (settings attr, friendly label)
_PLANT_CONNECTION_SETTINGS = {
    "002": ("COE_CONNECTION", "COE Plant MongoDB"),
    "034": ("PGR_CONNECTION", "Pongalur Plant MongoDB"),
    "143": ("VLM_CONNECTION", "Vallam Plant MongoDB"),
    "003": ("ANNUR_CONNECTION", "Annur Plant MongoDB"),
    "004": ("VYM_CONNECTION", "Vaiyampalayam Plant MongoDB"),
    "123": ("PPM_CONNECTION", "P-Palayam Plant MongoDB"),
    "041": ("MONGO_HOST", "Kpalayam Plant MongoDB"),
}

_HOST_PORT_RE = re.compile(
    r"ServerDescription\s*\(\s*\(\s*['\"]([^'\"]+)['\"]\s*,\s*(\d+)\s*\)",
    re.IGNORECASE,
)
_HOST_PORT_SIMPLE_RE = re.compile(
    r"(?:mongodb(?:\+srv)?://[^/\s]+@)?([a-zA-Z0-9._-]+):(\d{2,5})"
)
_DB_ERROR_HINTS = (
    "serverselectiontimeouterror",
    "pymongo",
    "mongo",
    "no servers found",
    "connection refused",
    "serverselection",
    "networktimeout",
    "autoconnecterror",
)


def _resolve_home_url() -> str:
    try:
        return reverse("signin")
    except Exception:
        return "/"


def _host_port_from_uri(uri: str) -> tuple[str, int] | None:
    if not uri:
        return None
    try:
        parsed = urlparse(uri if "://" in uri else f"mongodb://{uri}")
        if parsed.hostname:
            return parsed.hostname, parsed.port or 27017
    except Exception:
        pass
    match = _HOST_PORT_SIMPLE_RE.search(uri)
    if match:
        return match.group(1), int(match.group(2))
    host = uri.strip()
    if host and "://" not in host and "@" not in host and "/" not in host:
        if ":" in host:
            name, _, port = host.partition(":")
            try:
                return name, int(port)
            except ValueError:
                return name, 27017
        return host, 27017
    return None


def _extract_host_from_text(text: str) -> tuple[str, int] | None:
    if not text:
        return None
    match = _HOST_PORT_RE.search(text)
    if match:
        return match.group(1), int(match.group(2))
    match = _HOST_PORT_SIMPLE_RE.search(text)
    if match:
        return match.group(1), int(match.group(2))
    return None


def _session_plant(request) -> tuple[str, str]:
    session = getattr(request, "session", None) or {}
    try:
        return (
            str(session.get("plant_code") or "").strip(),
            str(session.get("plant_name") or "").strip(),
        )
    except Exception:
        return "", ""


def _connection_for_plant(plant_code: str) -> dict | None:
    if plant_code not in _PLANT_CONNECTION_SETTINGS:
        return None
    attr, label = _PLANT_CONNECTION_SETTINGS[plant_code]
    raw = getattr(settings, attr, None) or ""
    host_port = _host_port_from_uri(str(raw))
    if not host_port:
        return None
    host, port = host_port
    return {
        "plant_code": plant_code,
        "plant_name": PLANT_NAMES.get(plant_code, f"Plant {plant_code}"),
        "setting_name": attr,
        "label": label,
        "host": host,
        "port": port,
    }


def _match_connection_by_host(host: str) -> dict | None:
    host_l = (host or "").lower()
    for plant_code in _PLANT_CONNECTION_SETTINGS:
        info = _connection_for_plant(plant_code)
        if info and info["host"].lower() == host_l:
            return info
    return None


def _looks_like_db_error(exception_name: str, exception_message: str) -> bool:
    blob = f"{exception_name}\n{exception_message}".lower()
    return any(hint in blob for hint in _DB_ERROR_HINTS)


def _ping_host(host: str, timeout_sec: float = 2.0) -> bool:
    """Return True if the host responds to ICMP ping."""
    if not host:
        return False
    system = platform.system().lower()
    try:
        if system == "windows":
            # -n count, -w timeout in milliseconds
            cmd = ["ping", "-n", "1", "-w", str(int(timeout_sec * 1000)), host]
        else:
            # -c count, -W timeout in seconds
            cmd = ["ping", "-c", "1", "-W", str(int(timeout_sec)), host]
        result = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout_sec + 1.5,
            check=False,
        )
        return result.returncode == 0
    except Exception:
        return False


def _resolve_db_target(request, exception_message: str) -> dict | None:
    """Pick the Mongo host to check from the error text or session plant."""
    from_error = _extract_host_from_text(exception_message)
    if from_error:
        host, port = from_error
        matched = _match_connection_by_host(host)
        if matched:
            return matched
        plant_code, plant_name = _session_plant(request)
        return {
            "plant_code": plant_code,
            "plant_name": get_plant_display(plant_code, plant_name) or "Unknown plant",
            "setting_name": "",
            "label": "MongoDB",
            "host": host,
            "port": port,
        }

    plant_code, plant_name = _session_plant(request)
    info = _connection_for_plant(plant_code)
    if info:
        if plant_name:
            info["plant_name"] = get_plant_display(plant_code, plant_name)
        return info
    return None


def _build_error_context(request, *, exception=None) -> dict:
    if exception is not None:
        exc_type = type(exception)
        exc_value = exception
    else:
        exc_type, exc_value, _tb = sys.exc_info()

    if exc_type is not None:
        exception_name = exc_type.__name__
        exception_module = getattr(exc_type, "__module__", "") or ""
        if exception_module and not exception_module.startswith("builtins"):
            exception_name = f"{exception_module}.{exception_name}"
        exception_message = (
            str(exc_value) if exc_value is not None else "No message provided."
        )
    else:
        exception_name = "UnknownError"
        exception_message = ""

    db_target = _resolve_db_target(request, exception_message)
    is_db_error = _looks_like_db_error(exception_name, exception_message)

    host_reachable = None
    is_db_disconnected = False
    disconnected_message = ""

    if db_target:
        host_reachable = _ping_host(db_target["host"])
        if not host_reachable or is_db_error:
            is_db_disconnected = True
            plant = db_target.get("plant_name") or db_target.get("plant_code") or ""
            label = db_target.get("label") or "MongoDB"
            host = db_target["host"]
            port = db_target.get("port") or 27017
            status = "unreachable" if host_reachable is False else "disconnected"
            disconnected_message = (
                f"{label} is {status}. "
                f"Host {host}:{port}"
                f"{f' ({plant})' if plant else ''} is not available."
            )
    elif is_db_error:
        is_db_disconnected = True
        disconnected_message = "Database connection is disconnected."

    if is_db_disconnected:
        title = "Database Disconnected"
        summary = disconnected_message
    else:
        title = "500 — Internal Server Error"
        summary = (
            "Something went wrong on the server. "
            "Please try again later or contact support if the problem continues."
        )

    return {
        "status_code": 500,
        "title": title,
        "summary": summary,
        "is_db_disconnected": is_db_disconnected,
        "disconnected_message": disconnected_message,
        "db_host": db_target["host"] if db_target else "",
        "db_port": db_target["port"] if db_target else "",
        "db_label": db_target["label"] if db_target else "",
        "db_plant": (db_target.get("plant_name") if db_target else "") or "",
        "host_reachable": host_reachable,
        "home_url": _resolve_home_url(),
    }


def _render_500(context: dict) -> HttpResponseServerError:
    try:
        html = render_to_string("500.html", context)
    except Exception:
        if context.get("is_db_disconnected"):
            body = context.get("disconnected_message") or "Database is disconnected."
            heading = "Database Disconnected"
        else:
            body = "An unexpected internal server error occurred."
            heading = "500 — Internal Server Error"
        html = (
            "<!DOCTYPE html><html><head><title>"
            f"{heading}</title></head>"
            "<body style='font-family:Segoe UI,Arial,sans-serif;padding:2rem;'>"
            f"<h1>{heading}</h1><p>{body}</p>"
            "<p><a href='/'>Back to Home</a></p></body></html>"
        )
    return HttpResponseServerError(html)


@requires_csrf_token
def server_error(request, *args, **kwargs):
    """handler500 — DB disconnect page or a simple internal error page."""
    return _render_500(_build_error_context(request))


def preview_server_error(request):
    """
    Preview pages:
      /__error__/500/           → DB disconnected sample
      /__error__/500/?generic=1 → plain internal server error
    """
    if request.GET.get("generic") == "1":
        try:
            raise RuntimeError("Non-database failure for generic 500 preview.")
        except RuntimeError as exc:
            return _render_500(_build_error_context(request, exception=exc))

    class ServerSelectionTimeoutError(TimeoutError):
        __module__ = "pymongo.errors"

    try:
        raise ServerSelectionTimeoutError(
            "No servers found yet, Timeout: 15.0s, Topology Description: "
            "<TopologyDescription id: preview, topology_type: Single, servers: "
            "[<ServerDescription ('10.100.4.100', 27017) server_type: Unknown, rtt: None>]>"
        )
    except ServerSelectionTimeoutError as exc:
        return _render_500(_build_error_context(request, exception=exc))
