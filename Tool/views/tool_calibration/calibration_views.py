"""Calibration list, history, and approval views."""

from datetime import datetime

from bson import ObjectId
from bson.errors import InvalidId
from django.http import JsonResponse
from django.shortcuts import render

from core.decorators.plant_access import block_if_readonly_view
from core.mongo_connection import get_db_connection_machine


def calibration_list_by_status(request, status):
    """Calibration List By Status."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["tool_calibration_history"]

    if request.GET.get("ajax"):
        rows = []
        for d in col.find({"status": status}).sort("calibration_date", -1):
            rows.append(
                {
                    "tool_number": d.get("tool_number"),
                    "calibration_date": d.get("calibration_date").strftime("%d-%m-%Y"),
                    "service_by": d.get("service_by"),
                    "issued_location": d.get("issued_location"),
                    "duration": d.get("duration_minutes"),
                    "approved_by": d.get("approved_by"),
                    "file": d.get("calibration_file"),
                }
            )

        return JsonResponse({"rows": rows})

    # choose template based on status
    template_map = {  # nosec B105
        "Pass": "ToolCalibration/pass_calibrations.html",
        "Service": "ToolCalibration/service_calibrations.html",
        "Rejection": "ToolCalibration/reject_calibrations.html",
    }

    return render(request, template_map[status])


def completed_calibration_list(request):
    """Delete Process."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["tool_calibration_history"]

    if request.GET.get("ajax"):
        # Get all non-rejected records to calculate status for each tool
        all_non_rejected = list(col.find({"status": {"$ne": "Rejection"}}))
        tool_status_map = {}
        for rec in all_non_rejected:
            t_num = rec.get("tool_number")
            if t_num not in tool_status_map:
                tool_status_map[t_num] = {"all_approved": True}
            if not rec.get("approved_by"):
                tool_status_map[t_num]["all_approved"] = False

        pipeline = [
            # ❌ Exclude rejected
            {"$match": {"status": {"$ne": "Rejection"}}},
            # Latest first
            {"$sort": {"calibration_date": -1, "created_at": -1}},
            # Group by tool, take latest
            {"$group": {"_id": "$tool_number", "doc": {"$first": "$$ROOT"}}},
            # Flatten
            {"$replaceRoot": {"newRoot": "$doc"}},
            # Sort final output
            {"$sort": {"calibration_date": -1}},
        ]

        rows = []
        for d in col.aggregate(pipeline):
            # Determine approval status from the map
            is_all_approved = tool_status_map.get(d.get("tool_number"), {}).get(
                "all_approved", True
            )
            approval_status = "Approved" if is_all_approved else "Pending"

            rows.append(
                {
                    "tool_number": d.get("tool_number"),
                    "calibration_date": d["calibration_date"].strftime("%d-%m-%Y"),
                    "service_by": d.get("service_by"),
                    "issued_location": d.get("issued_location"),
                    "duration": d.get("duration_minutes"),
                    "approved_by": d.get("approved_by"),
                    "file": d.get("calibration_file"),
                    "approval_status": approval_status,
                }
            )

        return JsonResponse({"rows": rows})

    return render(request, "ToolCalibration/completed_calibrations.html")


def calibration_history_by_tool(request, tool_number):
    """Calibration History By Tool."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["tool_calibration_history"]

    if request.GET.get("ajax"):
        rows = []
        # Get all non-rejected records for this tool to determine overall approval status
        all_records = list(
            col.find({"tool_number": tool_number, "status": {"$ne": "Rejection"}}).sort(
                "calibration_date", -1
            )
        )

        # Check if every record has an approved_by value
        all_approved = all(d.get("approved_by") for d in all_records)
        overall_approval_status = "Approved" if all_approved else "Pending"

        for d in all_records:
            rows.append(
                {
                    "id": str(d["_id"]),
                    "calibration_date": d["calibration_date"].strftime("%d-%m-%Y"),
                    "service_by": d.get("service_by"),
                    "issued_location": d.get("issued_location"),
                    "duration": d.get("duration_minutes"),
                    "status": d.get("status"),
                    "approved_by": d.get("approved_by"),
                    "file": d.get("calibration_file"),
                    "approval_status": overall_approval_status,
                }
            )

        return JsonResponse({"rows": rows})

    # ✅ ADD THIS

    return render(
        request,
        "ToolCalibration/view_all_calibrations.html",
        {
            "tool_number": tool_number,
        },
    )


@block_if_readonly_view
def approve_calibration(request):
    # Session-based auth
    """Approve Calibration."""
    approved_by = request.session.get("employee_name")
    if not approved_by:
        return JsonResponse(
            {"status": "error", "msg": "Session expired. Please login again."},
            status=401,
        )

    if request.method != "POST":
        return JsonResponse({"status": "error", "msg": "Invalid method"}, status=400)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"status": "error", "msg": "Plant not found"}, status=400)

    # ⭐ FIX IS HERE
    record_id = request.POST.get("id", "").strip()
    if not record_id:
        return JsonResponse({"status": "error", "msg": "ID missing"}, status=400)

    try:
        oid = ObjectId(record_id)
    except InvalidId:
        return JsonResponse(
            {"status": "error", "msg": f"Invalid ID received: {record_id}"}, status=400
        )

    db = get_db_connection_machine(plant_code)
    col = db["tool_calibration_history"]

    result = col.update_one(
        {"_id": oid},
        {"$set": {"approved_by": approved_by, "approved_at": datetime.now()}},
    )

    if result.matched_count == 0:
        return JsonResponse({"status": "error", "msg": "Record not found"}, status=404)

    return JsonResponse({"status": "success", "approved_by": approved_by})
