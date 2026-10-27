"""Line Master views — MongoDB-backed production line configuration.

Persists line names in a dedicated ``PMS_line_master`` collection,
using the project's existing ``get_db_connection_machine`` connection pattern.
"""

import json
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId
from django.contrib import messages as django_messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST
from pymongo import errors as pymongo_errors

from core.decorators.plant_access import require_home_plant_write
from core.mongo_connection import get_db_connection_machine
from core.nav_module_settings import get_enabled_map, is_nav_admin
from core.utils import normalize_role_id
from core.views.mainviews import mongo_login_required, resolve_plant_code

LINE_COLLECTION = "PMS_line_master"
MACHINE_COLLECTION = "PMS_machine_info"


def _require_plant(request):
    """Return (resolved_plant_code, None) or (None, error JsonResponse)."""
    plant_code = (request.session.get("plant_code") or "").strip()
    if not plant_code:
        return None, JsonResponse(
            {
                "success": False,
                "error": "No plant selected. Select a plant on the Home screen.",
            },
            status=400,
        )
    resolved = resolve_plant_code(plant_code)
    if not resolved:
        return None, JsonResponse(
            {
                "success": False,
                "error": f"Unsupported plant code: {plant_code}",
            },
            status=400,
        )
    return resolved, None


def _plant_from_request(request):
    """Resolve plant code from request: body > session."""
    plant_code = ""
    if request.method == "POST":
        try:
            body = json.loads(request.body.decode("utf-8") or "{}")
            plant_code = str(body.get("plant_code") or "").strip()
        except (json.JSONDecodeError, AttributeError):
            plant_code = ""
    if not plant_code:
        plant_code = (request.session.get("plant_code") or "").strip()
    if not plant_code:
        return plant_code
    resolved = resolve_plant_code(plant_code)
    return resolved or plant_code


def _check_line_master_access(request):
    """Return None if the user may manage Line Master, else a denial response."""
    role_id = normalize_role_id(request.session.get("role_id"))
    if is_nav_admin(role_id):
        return None
    plant_code = resolve_plant_code(request.session.get("plant_code") or "")
    enabled = get_enabled_map(plant_code) if plant_code else {}
    if enabled.get("line_master", False):
        return None
    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or (
        request.content_type or ""
    ).startswith("application/json"):
        return JsonResponse(
            {"success": False, "error": "Not authorized to manage Line Master."},
            status=403,
        )
    django_messages.error(request, "Not authorized to manage Line Master.")
    return redirect("line_master")


def _normalize_line_name(name):
    return name.strip().lower()


def _ensure_line_indexes(col):
    """Best-effort unique index on normalized line names."""
    try:
        col.create_index(
            "line_name_norm",
            unique=True,
            name="uniq_line_name_norm",
            collation={"locale": "en", "strength": 2},
        )
    except Exception:
        pass


@mongo_login_required
def line_master_page(request):
    """Render the Line Master page."""
    denied = _check_line_master_access(request)
    if denied:
        return denied
    return render(request, "LineMaster/line_master.html")


@require_GET
@mongo_login_required
def line_master_list_api(request):
    """GET /api/line-master/ — list saved production lines."""
    plant_code, err = _require_plant(request)
    if err:
        return err
    try:
        db = get_db_connection_machine(plant_code)
        col = db[LINE_COLLECTION]
        docs = list(
            col.find(
                {},
                {
                    "_id": 1,
                    "line_name": 1,
                    "line_name_norm": 1,
                    "is_active": 1,
                    "created_at": 1,
                    "updated_at": 1,
                    "plant_code": 1,
                },
            ).sort("created_at", -1)
        )
        lines = []
        for doc in docs:
            lines.append(
                {
                    "id": str(doc["_id"]),
                    "line_name": doc.get("line_name", ""),
                    "line_name_norm": doc.get("line_name_norm", ""),
                    "is_active": bool(doc.get("is_active", True)),
                    "created_at": doc.get("created_at"),
                    "updated_at": doc.get("updated_at"),
                    "plant_code": doc.get("plant_code", ""),
                }
            )
        return JsonResponse({"success": True, "lines": lines})
    except Exception as exc:
        return JsonResponse(
            {"success": False, "error": f"Failed to load lines: {exc}"}, status=500
        )


def _validate_save_payload(payload):
    """Validate incoming line payload."""
    line_name = str(payload.get("line_name") or "").strip()
    if not line_name:
        return None, JsonResponse(
            {"success": False, "error": "Line name is required."}, status=400
        )
    return {
        "line_name": line_name,
        "line_name_norm": _normalize_line_name(line_name),
    }, None


@require_POST
@mongo_login_required
@require_home_plant_write
def line_master_save_api(request):
    """POST /api/line-master/save/ — save a production line name."""
    denied = _check_line_master_access(request)
    if denied:
        return denied
    plant_code = _plant_from_request(request)
    if not plant_code:
        return JsonResponse(
            {
                "success": False,
                "error": "No plant selected. Select a plant on the Home screen.",
            },
            status=400,
        )
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON."}, status=400)

    cleaned, err = _validate_save_payload(payload)
    if err:
        return err

    norm = cleaned["line_name_norm"]
    db = get_db_connection_machine(plant_code)
    _ensure_line_indexes(db[LINE_COLLECTION])

    # Duplicate check (case-insensitive)
    existing = db[LINE_COLLECTION].find_one(
        {"line_name_norm": norm, "plant_code": plant_code}
    )
    if existing:
        return JsonResponse(
            {
                "success": False,
                "error": f"A line named '{cleaned['line_name']}' already exists.",
            },
            status=409,
        )

    now = datetime.now(timezone.utc)
    employee = request.session.get("employee_code") or ""
    doc = {
        "plant_code": plant_code,
        "line_name": cleaned["line_name"],
        "line_name_norm": norm,
        "is_active": True,
        "created_by": employee,
        "updated_by": employee,
        "created_at": now,
        "updated_at": now,
    }
    result = db[LINE_COLLECTION].insert_one(doc)
    return JsonResponse(
        {
            "success": True,
            "line": {
                "id": str(result.inserted_id),
                "plant_code": plant_code,
                "line_name": cleaned["line_name"],
                "line_name_norm": norm,
                "is_active": True,
                "created_at": now,
                "updated_at": now,
            },
        },
        status=201,
    )


@require_POST
@mongo_login_required
@require_home_plant_write
def line_master_update_api(request, line_id):
    """POST /api/line-master/<line_id>/update/ — rename a production line."""
    denied = _check_line_master_access(request)
    if denied:
        return denied
    plant_code, err = _require_plant(request)
    if err:
        return err
    try:
        oid = ObjectId(line_id)
    except (InvalidId, Exception):
        return JsonResponse({"success": False, "error": "Invalid line id."}, status=400)
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON."}, status=400)

    cleaned, err = _validate_save_payload(payload)
    if err:
        return err

    db = get_db_connection_machine(plant_code)
    _ensure_line_indexes(db[LINE_COLLECTION])
    col = db[LINE_COLLECTION]

    existing = col.find_one({"_id": oid})
    if not existing:
        return JsonResponse({"success": False, "error": "Line not found."}, status=404)

    norm = cleaned["line_name_norm"]
    # Duplicate check (case-insensitive), excluding the record being updated.
    duplicate = col.find_one({"line_name_norm": norm, "_id": {"$ne": oid}})
    if duplicate:
        return JsonResponse(
            {
                "success": False,
                "error": f"A line named '{cleaned['line_name']}' already exists.",
            },
            status=409,
        )

    now = datetime.now(timezone.utc)
    employee = request.session.get("employee_code") or ""
    col.update_one(
        {"_id": oid},
        {
            "$set": {
                "line_name": cleaned["line_name"],
                "line_name_norm": norm,
                "updated_by": employee,
                "updated_at": now,
            }
        },
    )
    saved = col.find_one({"_id": oid})
    saved.pop("_id", None)  # Remove ObjectId — not JSON serializable by JsonResponse
    saved["id"] = str(oid)
    return JsonResponse({"success": True, "line": saved})


@require_POST
@mongo_login_required
@require_home_plant_write
def line_master_delete_api(request, line_id):
    """POST /api/line-master/<line_id>/delete/ — delete a line configuration."""
    denied = _check_line_master_access(request)
    if denied:
        return denied
    plant_code, err = _require_plant(request)
    if err:
        return err
    try:
        oid = ObjectId(line_id)
    except (InvalidId, Exception):
        return JsonResponse({"success": False, "error": "Invalid line id."}, status=400)

    db = get_db_connection_machine(plant_code)
    col = db[LINE_COLLECTION]

    existing = col.find_one({"_id": oid})
    if not existing:
        return JsonResponse({"success": False, "error": "Line not found."}, status=404)

    # A line is referenced by machines through the Machine line field,
    # so refuse to delete a line that is still assigned to a machine.
    line_name = existing.get("line_name") or ""
    if line_name:
        try:
            in_use = db[MACHINE_COLLECTION].count_documents({"line": line_name})
        except pymongo_errors.PyMongoError:
            in_use = 0
        if in_use:
            return JsonResponse(
                {
                    "success": False,
                    "error": (
                        f"'{line_name}' is assigned to {in_use} machine(s) "
                        "and cannot be deleted."
                    ),
                },
                status=409,
            )

    result = col.delete_one({"_id": oid})
    if result.deleted_count == 0:
        return JsonResponse({"success": False, "error": "Line not found."}, status=404)
    return JsonResponse({"success": True, "message": "Line deleted."})
