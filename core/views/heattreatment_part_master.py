"""Heat-treatment part master CRUD."""

import json
import logging
import math
import re
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required, resolve_plant_code

IST = timezone(timedelta(hours=5, minutes=30))
COLLECTION_NAME = "heat_treatment_part_master"
logger = logging.getLogger(__name__)


def _plant_code(request, payload=None):
    raw = ""
    if payload and hasattr(payload, "get"):
        raw = (payload.get("plant_code") or "").strip()
    if not raw:
        raw = (
            request.GET.get("plant_code") or request.session.get("plant_code") or ""
        ).strip()
    return resolve_plant_code(raw)


def _collection(plant_code):
    return get_db_connection_machine(plant_code)[COLLECTION_NAME]


def _request_payload(request):
    if request.content_type and "application/json" in request.content_type:
        try:
            payload = json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return None
    else:
        payload = request.POST
    return payload if hasattr(payload, "get") else None


def _format_number(value):
    if value is None or value == "":
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(number)) if number.is_integer() else f"{number:g}"


def _doc_to_row(doc):
    return {
        "id": str(doc.get("_id")),
        "part_no": doc.get("part_no") or "",
        "part_name": doc.get("part_name") or "",
        "part_weight": _format_number(doc.get("part_weight")),
        "jigging_rod_size": _format_number(doc.get("jigging_rod_size")),
    }


@mongo_login_required
@require_GET
def heattreatment_part_master_page(request):
    plant_code = _plant_code(request)
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)
    return render(
        request,
        "Heattreatment/heattreatment_part_master.html",
        {"plant_code": plant_code, "csrf_token": get_token(request)},
    )


@mongo_login_required
@require_GET
def heattreatment_part_master_list(request):
    plant_code = _plant_code(request)
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)

    search = (request.GET.get("search") or "").strip()
    query = {"plant_code": plant_code}
    if search:
        query["$or"] = [
            {"part_no": {"$regex": re.escape(search), "$options": "i"}},
            {"part_name": {"$regex": re.escape(search), "$options": "i"}},
        ]

    try:
        rows = [
            _doc_to_row(doc)
            for doc in (
                _collection(plant_code)
                .find(query)
                .sort("part_no", 1)
                .limit(1000)
                .max_time_ms(10000)
            )
        ]
    except Exception:
        logger.exception("Unable to load heat-treatment part master for %s", plant_code)
        return JsonResponse({"error": "Unable to load part master."}, status=500)
    return JsonResponse({"rows": rows, "total": len(rows)})


@mongo_login_required
@require_POST
def heattreatment_part_master_save(request):
    payload = _request_payload(request)
    if payload is None:
        return JsonResponse({"error": "Invalid request data."}, status=400)
    plant_code = _plant_code(request, payload)
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)

    part_no = (payload.get("part_no") or "").strip()
    part_name = (payload.get("part_name") or "").strip()
    doc_id = (payload.get("id") or "").strip()
    if not part_no:
        return JsonResponse({"error": "Part No is required."}, status=400)

    numeric_fields = {}
    for field, label in (
        ("part_weight", "Part weight"),
        ("jigging_rod_size", "Jigging rod size"),
    ):
        raw = (payload.get(field) or "").strip()
        if not raw:
            numeric_fields[field] = None
            continue
        try:
            number = float(raw)
        except ValueError:
            return JsonResponse({"error": f"{label} must be a number."}, status=400)
        if not math.isfinite(number) or number < 0:
            return JsonResponse(
                {"error": f"{label} must be finite and cannot be negative."},
                status=400,
            )
        numeric_fields[field] = number

    now = datetime.now(IST)
    duplicate_query = {
        "plant_code": plant_code,
        "part_no": {"$regex": f"^{re.escape(part_no)}$", "$options": "i"},
    }
    try:
        collection = _collection(plant_code)
        duplicate = collection.find_one(duplicate_query)
        if duplicate and (not doc_id or str(duplicate.get("_id")) != doc_id):
            return JsonResponse(
                {"error": f"Part No '{part_no}' already exists."}, status=400
            )

        fields = {
            "part_no": part_no,
            "part_name": part_name,
            **numeric_fields,
            "updated_at": now,
            "updated_by": request.session.get("username") or "",
            "plant_code": plant_code,
        }
        if doc_id:
            if not ObjectId.is_valid(doc_id):
                return JsonResponse({"error": "Invalid part id."}, status=400)
            result = collection.update_one(
                {"_id": ObjectId(doc_id), "plant_code": plant_code},
                {"$set": fields},
            )
            print(result)
            if not result.matched_count:
                return JsonResponse({"error": "Part not found."}, status=404)
            message = "Part updated."
        else:
            fields["created_at"] = now
            fields["created_by"] = request.session.get("username") or ""
            collection.insert_one(fields)
            message = "Part saved."
    except Exception:
        logger.exception("Unable to save heat-treatment part master for %s", plant_code)
        return JsonResponse({"error": "Unable to save part master."}, status=500)
    return JsonResponse({"success": True, "message": message})


@mongo_login_required
@require_POST
def heattreatment_part_master_delete(request):
    payload = _request_payload(request)
    if payload is None:
        return JsonResponse({"error": "Invalid request data."}, status=400)
    plant_code = _plant_code(request, payload)
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)

    doc_id = (payload.get("id") or "").strip()
    if not doc_id or not ObjectId.is_valid(doc_id):
        return JsonResponse({"error": "Valid part id is required."}, status=400)
    try:
        result = _collection(plant_code).delete_one(
            {"_id": ObjectId(doc_id), "plant_code": plant_code}
        )
    except Exception:
        logger.exception(
            "Unable to delete heat-treatment part master for %s", plant_code
        )
        return JsonResponse({"error": "Unable to delete part master."}, status=500)
    if not result.deleted_count:
        return JsonResponse({"error": "Part not found."}, status=404)
    return JsonResponse({"success": True, "message": "Part deleted."})
