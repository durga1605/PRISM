"""WorkOrder module — MongoDB-backed CRUD with search, pagination, add/edit/delete.

Collection: workorders
Database: resolved via get_db_connection_machine(plant_code) (no hardcoded creds).
"""

from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from bson import ObjectId
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required

IST = ZoneInfo("Asia/Kolkata")
WO_COL = "workorders"
DEFAULT_PAGE_SIZE = 25

REQUIRED_FIELDS = (
    "workorder_title",
    "workorder_code",
    "part",
    "cavity",
    "quantity",
    "operation",
    "is_interlock",
    "is_secondary_operation",
)

INTEGER_FIELDS = ("cavity", "quantity")


def _now() -> datetime:
    return datetime.now(IST)


def _sanitize_text(value) -> str:
    return str(value or "").strip()


def _to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_bool(value):
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "on"):
        return True
    if text in ("false", "0", "no", "off", "", "none"):
        return False
    return bool(value)


def _doc_to_dict(doc: dict, include_meta: bool = False) -> dict:
    """Convert a MongoDB document to a JSON-safe dict.

    ObjectId is always converted to string. Internal MongoDB fields
    are never exposed unless explicitly requested.
    """
    out = {
        "id": str(doc["_id"]),
        "workorder_title": doc.get("workorder_title", ""),
        "workorder_code": doc.get("workorder_code", ""),
        "part": doc.get("part", ""),
        "cavity": doc.get("cavity", 0),
        "quantity": doc.get("quantity", 0),
        "operation": doc.get("operation", ""),
        "description": doc.get("description", ""),
        "workorder_color": doc.get("workorder_color", "#2196F3"),
        "is_interlock": bool(doc.get("is_interlock", False)),
        "is_secondary_operation": bool(doc.get("is_secondary_operation", False)),
    }
    if include_meta:
        out["created_at"] = doc.get("created_at")
        out["updated_at"] = doc.get("updated_at")
    return out


def _ensure_indexes(db) -> None:
    """Create collection indexes (idempotent)."""
    try:
        db[WO_COL].create_index("workorder_code", unique=True, name="wo_code_unique")
        db[WO_COL].create_index("workorder_title", name="wo_title_idx")
        db[WO_COL].create_index([("created_at", -1)], name="wo_created_desc")
    except Exception:
        pass


def _validate_workorder(data: dict) -> str | None:
    for field in REQUIRED_FIELDS:
        val = data.get(field)
        if val is None or str(val).strip() == "":
            return f"{field} is required."
    for field in INTEGER_FIELDS:
        if _to_int(data.get(field)) is None:
            return f"{field} must be an integer."
    return None


def _build_doc_from_request(request) -> dict:
    return {
        "workorder_title": _sanitize_text(request.POST.get("workorder_title")),
        "workorder_code": _sanitize_text(request.POST.get("workorder_code")),
        "part": _sanitize_text(request.POST.get("part")),
        "cavity": _to_int(request.POST.get("cavity")) or 0,
        "quantity": _to_int(request.POST.get("quantity")) or 0,
        "operation": _sanitize_text(request.POST.get("operation")),
        "description": _sanitize_text(request.POST.get("description")),
        "workorder_color": _sanitize_text(request.POST.get("workorder_color"))
        or "#2196F3",
        "is_interlock": _to_bool(request.POST.get("is_interlock")),
        "is_secondary_operation": _to_bool(request.POST.get("is_secondary_operation")),
    }


# ---------------------------------------------------------------------------
# Page views (render templates)
# ---------------------------------------------------------------------------


@mongo_login_required
def workorder_list_page(request):
    """Render the WorkOrder List page (UI unchanged — renders returned data)."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    return render(request, "pressmachine/workorder_list.html")


@mongo_login_required
def workorder_add_page(request):
    """Render the Add WorkOrder page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    return render(
        request,
        "pressmachine/workorder_form.html",
        {"mode": "add"},
    )


@mongo_login_required
def workorder_edit_page(request, workorder_id):
    """Render the Edit WorkOrder page (reuses the same form template)."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    if not ObjectId.is_valid(workorder_id):
        from django.contrib import messages

        messages.error(request, "Invalid work order ID.")
        return redirect("workorder_list")
    db = get_db_connection_machine(plant_code)
    _ensure_indexes(db)
    doc = db[WO_COL].find_one({"_id": ObjectId(workorder_id)})
    if not doc:
        from django.contrib import messages

        messages.error(request, "Work order not found.")
        return redirect("workorder_list")
    return render(
        request,
        "pressmachine/workorder_form.html",
        {"mode": "edit", "workorder": _doc_to_dict(doc, include_meta=True)},
    )


# ---------------------------------------------------------------------------
# API endpoints (JSON)
# ---------------------------------------------------------------------------


@mongo_login_required
@require_GET
def workorder_api_list(request):
    """GET WorkOrder list with MongoDB-side search + pagination."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"success": False, "error": "Session expired"}, status=401)

    search_title = _sanitize_text(request.GET.get("search_title"))
    search_code = _sanitize_text(request.GET.get("search_code"))
    page = max(1, _to_int(request.GET.get("page")) or 1)
    page_size = min(
        100,
        max(1, _to_int(request.GET.get("page_size")) or DEFAULT_PAGE_SIZE),
    )

    try:
        db = get_db_connection_machine(plant_code)
        _ensure_indexes(db)
        col = db[WO_COL]

        query: dict = {}
        if search_title:
            query["workorder_title"] = {
                "$regex": re.escape(search_title),
                "$options": "i",
            }
        if search_code:
            query["workorder_code"] = {
                "$regex": re.escape(search_code),
                "$options": "i",
            }

        skip = (page - 1) * page_size

        projection = {
            "_id": 1,
            "workorder_title": 1,
            "workorder_code": 1,
            "part": 1,
            "cavity": 1,
            "quantity": 1,
            "operation": 1,
            "workorder_color": 1,
            "is_interlock": 1,
            "is_secondary_operation": 1,
        }

        cursor = (
            col.find(query, projection)
            .sort("created_at", -1)
            .skip(skip)
            .limit(page_size)
        )
        docs = [_doc_to_dict(d) for d in cursor]

        total = col.count_documents(query)

        return JsonResponse(
            {
                "success": True,
                "data": docs,
                "pagination": {
                    "page": page,
                    "page_size": page_size,
                    "total": total,
                    "total_pages": (total + page_size - 1) // page_size,
                },
            }
        )
    except Exception as exc:
        return JsonResponse({"success": False, "error": str(exc)}, status=500)


@mongo_login_required
@require_GET
def workorder_api_detail(request, workorder_id):
    """GET a single WorkOrder by ID."""
    if not ObjectId.is_valid(workorder_id):
        return JsonResponse(
            {"success": False, "error": "Invalid work order ID"}, status=400
        )
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"success": False, "error": "Session expired"}, status=401)
    try:
        db = get_db_connection_machine(plant_code)
        _ensure_indexes(db)
        doc = db[WO_COL].find_one({"_id": ObjectId(workorder_id)})
        if not doc:
            return JsonResponse(
                {"success": False, "error": "Work order not found"}, status=404
            )
        return JsonResponse(
            {"success": True, "data": _doc_to_dict(doc, include_meta=True)}
        )
    except Exception as exc:
        return JsonResponse({"success": False, "error": str(exc)}, status=500)


@mongo_login_required
@require_http_methods(["POST"])
def workorder_api_create(request):
    """POST — create a new WorkOrder."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"success": False, "error": "Session expired"}, status=401)
    try:
        doc = _build_doc_from_request(request)
        error = _validate_workorder(doc)
        if error:
            return JsonResponse({"success": False, "error": error}, status=400)

        db = get_db_connection_machine(plant_code)
        _ensure_indexes(db)
        col = db[WO_COL]

        existing = col.find_one(
            {"workorder_code": doc["workorder_code"]},
            {"_id": 1},
        )
        if existing:
            return JsonResponse(
                {
                    "success": False,
                    "error": f"WorkOrder code '{doc['workorder_code']}' already exists.",
                },
                status=409,
            )

        now = _now()
        doc["created_at"] = now
        doc["updated_at"] = now

        result = col.insert_one(doc)
        return JsonResponse(
            {
                "success": True,
                "message": "Work order created successfully.",
                "id": str(result.inserted_id),
            }
        )
    except Exception as exc:
        return JsonResponse({"success": False, "error": str(exc)}, status=500)


@mongo_login_required
@require_http_methods(["POST"])
def workorder_api_update(request, workorder_id):
    """POST — update an existing WorkOrder (reuses form POST)."""
    if not ObjectId.is_valid(workorder_id):
        return JsonResponse(
            {"success": False, "error": "Invalid work order ID"}, status=400
        )
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"success": False, "error": "Session expired"}, status=401)
    try:
        doc = _build_doc_from_request(request)
        error = _validate_workorder(doc)
        if error:
            return JsonResponse({"success": False, "error": error}, status=400)

        db = get_db_connection_machine(plant_code)
        _ensure_indexes(db)
        col = db[WO_COL]

        existing = col.find_one(
            {
                "workorder_code": doc["workorder_code"],
                "_id": {"$ne": ObjectId(workorder_id)},
            },
            {"_id": 1},
        )
        if existing:
            return JsonResponse(
                {
                    "success": False,
                    "error": f"WorkOrder code '{doc['workorder_code']}' already exists.",
                },
                status=409,
            )

        doc["updated_at"] = _now()

        result = col.update_one(
            {"_id": ObjectId(workorder_id)},
            {"$set": doc},
        )
        if result.matched_count == 0:
            return JsonResponse(
                {"success": False, "error": "Work order not found"}, status=404
            )
        return JsonResponse(
            {
                "success": True,
                "message": "Work order updated successfully.",
            }
        )
    except Exception as exc:
        return JsonResponse({"success": False, "error": str(exc)}, status=500)


@mongo_login_required
@require_http_methods(["POST"])
def workorder_api_delete(request, workorder_id):
    """POST — delete a WorkOrder."""
    if not ObjectId.is_valid(workorder_id):
        return JsonResponse(
            {"success": False, "error": "Invalid work order ID"}, status=400
        )
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"success": False, "error": "Session expired"}, status=401)
    try:
        db = get_db_connection_machine(plant_code)
        _ensure_indexes(db)
        col = db[WO_COL]
        result = col.delete_one({"_id": ObjectId(workorder_id)})
        if result.deleted_count == 0:
            return JsonResponse(
                {"success": False, "error": "Work order not found"}, status=404
            )
        return JsonResponse(
            {"success": True, "message": "Work order deleted successfully."}
        )
    except Exception as exc:
        return JsonResponse({"success": False, "error": str(exc)}, status=500)
