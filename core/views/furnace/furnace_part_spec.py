"""Furnace part master — CRUD for furnace_part_details collection."""

import json
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required, resolve_plant_code

IST = timezone(timedelta(hours=5, minutes=30))
COLLECTION_NAME = "furnace_part_details"


def _plant_code(request, payload=None):
    raw = ""
    if payload and hasattr(payload, "get"):
        raw = (payload.get("plant") or payload.get("plant_code") or "").strip()
    if not raw:
        raw = (
            request.GET.get("plant_code") or request.session.get("plant_code") or ""
        ).strip()
    return resolve_plant_code(raw)


def _request_payload(request):
    if request.content_type and "application/json" in (request.content_type or ""):
        try:
            return json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return {}
    return request.POST


def _collection(plant_code):
    db = get_db_connection_machine(plant_code)
    return db[COLLECTION_NAME]


def _format_dt(value):
    if not value:
        return "-"
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        else:
            dt = dt.astimezone(IST)
        return dt.strftime("%d-%m-%Y %I:%M %p")
    return str(value)


def _doc_to_row(doc):
    return {
        "id": str(doc.get("_id")),
        "part_no": doc.get("part_no") or "",
        "part_name": doc.get("part_name") or "",
        "remarks": doc.get("remarks") or "",
        "created_at": _format_dt(doc.get("created_at")),
        "updated_at": _format_dt(doc.get("updated_at")),
    }


@mongo_login_required
@require_GET
def furnace_part_spec_page(request):
    """Render furnace part master page."""
    plant_code = _plant_code(request)
    return render(
        request,
        "Furnace/furnace_part_spec.html",
        {"plant_code": plant_code},
    )


@mongo_login_required
@require_GET
def furnace_part_spec_list(request):
    """JSON list of parts from furnace_part_details."""
    plant_code = _plant_code(request)
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)

    search = (request.GET.get("search") or "").strip()
    query = {}
    if search:
        query["$or"] = [
            {"part_no": {"$regex": search, "$options": "i"}},
            {"part_name": {"$regex": search, "$options": "i"}},
        ]

    try:
        cursor = (
            _collection(plant_code)
            .find(query)
            .sort("part_no", 1)
            .limit(1000)
            .max_time_ms(10000)
        )
        rows = [_doc_to_row(doc) for doc in cursor]
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)

    return JsonResponse({"rows": rows, "total": len(rows)})


@mongo_login_required
@require_POST
def furnace_part_spec_save(request):
    """Create or update a part in furnace_part_details."""
    payload = _request_payload(request)
    plant_code = _plant_code(request, payload)
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)

    part_no = (payload.get("part_no") or "").strip()
    part_name = (payload.get("part_name") or "").strip()
    remarks = (payload.get("remarks") or "").strip()
    doc_id = (payload.get("id") or "").strip()

    if not part_no:
        return JsonResponse({"error": "Part No is required."}, status=400)

    collection = _collection(plant_code)
    now = datetime.now(IST)

    try:
        duplicate = collection.find_one(
            {"part_no": {"$regex": f"^{part_no}$", "$options": "i"}}
        )
        if duplicate and (not doc_id or str(duplicate.get("_id")) != doc_id):
            return JsonResponse(
                {"error": f"Part No '{part_no}' already exists."}, status=400
            )

        if doc_id:
            if not ObjectId.is_valid(doc_id):
                return JsonResponse({"error": "Invalid part id."}, status=400)
            result = collection.update_one(
                {"_id": ObjectId(doc_id)},
                {
                    "$set": {
                        "part_no": part_no,
                        "part_name": part_name,
                        "remarks": remarks,
                        "updated_at": now,
                        "updated_by": request.session.get("username") or "",
                    }
                },
            )
            if result.matched_count == 0:
                return JsonResponse({"error": "Part not found."}, status=404)
            message = "Part updated."
        else:
            collection.insert_one(
                {
                    "part_no": part_no,
                    "part_name": part_name,
                    "remarks": remarks,
                    "created_at": now,
                    "updated_at": now,
                    "created_by": request.session.get("username") or "",
                    "plant_code": plant_code,
                }
            )
            message = "Part saved."
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)

    return JsonResponse({"success": True, "message": message})


@mongo_login_required
@require_POST
def furnace_part_spec_delete(request):
    """Delete a part from furnace_part_details."""
    payload = _request_payload(request)
    plant_code = _plant_code(request, payload)
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)

    doc_id = (payload.get("id") or "").strip()
    if not doc_id or not ObjectId.is_valid(doc_id):
        return JsonResponse({"error": "Valid part id is required."}, status=400)

    try:
        result = _collection(plant_code).delete_one({"_id": ObjectId(doc_id)})
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)

    if result.deleted_count == 0:
        return JsonResponse({"error": "Part not found."}, status=404)

    return JsonResponse({"success": True, "message": "Part deleted."})
