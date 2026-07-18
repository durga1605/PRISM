"""Package/module `core.views.Email`."""

import json
import traceback

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from core.mongo_connection import get_db_connection_machine
from core.plant_registry import PLANT_REGISTRY
from core.utility.log import log_traceability

from .mainviews import mongo_login_required

COLLECTION = "prism_email_config"

# Categories must match template data-mail-category values
ALLOWED_CATEGORIES = frozenset(
    {
        "tool_calibration",
        "report_workorder",
        "report_heattreatment",
        "report_oee_shiftwise",
        "report_oee_daily",
        "report_downtime",
        "report_wip",
        "report_packing",
    }
)

_PLANT_CODES = {p["code"] for p in PLANT_REGISTRY}
_ADMIN_ROLE_ID = "2"
_CROSS_PLANT_CODE = "002"


def _normalize_plant_code(value):
    """Normalize Plant Code."""
    if value is None:
        return ""
    s = str(value).strip()
    if not s:
        return ""
    if s.isdigit():
        return s.zfill(3)
    return s


def _get_selected_plant(request):
    """Get Selected Plant."""
    plant_code = request.session.get("plant_code") or ""
    plant_code = _normalize_plant_code(plant_code)
    if not plant_code:
        return "", ""

    plant_name = next(
        (p["name"] for p in PLANT_REGISTRY if p["code"] == plant_code), ""
    )
    if not plant_name:
        plant_name = (request.session.get("plant_name") or "").strip()
    return plant_code, plant_name


def _is_admin(request):
    """Is Admin."""
    return str(request.session.get("role_id", "")) == _ADMIN_ROLE_ID


def _can_access_all_plants(request):
    """Is Admin."""
    # Business rule:
    # - If selected plant is COE (002), allow all rows.
    # - Otherwise restrict to selected plant row.
    selected_code, _ = _get_selected_plant(request)
    return selected_code == _CROSS_PLANT_CODE


def _visible_plants(request):
    """Show all rows only for COE(002); all other plant selections are single-row."""
    if _can_access_all_plants(request):
        return [{"code": p["code"], "name": p["name"]} for p in PLANT_REGISTRY]
    code, name = _get_selected_plant(request)
    if not code:
        return []
    return [{"code": code, "name": name}]


@mongo_login_required
def email_page(request):
    """Email Page."""
    plant_code, plant_name = _get_selected_plant(request)
    ctx = {
        "session_plant_code": plant_code,
        "session_plant_name": plant_name,
        "is_admin": _can_access_all_plants(request),
    }
    return render(request, "Email/Email.html", ctx)


@mongo_login_required
@require_GET
def email_config_rows(request):
    """Email Page."""
    category = (request.GET.get("category") or "").strip()
    if category not in ALLOWED_CATEGORIES:
        return JsonResponse({"error": "Invalid category"}, status=400)

    session_plant_code, _ = _get_selected_plant(request)
    plants = _visible_plants(request)
    if not plants:
        return JsonResponse({"rows": [], "session_plant_code": ""})

    rows = []
    for p in plants:
        code = p["code"]
        name = p["name"]
        try:
            db = get_db_connection_machine(code)
            doc = db[COLLECTION].find_one({"category": category}) or {}
        except (ValueError, Exception):
            rows.append(
                {
                    "plant_code": code,
                    "plant_name": name,
                    "to_emails": "—",
                    "cc_emails": "—",
                    "bcc_emails": "",
                    "is_active": True,
                }
            )
            continue

        to_emails = doc.get("to_emails") or ""
        cc_emails = doc.get("cc_emails") or ""
        bcc_emails = doc.get("bcc_emails") or ""
        rows.append(
            {
                "plant_code": code,
                "plant_name": name,
                "to_emails": to_emails if str(to_emails).strip() else "—",
                "cc_emails": cc_emails if str(cc_emails).strip() else "—",
                "bcc_emails": bcc_emails,
                "is_active": bool(doc.get("is_active", True)),
            }
        )
    return JsonResponse(
        {
            "rows": rows,
            "session_plant_code": session_plant_code,
            "is_admin": _is_admin(request),
        }
    )


@mongo_login_required
@require_GET
def email_config_detail(request):
    """Email Config Detail."""
    category = (request.GET.get("category") or "").strip()
    requested_plant = _normalize_plant_code(request.GET.get("plant_code"))
    session_plant_code, session_plant_name = _get_selected_plant(request)

    if category not in ALLOWED_CATEGORIES:
        return JsonResponse({"error": "Invalid request"}, status=400)

    # Cross-plant read is allowed only when selected plant is COE (002).
    if _can_access_all_plants(request) and requested_plant in _PLANT_CODES:
        plant_code = requested_plant
        plant_name = next(
            (p["name"] for p in PLANT_REGISTRY if p["code"] == plant_code), ""
        )
    else:
        plant_code = session_plant_code
        plant_name = session_plant_name

    if not plant_code:
        return JsonResponse({"error": "Plant not selected"}, status=400)

    try:
        db = get_db_connection_machine(plant_code)
        doc = db[COLLECTION].find_one({"category": category}) or {}
    except (ValueError, Exception) as e:
        return JsonResponse({"error": str(e)}, status=500)

    return JsonResponse(
        {
            "plant_code": plant_code,
            "plant_name": plant_name,
            "category": category,
            "to_emails": doc.get("to_emails") or "",
            "cc_emails": doc.get("cc_emails") or "",
            "bcc_emails": doc.get("bcc_emails") or "",
            "is_active": bool(doc.get("is_active", True)),
        }
    )


@mongo_login_required
@require_POST
def email_config_save(request):
    """Email Config Save."""
    try:
        payload = json.loads(request.body.decode() or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    category = (payload.get("category") or "").strip()
    if category not in ALLOWED_CATEGORIES:
        return JsonResponse({"error": "Invalid request"}, status=400)

    requested_plant = _normalize_plant_code(payload.get("plant_code"))
    session_plant_code, _ = _get_selected_plant(request)

    # Cross-plant save is allowed only when selected plant is COE (002).
    if _can_access_all_plants(request) and requested_plant in _PLANT_CODES:
        plant_code = requested_plant
    else:
        if not session_plant_code:
            return JsonResponse({"error": "Plant not selected"}, status=400)
        if requested_plant and requested_plant != session_plant_code:
            return JsonResponse({"error": "Plant mismatch"}, status=400)
        plant_code = session_plant_code

    if plant_code not in _PLANT_CODES:
        return JsonResponse({"error": "Invalid plant"}, status=400)

    to_emails = _norm_email_field(payload.get("to_emails"))
    cc_emails = _norm_email_field(payload.get("cc_emails"))
    bcc_emails = _norm_email_field(payload.get("bcc_emails") or "")
    is_active = bool(payload.get("is_active", True))

    try:
        db = get_db_connection_machine(plant_code)
        db[COLLECTION].update_one(
            {"category": category},
            {
                "$set": {
                    "category": category,
                    "to_emails": to_emails,
                    "cc_emails": cc_emails,
                    "bcc_emails": bcc_emails,
                    "is_active": is_active,
                }
            },
            upsert=True,
        )
    except (ValueError, Exception) as e:
        try:
            log_traceability(
                request,
                3,
                f"Email config save failed for {plant_code}/{category}: {e}",
            )
        except Exception:
            log_traceability(
                request=None,
                level=2,
                message=(
                    "Error occurred while logging email config save failure: "
                    f"{traceback.print_exc()}"
                ),
            )
        return JsonResponse({"error": str(e)}, status=500)

    try:
        log_traceability(
            request,
            1,
            f"Saved mail config for plant {plant_code} category {category} "
            f"(active={is_active})",
        )
    except Exception:
        log_traceability(
            request=None,
            level=2,
            message=(
                "Error occurred while logging email config save success: "
                f"{traceback.print_exc()}"
            ),
        )

    return JsonResponse({"ok": True})


def _norm_email_field(v):
    """Norm Email Field."""
    if v is None:
        return ""
    s = " ".join(str(v).split())
    return s.strip()
