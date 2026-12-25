"""Module for adding, listing machines and fetching SAP Workcenters."""

import logging
from datetime import datetime

from bson import ObjectId
from bson.errors import InvalidId
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.views.logs import PMS_logs
from core.views.mainviews import mongo_login_required

from ..Callbapi import call_bapi

logger = logging.getLogger(__name__)


@mongo_login_required
def add_machine(request):
    """Add Machine."""
    plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    machine_collection = db["PMS_machine_info"]
    plant_collection = db["sapplant"]
    cell_collection = db["PMS_cellmaster"]  # NEW

    plants = list(plant_collection.find({}))
    cells = list(cell_collection.find({}, {"cell_name": 1, "_id": 0}))  # NEW

    if request.method == "POST":
        serial_numbers = request.POST.getlist("serial_number[]")
        lines = request.POST.getlist("line[]")
        machine_names = request.POST.getlist("machine_name[]")
        machine_types = request.POST.getlist("machine_type[]")
        statuses = request.POST.getlist("status[]")
        installation_dates = request.POST.getlist("installation_date[]")
        last_maintenance_dates = request.POST.getlist("last_maintenance_date[]")
        cell_names = request.POST.getlist("cell_name[]")  # NEW
        ip_addresses = request.POST.getlist("ip_address[]")
        interlock_seconds = request.POST.getlist("interlock_seconds[]")
        if not serial_numbers:
            serial_numbers = [""] * len(machine_names)
        if not ip_addresses:
            ip_addresses = [""] * len(machine_names)
        if not interlock_seconds:
            interlock_seconds = [""] * len(machine_names)
        for (
            serial_number,
            line,
            machine_name,
            machine_type,
            status,
            installation_date,
            last_maintenance_date,
            cell_name,
            ip_address,
            interlock_seconds_value,
        ) in zip(
            serial_numbers,
            lines,
            machine_names,
            machine_types,
            statuses,
            installation_dates,
            last_maintenance_dates,
            cell_names,
            ip_addresses,
            interlock_seconds,
        ):

            serial_number = (serial_number or "").strip()
            line = (line or "").strip()
            ip_address = (ip_address or "").strip()
            interlock_seconds_value = (interlock_seconds_value or "").strip()

            # Validate duplicate Machine ID only when a serial number is provided.
            if serial_number and machine_collection.find_one(
                {"serial_number": serial_number}
            ):
                PMS_logs(
                    module="Master - Machine",
                    level="WARNING",
                    message=f"Duplicate machine ID attempted: '{serial_number}'",
                    request=request,
                    extra_data={
                        "serial_number": serial_number,
                        "machine_name": machine_name,
                    },
                )
                messages.error(request, f"Machine ID '{serial_number}' already exists!")
                continue
            try:
                interlock_seconds_value = (
                    int(interlock_seconds_value) if interlock_seconds_value else None
                )
                if interlock_seconds_value is not None and interlock_seconds_value < 0:
                    raise ValueError
            except ValueError:
                PMS_logs(
                    module="Master - Machine",
                    level="ERROR",
                    message=f"Invalid interlock seconds for machine '{machine_name or line}'",
                    request=request,
                )
                messages.error(
                    request,
                    f"Seconds (Interlock) must be a non-negative whole number for "
                    f"'{machine_name or line}'.",
                )
                continue
            try:
                machine_document = {
                    "serial_number": serial_number or None,
                    "line": line or None,
                    "machine_name": machine_name,
                    "machine_type": machine_type,
                    "status": status,
                    "installation_date": (
                        datetime.strptime(installation_date, "%Y-%m-%d")
                        if installation_date
                        else None
                    ),
                    "last_maintenance_date": (
                        datetime.strptime(last_maintenance_date, "%Y-%m-%d")
                        if last_maintenance_date
                        else None
                    ),
                    "cell_name": cell_name,  # NEW
                    "ip_address": ip_address,
                    "interlock_seconds": interlock_seconds_value,
                    "enabled": True,
                }
                machine_collection.insert_one(machine_document)
                PMS_logs(
                    module="Master - Machine",
                    level="INFO",
                    message=f"Machine '{machine_name}' added successfully",
                    request=request,
                    extra_data={
                        "serial_number": serial_number,
                        "line": line,
                        "machine_type": machine_type,
                    },
                )
            except Exception as exc:
                PMS_logs(
                    module="Master - Machine",
                    level="ERROR",
                    message=f"Error adding machine '{machine_name or line}': {exc}",
                    request=request,
                    extra_data={
                        "serial_number": serial_number,
                        "line": line,
                        "error": str(exc),
                    },
                )
                messages.error(
                    request, f"Error adding machine '{machine_name or line}': {exc}"
                )
                continue

        return redirect("machinelist")

    return render(request, "Machine/machine.html", {"plants": plants, "cells": cells})


@mongo_login_required
def Machinelist(request):
    """
    Retrieves all machines from the database and renders the machine list page.
    """
    plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    machine_collection = db["PMS_machine_info"]
    machines = list(machine_collection.find({}).sort("_id", -1))
    cells = sorted(
        {
            str(cell_name).strip()
            for cell_name in db["PMS_cellmaster"].distinct("cell_name")
            if cell_name is not None and str(cell_name).strip()
        }
    )
    for machine in machines:
        machine["id"] = str(machine.get("_id", ""))
        machine["enabled"] = _coerce_bool(machine.get("enabled", True))

    return render(
        request,
        "Machine/machinelist.html",
        {"machine": machines, "cells": cells},
    )


def _serial_match_values(serial_number):
    """Build serial values that may appear in Mongo (str / int / float)."""
    values = [serial_number]
    try:
        as_float = float(serial_number)
        values.append(as_float)
        if as_float.is_integer():
            values.append(int(as_float))
    except (ValueError, TypeError):
        pass
    return values


def _coerce_bool(value):
    """Normalize Mongo stored value to a real Python bool (missing -> True)."""
    if value is True:
        return True
    if value in (False,):
        return False
    return str(value).strip().lower() in ("true", "1", "yes", "on")


@mongo_login_required
def edit_machine_category(request):
    """Save category for a machine by _id or serial_number."""
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "POST only"}, status=405)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse(
            {"status": "error", "message": "Session expired"}, status=400
        )

    machine_oid = request.POST.get("machine_id", "").strip()
    serial_number = request.POST.get("serial_number", "").strip()
    category = request.POST.get("category", "").strip()

    VALID_CATEGORIES = {"fanuc", "mbd", "fanuc_focas", "manual"}
    if category not in VALID_CATEGORIES:
        return JsonResponse(
            {"status": "error", "message": "Invalid category"}, status=400
        )

    if not machine_oid and not serial_number:
        return JsonResponse(
            {"status": "error", "message": "Machine ID is missing"}, status=400
        )

    db = get_db_connection_machine(plant_code)
    machine_collection = db["PMS_machine_info"]
    result = None

    if machine_oid:
        try:
            result = machine_collection.update_one(
                {"_id": ObjectId(machine_oid)},
                {"$set": {"category": category}},
            )
        except InvalidId:
            result = None

    if (result is None or result.matched_count == 0) and serial_number:
        serial_values = _serial_match_values(serial_number)
        result = machine_collection.update_one(
            {
                "$or": [
                    {"serial_number": {"$in": serial_values}},
                    {"machine_id": {"$in": serial_values}},
                ]
            },
            {"$set": {"category": category}},
        )

    if result is None or result.matched_count == 0:
        PMS_logs(
            module="Master - Machine",
            level="WARNING",
            message=f"Machine not found for category update: {serial_number or machine_oid}",
            request=request,
        )
        return JsonResponse(
            {
                "status": "error",
                "message": f"Machine '{serial_number or machine_oid}' not found",
            },
            status=404,
        )

    return JsonResponse(
        {
            "status": "success",
            "message": "Category saved",
            "category": category,
        }
    )


@mongo_login_required
def update_machine_line(request):
    """Set the Machine ID (serial_number) of a machine to the selected line.

    The target machine is resolved by its unique identifier (``_id``, falling
    back to its current ``serial_number``) — never by the new line value.
    Machine ID stays unique, matching the rule enforced by ``add_machine``.
    """
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "POST only"}, status=405)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse(
            {"status": "error", "message": "Session expired"}, status=400
        )

    machine_oid = request.POST.get("machine_id", "").strip()
    serial_number = request.POST.get("serial_number", "").strip()
    line = request.POST.get("line", "").strip()

    if not machine_oid and not serial_number:
        return JsonResponse(
            {"status": "error", "message": "Machine ID is missing"}, status=400
        )
    db = get_db_connection_machine(plant_code)
    machine_collection = db["PMS_machine_info"]

    # Resolve the target machine using its own unique identifier.
    target = None
    if machine_oid:
        try:
            target = machine_collection.find_one(
                {"_id": ObjectId(machine_oid)}, {"_id": 1, "serial_number": 1}
            )
        except InvalidId:
            target = None
    if target is None and serial_number:
        serial_values = _serial_match_values(serial_number)
        target = machine_collection.find_one(
            {
                "$or": [
                    {"serial_number": {"$in": serial_values}},
                    {"machine_id": {"$in": serial_values}},
                ]
            },
            {"_id": 1, "serial_number": 1},
        )
    if target is None:
        PMS_logs(
            module="Master - Machine",
            level="WARNING",
            message=f"Machine not found for line update: {serial_number or machine_oid}",
            request=request,
        )
        return JsonResponse(
            {
                "status": "error",
                "message": f"Machine '{serial_number or machine_oid}' not found",
            },
            status=404,
        )

    # Validate the line against PMS_line_master (read-only).
    valid_lines = {
        str(doc.get("line_name") or "").strip()
        for doc in db["PMS_line_master"].find({}, {"line_name": 1, "_id": 0})
    }
    valid_lines.discard("")
    if line and line not in valid_lines:
        PMS_logs(
            module="Master - Machine",
            level="WARNING",
            message=f"Invalid line '{line}' for machine update",
            request=request,
            extra_data={"machine_id": target["_id"], "line": line},
        )
        return JsonResponse(
            {"status": "error", "message": f"Invalid line '{line}'"}, status=400
        )

    # Multiple machines may share the same line — no conflict check needed.
    # Only update the target machine's line field; its serial_number stays unique.
    result = machine_collection.update_one(
        {"_id": target["_id"]},
        {"$set": {"line": line}, "$unset": {"serial_number": ""}},
    )
    if result.matched_count == 0:
        PMS_logs(
            module="Master - Machine",
            level="ERROR",
            message=f"Machine not found during line update",
            request=request,
            extra_data={"machine_id": target["_id"], "line": line},
        )
        return JsonResponse(
            {"status": "error", "message": "Machine not found"}, status=404
        )

    PMS_logs(
        module="Master - Machine",
        level="INFO",
        message=f"Machine line updated to '{line}'",
        request=request,
        extra_data={"machine_id": str(target["_id"]), "line": line},
    )

    return JsonResponse(
        {
            "status": "success",
            "message": "Line saved",
            "line": line,
        }
    )


@mongo_login_required
def toggle_machine_status(request):
    """Toggle enabled status of a machine by _id or serial_number."""
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "POST only"}, status=405)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse(
            {"status": "error", "message": "Session expired"}, status=400
        )

    machine_oid = request.POST.get("machine_id", "").strip()
    serial_number = request.POST.get("serial_number", "").strip()
    enabled = request.POST.get("enabled", "false").strip().lower() == "true"

    if not machine_oid and not serial_number:
        return JsonResponse(
            {"status": "error", "message": "Machine ID is missing"}, status=400
        )

    db = get_db_connection_machine(plant_code)
    machine_collection = db["PMS_machine_info"]
    result = None

    if machine_oid:
        try:
            result = machine_collection.update_one(
                {"_id": ObjectId(machine_oid)},
                {"$set": {"enabled": enabled}},
            )
        except InvalidId:
            result = None

    if result is None or result.matched_count == 0:
        serial_values = _serial_match_values(serial_number)
        result = machine_collection.update_one(
            {
                "$or": [
                    {"serial_number": {"$in": serial_values}},
                    {"machine_id": {"$in": serial_values}},
                ]
            },
            {"$set": {"enabled": enabled}},
        )

    if result is None or result.matched_count == 0:
        PMS_logs(
            module="Master - Machine",
            level="WARNING",
            message=f"Machine not found for status toggle: {serial_number or machine_oid}",
            request=request,
        )
        return JsonResponse(
            {
                "status": "error",
                "message": f"Machine '{serial_number or machine_oid}' not found",
            },
            status=404,
        )

    PMS_logs(
        module="Master - Machine",
        level="INFO",
        message=f"Machine status toggled to {'enabled' if enabled else 'disabled'}",
        request=request,
        extra_data={
            "machine_id": machine_oid,
            "serial_number": serial_number,
            "enabled": enabled,
        },
    )

    return JsonResponse(
        {
            "status": "success",
            "message": "Status saved",
            "enabled": enabled,
        }
    )


@mongo_login_required
def edit_machine(request):
    """Save editable fields for a machine by its Mongo ID or serial number."""
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "POST only"}, status=405)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse(
            {"status": "error", "message": "Session expired"}, status=400
        )

    machine_oid = request.POST.get("machine_id", "").strip()
    serial_number = request.POST.get("serial_number", "").strip()
    if not machine_oid and not serial_number:
        return JsonResponse(
            {"status": "error", "message": "Machine ID is missing"}, status=400
        )

    updates = {}
    for field in ["machine_name", "machine_type", "status", "category"]:
        value = request.POST.get(field)
        if value is not None and value != "":
            updates[field] = value

    for field in ["installation_date", "last_maintenance_date"]:
        value = request.POST.get(field, "").strip()
        if value:
            try:
                updates[field] = datetime.strptime(value, "%Y-%m-%d")
            except ValueError:
                return JsonResponse(
                    {"status": "error", "message": f"Invalid date format for {field}"},
                    status=400,
                )

    if "ip_address" in request.POST:
        updates["ip_address"] = request.POST.get("ip_address", "").strip()

    if "cell_id" in request.POST:
        value = request.POST.get("cell_id", "").strip()
        updates["cell_id"] = value or None

    if "interlock_seconds" in request.POST:
        value = request.POST.get("interlock_seconds", "").strip()
        if value:
            try:
                interlock_value = int(value)
                if interlock_value < 0:
                    raise ValueError
            except ValueError:
                return JsonResponse(
                    {
                        "status": "error",
                        "message": "Seconds (Interlock) must be a non-negative whole number",
                    },
                    status=400,
                )
            updates["interlock_seconds"] = interlock_value
        else:
            updates["interlock_seconds"] = None

    if not updates:
        return JsonResponse(
            {"status": "error", "message": "No fields to update"}, status=400
        )

    db = get_db_connection_machine(plant_code)
    machine_collection = db["PMS_machine_info"]

    selector = None
    if machine_oid:
        try:
            selector = {"_id": ObjectId(machine_oid)}
        except InvalidId:
            selector = None
    if selector is None and serial_number:
        selector = {
            "$or": [
                {"serial_number": {"$in": _serial_match_values(serial_number)}},
                {"machine_id": {"$in": _serial_match_values(serial_number)}},
            ]
        }
    if selector is None:
        return JsonResponse(
            {"status": "error", "message": "Machine not found"}, status=404
        )

    if "cell_id" in updates:
        print(
            "Saving cell_id={!r} for machine_id={} serial_number={}".format(
                updates["cell_id"], machine_oid, serial_number
            )
        )

    result = machine_collection.update_one(selector, {"$set": updates})

    if "cell_id" in updates:
        logger.info(
            "Machine cell save: cell_id=%r machine_id=%s serial_number=%s "
            "matched=%s modified=%s",
            updates["cell_id"],
            machine_oid,
            serial_number,
            result.matched_count,
            result.modified_count,
        )

    if result.matched_count == 0:
        PMS_logs(
            module="Master - Machine",
            level="WARNING",
            message=f"Machine not found for update: {serial_number or machine_oid}",
            request=request,
        )
        return JsonResponse(
            {"status": "error", "message": "Machine not found"}, status=404
        )

    PMS_logs(
        module="Master - Machine",
        level="INFO",
        message=f"Machine updated successfully",
        request=request,
        extra_data={
            "machine_id": machine_oid,
            "serial_number": serial_number,
            "updated_fields": list(updates.keys()),
        },
    )

    return JsonResponse(
        {
            "status": "success",
            "message": "Machine updated",
            "ip_address": updates.get("ip_address"),
            "interlock_seconds": updates.get("interlock_seconds"),
        }
    )


@mongo_login_required
def get_sap_workcenters(request):
    """Get Sap Workcenters."""
    try:
        plant_code = request.session.get("plant_code")
        print("Session Plant Code:", plant_code)

        if not plant_code:
            return JsonResponse(
                {"status": "error", "message": "Plant not found in session"}, status=400
            )

        db = get_db_connection_machine(plant_code)
        plant_collection = db["sapplant"]
        plant_data = plant_collection.find_one({})

        if not plant_data:
            PMS_logs(
                module="Master - Machine",
                level="ERROR",
                message="sapplant not found for workcenter fetch",
                request=request,
            )
            return JsonResponse(
                {"status": "error", "message": "sapplant not found"}, status=404
            )

        sap_plant_code = plant_data.get("sap_plant_code")

        current_date = datetime.now().strftime("%Y%m%d")
        bapi_response = call_bapi("ZBAPI_WORKCTR_DISP", {"LV_DATE": current_date})
        if not isinstance(bapi_response, dict) or not bapi_response.get("status"):
            detail = (
                bapi_response.get("data")
                if isinstance(bapi_response, dict)
                else bapi_response
            )
            logger.error(
                "SAP workcenter BAPI failed for plant %s: %s",
                sap_plant_code,
                detail,
            )
            PMS_logs(
                module="Master - Machine",
                level="ERROR",
                message=f"SAP workcenter BAPI failed for plant {sap_plant_code}: {detail}",
                request=request,
                extra_data={"plant": sap_plant_code, "bapi_response": str(detail)},
            )
            return JsonResponse(
                {
                    "status": "error",
                    "message": "SAP workcenters could not be fetched. "
                    "Check the SAP function module and connection.",
                },
                status=502,
            )

        process_data = []
        if isinstance(bapi_response, dict):
            if "data" in bapi_response:
                data_content = bapi_response["data"]
                if isinstance(data_content, list):
                    process_data = data_content
                elif isinstance(data_content, dict):
                    if "WORKCENTERS" in data_content:
                        process_data = data_content["WORKCENTERS"]
                    else:
                        for value in data_content.values():
                            if isinstance(value, list):
                                process_data.extend(value)
            else:
                for _key, value in bapi_response.items():
                    if isinstance(value, list):
                        process_data = value
                        break

        workcenters = []

        if isinstance(process_data, list):
            for item in process_data:
                if isinstance(item, dict):
                    if str(item.get("WERKS")) == str(sap_plant_code):
                        arbpl = item.get("ARBPL", "").strip()
                        if arbpl:
                            workcenters.append(
                                {
                                    "machine_id": arbpl,
                                    "machine_name": item.get("KTEXT", "").strip(),
                                    "machine_type": item.get("KTSCH", "").strip(),
                                    "description": item.get("TXT", ""),
                                    "plant": item.get("WERKS", ""),
                                }
                            )

        workcenters.sort(key=lambda x: x["machine_id"])

        return JsonResponse(
            {
                "status": "success",
                "message": "Workcenters fetched successfully",
                "workcenters": workcenters,
            }
        )

    except Exception as e:
        PMS_logs(
            module="Master - Machine",
            level="ERROR",
            message=f"Failed to fetch SAP workcenters: {str(e)}",
            request=request,
            extra_data={"error": str(e)},
        )
        return JsonResponse(
            {
                "status": "error",
                "message": f"Failed to fetch SAP workcenters: {str(e)}",
            },
            status=500,
        )
