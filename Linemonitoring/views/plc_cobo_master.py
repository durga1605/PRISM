"""PLC Cobo Master configuration."""

import json
from datetime import datetime, timezone

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from core.decorators.plant_access import require_home_plant_write
from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required, resolve_plant_code

LINE_COLLECTION = "PMS_line_master"
COBO_COLLECTION = "PMS_cobo_master"


def _plant_code_from_request(request):
    plant_code = (request.session.get("plant_code") or "").strip()
    if not plant_code:
        return ""
    return resolve_plant_code(plant_code) or ""


@mongo_login_required
def plc_cobo_master_page(request):
    return render(request, "plc_cobo_master.html")


@require_GET
@mongo_login_required
def plc_cobo_master_lines_api(request):
    plant_code = _plant_code_from_request(request)
    if not plant_code:
        return JsonResponse(
            {
                "success": False,
                "error": "No plant selected. Select a plant on the Home screen.",
            },
            status=400,
        )

    try:
        db = get_db_connection_machine(plant_code)
        docs = (
            db[LINE_COLLECTION]
            .find(
                {"plant_code": plant_code, "is_active": {"$ne": False}},
                {"_id": 0, "line_name": 1},
            )
            .sort("line_name", 1)
        )
        lines = sorted(
            {
                str(doc.get("line_name") or "").strip()
                for doc in docs
                if str(doc.get("line_name") or "").strip()
            },
            key=str.casefold,
        )
        return JsonResponse({"success": True, "lines": lines})
    except Exception as exc:
        return JsonResponse(
            {"success": False, "error": f"Failed to load lines: {exc}"},
            status=500,
        )


@require_GET
@mongo_login_required
def plc_cobo_master_list_api(request):
    plant_code = _plant_code_from_request(request)
    if not plant_code:
        return JsonResponse(
            {
                "success": False,
                "error": "No plant selected. Select a plant on the Home screen.",
            },
            status=400,
        )

    try:
        db = get_db_connection_machine(plant_code)
        docs = (
            db[COBO_COLLECTION]
            .find(
                {"plant_code": plant_code},
                {
                    "_id": 0,
                    "line_name": 1,
                    "plc_id": 1,
                    "plc_model": 1,
                    "plc_ip": 1,
                    "cobo_details": 1,
                },
            )
            .sort("_id", -1)
        )

        records = []
        for doc in docs:
            cobo_details = doc.get("cobo_details")
            if not isinstance(cobo_details, list):
                continue
            for cobo in cobo_details:
                if not isinstance(cobo, dict):
                    continue
                records.append(
                    {
                        "line_name": str(doc.get("line_name") or ""),
                        "plc_id": str(doc.get("plc_id") or ""),
                        "plc_model": str(doc.get("plc_model") or ""),
                        "plc_ip": str(doc.get("plc_ip") or ""),
                        "cobo_id": str(cobo.get("cobo_id") or ""),
                        "cobo_name": str(cobo.get("cobo_name") or ""),
                        "cobo_ip": str(cobo.get("cobo_ip") or ""),
                        "planned_cycle": cobo.get("planned_cycle"),
                        "status": str(cobo.get("status") or ""),
                        "machine_names": cobo.get("machine_names") or [],
                    }
                )
        response = JsonResponse({"success": True, "records": records})
        response["Cache-Control"] = "no-store"
        return response
    except Exception as exc:
        return JsonResponse(
            {"success": False, "error": f"Failed to load saved Cobo details: {exc}"},
            status=500,
        )


def _save_error(message, status=400):
    return JsonResponse({"success": False, "error": message}, status=status)


@require_POST
@mongo_login_required
@require_home_plant_write
def plc_cobo_master_save_api(request):
    plant_code = _plant_code_from_request(request)
    if not plant_code:
        return _save_error("No plant selected. Select a plant on the Home screen.")

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return _save_error("Invalid JSON.")

    line_name = str(payload.get("line_name") or "").strip()
    plc_id = str(payload.get("plc_id") or "").strip()
    plc_model = str(payload.get("plc_model") or "").strip()
    plc_ip = str(payload.get("plc_ip") or "").strip()
    cobo_details = payload.get("cobo_details")

    if not line_name:
        return _save_error("Line name is required.")
    if not plc_id:
        return _save_error("PLC ID is required.")
    if not plc_model:
        return _save_error("PLC Model is required.")
    if not plc_ip:
        return _save_error("PLC IP is required.")
    if not isinstance(cobo_details, list) or not cobo_details:
        return _save_error("Add at least one Cobo.")

    normalized_cobos = []
    for index, cobo in enumerate(cobo_details, start=1):
        if not isinstance(cobo, dict):
            return _save_error(f"Cobo row {index} is invalid.")

        cobo_id = str(cobo.get("cobo_id") or "").strip()
        cobo_name = str(cobo.get("cobo_name") or "").strip()
        cobo_ip = str(cobo.get("cobo_ip") or "").strip()
        planned_cycle = cobo.get("planned_cycle")
        status = str(cobo.get("status") or "").strip().lower()
        machine_names = cobo.get("machine_names")
        if not isinstance(machine_names, list):
            machine_names = []
        machine_names = sorted(
            {
                str(machine_name).strip()
                for machine_name in machine_names
                if str(machine_name).strip()
            },
            key=str.casefold,
        )

        if not cobo_id:
            return _save_error(f"Cobot ID is required for Cobo row {index}.")
        if not cobo_name:
            return _save_error(f"Cobo Name is required for Cobo row {index}.")
        if not cobo_ip:
            return _save_error(f"Cobo IP is required for Cobo row {index}.")
        if planned_cycle is None or planned_cycle == "":
            return _save_error(f"Planned Cobo Cycle is required for Cobo row {index}.")
        try:
            planned_cycle = float(planned_cycle)
        except (TypeError, ValueError):
            return _save_error(
                f"Planned Cobo Cycle must be a number for Cobo row {index}."
            )
        if planned_cycle < 0:
            return _save_error(
                f"Planned Cobo Cycle cannot be negative for Cobo row {index}."
            )
        if status not in ("active", "inactive"):
            status = "active"

        normalized_cobos.append(
            {
                "cobo_id": cobo_id,
                "cobo_name": cobo_name,
                "cobo_ip": cobo_ip,
                "planned_cycle": planned_cycle,
                "status": status,
                "machine_names": machine_names,
            }
        )

    db = get_db_connection_machine(plant_code)
    col = db[COBO_COLLECTION]
    try:
        col.create_index(
            [("plant_code", 1), ("line_name_norm", 1), ("plc_id_norm", 1)],
            unique=True,
            name="uniq_plant_line_plc",
        )
    except Exception:
        pass

    now = datetime.now(timezone.utc)
    employee = str(request.session.get("employee_code") or "").strip()
    line_name_norm = line_name.casefold()
    plc_id_norm = plc_id.casefold()

    try:
        result = col.update_one(
            {
                "plant_code": plant_code,
                "line_name_norm": line_name_norm,
                "plc_id_norm": plc_id_norm,
            },
            {
                "$set": {
                    "line_name": line_name,
                    "plc_id": plc_id,
                    "plc_model": plc_model,
                    "plc_ip": plc_ip,
                    "cobo_details": normalized_cobos,
                    "updated_by": employee,
                    "updated_at": now,
                },
                "$setOnInsert": {
                    "plant_code": plant_code,
                    "line_name_norm": line_name_norm,
                    "plc_id_norm": plc_id_norm,
                    "created_by": employee,
                    "created_at": now,
                },
            },
            upsert=True,
        )
    except Exception as exc:
        return _save_error(f"Failed to save Cobo configuration: {exc}", 500)

    return JsonResponse(
        {
            "success": True,
            "message": "Cobo configuration saved.",
            "modified": bool(result.modified_count),
        }
    )
