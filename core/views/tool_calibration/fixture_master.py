"""Tool fixture master add/list/edit views."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from bson import ObjectId
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.contrib import messages
from django.core.files.storage import FileSystemStorage
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from core.decorators.plant_access import block_if_readonly_view
from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability


@block_if_readonly_view
def tool_fixture_master_add(request):
    """Tool Fixture Master Add."""
    plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    col = db["tool_fixture_master"]
    vendor_col = db["vendors_master"]

    if request.method == "POST":
        # =======================
        # TEXT FIELDS → UPPERCASE
        # =======================
        type_val = (request.POST.get("type") or "").strip().upper()
        tool_number = (request.POST.get("tool_number") or "").strip().upper()
        part_no = (request.POST.get("part_no") or "").strip().upper()
        process = (request.POST.get("process") or "").strip().upper()
        issued_to = (request.POST.get("issued_to") or "").strip().upper()

        vendor_name = (
            request.POST.get("vendor_name").strip().upper()
            if issued_to == "VENDOR" and request.POST.get("vendor_name")
            else None
        )

        # =======================
        # NUMBERS
        # =======================
        months = request.POST.get("calibration_months")
        qty = request.POST.get("calibration_qty")

        # =======================
        # DATES
        # =======================
        last_date = request.POST.get("last_calibration_date")
        purchase_date = request.POST.get("purchase_date")

        IST = ZoneInfo("Asia/Kolkata")

        try:
            last_date_obj = datetime.strptime(last_date, "%Y-%m-%d")
            purchase_date_obj = (
                datetime.strptime(purchase_date, "%Y-%m-%d") if purchase_date else None
            )
        except Exception:
            messages.error(request, "Invalid date format")
            return redirect("tool_fixture_master_add")

        next_date = (
            last_date_obj + relativedelta(months=int(months)) if months else None
        )

        # =======================
        # DUPLICATE CHECK
        # =======================
        if col.find_one({"tool_number": tool_number}):
            messages.error(request, "Tool number already exists.")
            return render(request, "ToolCalibration/addtool_master.html")

        # =======================
        # FILE UPLOAD
        # =======================
        fs = FileSystemStorage(
            location=f"{settings.MEDIA_ROOT}/tool_fixture",
            base_url=f"{settings.MEDIA_URL}tool_fixture/",
        )
        photo_path = None
        checklist_path = None

        if request.FILES.get("photo"):
            photo = request.FILES["photo"]
            photo_name = fs.save(photo.name, photo)
            photo_path = fs.url(photo_name)

        if request.FILES.get("checklist_file"):
            checklist = request.FILES["checklist_file"]
            checklist_name = fs.save(checklist.name, checklist)
            checklist_path = fs.url(checklist_name)

        # =======================
        # INSERT INTO MONGO
        # =======================
        col.insert_one(
            {
                "type": type_val,
                "tool_number": tool_number,
                "part_no": part_no,
                "process": process,
                "last_calibration_date": last_date_obj,
                "next_calibration_date": next_date,
                "purchase_date": purchase_date_obj,
                "calibration_months": int(months) if months else None,
                "calibration_qty": int(qty) if qty else None,
                "balance_qty": int(qty) if qty else 0,
                "photo": photo_path,
                "checklist_file": checklist_path,
                "created_at": datetime.now(IST),
                "issued_to": issued_to,  # INHOUSE / VENDOR
                "vendor_name": vendor_name,  # VENDOR NAME (UPPER)
            }
        )

        messages.success(request, "Tool / Fixture added successfully.")
        return HttpResponseRedirect(reverse("tool_fixture_master_add") + "?saved=1")

    vendors = list(vendor_col.find({}, {"_id": 0, "vendor_name": 1}))

    return render(
        request,
        "ToolCalibration/addtool_master.html",
        {
            "vendors": vendors,
            "process_list": db["process_master"].distinct("process_name"),
        },
    )


def tool_fixture_master_list(request):
    """Tool Fixture Master List."""
    plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    col = db["tool_fixture_master"]

    if request.GET.get("ajax") == "1":

        today = date.today()

        start_date_str = request.GET.get("start_date")
        end_date_str = request.GET.get("end_date")
        type_filter = request.GET.get("type")
        status_filter = request.GET.get("status")
        part_filter = request.GET.get("part")
        issued_filter = request.GET.get("issued")

        query = {}
        if type_filter:
            query["type"] = type_filter.upper()
        if start_date_str and end_date_str:
            try:
                # parse to datetimes so PyMongo can encode them (avoid date objects)
                start_dt = datetime.fromisoformat(start_date_str)
                end_dt = datetime.fromisoformat(end_date_str)
                # ensure full-day range
                start_dt = datetime.combine(start_dt.date(), datetime.min.time())
                end_dt = datetime.combine(end_dt.date(), datetime.max.time())
                query["next_calibration_date"] = {"$gte": start_dt, "$lte": end_dt}
            except ValueError:
                log_traceability(
                    request=None,
                    level=2,
                    message=(
                        "Invalid date format for start_date or end_date: "
                        f"{start_date_str}, {end_date_str}"
                    ),
                )
        if part_filter:
            query["part_no"] = {"$regex": part_filter, "$options": "i"}
        if issued_filter:
            query["issued_to"] = issued_filter.upper()

        data = list(col.find(query).sort("created_at", -1))
        for d in data:
            d["_id"] = str(d["_id"])
            # ---------------- DATE CONVERSION ----------------
            last_cal = d.get("last_calibration_date")
            next_cal = d.get("next_calibration_date")

            # Normalize date objects to datetime with IST timezone at midnight
            IST = ZoneInfo("Asia/Kolkata")
            if (
                last_cal
                and isinstance(last_cal, date)
                and not isinstance(last_cal, datetime)
            ):
                last_cal = datetime.combine(last_cal, datetime.min.time()).replace(
                    tzinfo=IST
                )
                d["last_calibration_date"] = last_cal
            if (
                next_cal
                and isinstance(next_cal, date)
                and not isinstance(next_cal, datetime)
            ):
                next_cal = datetime.combine(next_cal, datetime.min.time()).replace(
                    tzinfo=IST
                )
                d["next_calibration_date"] = next_cal

            if last_cal:
                d["last_calibration_date"] = last_cal.date().isoformat()

            if next_cal:
                d["next_calibration_date"] = next_cal.date().isoformat()

            # ---------------- BALANCE QTY ----------------
            calib_qty = d.get("calibration_qty") or 0
            used_qty = sum(e.get("qty", 0) for e in d.get("entries", []))
            balance_qty = calib_qty - used_qty
            d["balance_qty"] = balance_qty

            # ---------------- STATUS LOGIC ----------------
            status = "Scheduled"

            if next_cal and next_cal.date() < today:
                status = "Overdue"

            elif balance_qty <= 0:
                status = "Overdue"

            elif (
                next_cal and (next_cal.date() - today).days <= 7
            ) or balance_qty <= 50:
                status = "Due Soon"

            d["status"] = status

        if status_filter:
            data = [d for d in data if d.get("status") == status_filter]

        # Sort by next calibration date ascending for Overdue and Due Soon
        if status_filter in ["Overdue", "Due Soon"]:
            # Use or "" to handle cases where next_calibration_date might be None
            data.sort(key=lambda x: x.get("next_calibration_date") or "")

        return JsonResponse({"rows": data})

    distinct_parts = sorted(col.distinct("part_no"))
    return render(
        request, "ToolCalibration/tool_list.html", {"distinct_parts": distinct_parts}
    )


@block_if_readonly_view
def tool_fixture_master_edit(request, record_id):
    """Tool Fixture Master Edit."""
    plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    col = db["tool_fixture_master"]
    vendor_col = db["vendors_master"]

    tool = col.find_one({"_id": ObjectId(record_id)})
    if not tool:
        messages.error(request, "Tool not found")
        return redirect("tool_fixture_master_list")

    if request.method == "POST":
        # =======================
        # TEXT → UPPERCASE
        # =======================
        type_val = (request.POST.get("type") or "").strip().upper()
        tool_number = (request.POST.get("tool_number") or "").strip().upper()
        part_no = (request.POST.get("part_no") or "").strip().upper()
        process = (request.POST.get("process") or "").strip().upper()
        issued_to = (request.POST.get("issued_to") or "").strip().upper()

        vendor_name = (
            request.POST.get("vendor_name").strip().upper()
            if issued_to == "VENDOR" and request.POST.get("vendor_name")
            else None
        )

        # =======================
        # NUMBERS
        # =======================
        months = request.POST.get("calibration_months")
        qty = request.POST.get("calibration_qty")

        # =======================
        # DATES
        # =======================
        last_date = request.POST.get("last_calibration_date")
        purchase_date = request.POST.get("purchase_date")

        IST = ZoneInfo("Asia/Kolkata")

        try:
            last_date_obj = datetime.strptime(last_date, "%Y-%m-%d")
            purchase_date_obj = datetime.strptime(purchase_date, "%Y-%m-%d")

        except Exception:
            messages.error(request, "Invalid date format")
            return redirect("tool_fixture_master_edit", record_id=record_id)

        next_date = (
            last_date_obj + relativedelta(months=int(months)) if months else None
        )

        if col.find_one(
            {"tool_number": tool_number, "_id": {"$ne": ObjectId(record_id)}}
        ):
            messages.error(request, "Tool number already exists.")
            return redirect("tool_fixture_master_edit", record_id=record_id)

        # =======================
        # FILE UPLOAD (optional)
        # =======================
        fs = FileSystemStorage(
            location=f"{settings.MEDIA_ROOT}/tool_fixture",
            base_url=f"{settings.MEDIA_URL}tool_fixture/",
        )
        update_data = {
            "type": type_val,
            "tool_number": tool_number,
            "part_no": part_no,
            "process": process,
            "last_calibration_date": last_date_obj,
            "next_calibration_date": next_date,
            "purchase_date": purchase_date_obj,
            "calibration_months": int(months) if months else None,
            "calibration_qty": int(qty) if qty else None,
            "issued_to": issued_to,
            "vendor_name": vendor_name,
            "updated_at": datetime.now(IST),
        }

        # 🔒 Do NOT reset balance_qty on edit
        # balance_qty must change only via entry/calibration

        if request.FILES.get("photo"):
            photo = request.FILES["photo"]
            photo_name = fs.save(photo.name, photo)
            update_data["photo"] = fs.url(photo_name)

        if request.FILES.get("checklist_file"):
            checklist = request.FILES["checklist_file"]
            checklist_name = fs.save(checklist.name, checklist)
            update_data["checklist_file"] = fs.url(checklist_name)

        # =======================
        # UPDATE MONGO
        # =======================
        col.update_one(
            {"_id": ObjectId(record_id)},
            {"$set": update_data},
        )

        messages.success(request, "Tool / Fixture updated successfully.")
        return redirect("tool_fixture_master_list")

    vendors = list(vendor_col.find({}, {"_id": 0, "vendor_name": 1}))

    return render(
        request,
        "ToolCalibration/edit_toolmaster.html",
        {
            "tool": tool,
            "vendors": vendors,
            "process_list": db["process_master"].distinct("process_name"),
        },
    )
