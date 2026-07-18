"""Package/module `core.views.tool_calibration`."""
# pylint: disable=too-many-lines

import json
import os
from calendar import month_abbr
from collections import defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo

from bson import ObjectId
from bson.errors import InvalidId
from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.contrib import messages
from django.core.files.storage import FileSystemStorage
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from core.decorators.plant_access import (
    block_if_readonly_view,
    require_home_plant_write,
)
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
def tool_entry_page(request, tool_number):
    """Tool Entry Page."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["tool_fixture_master"]

    # ---------- SAVE ----------
    if request.method == "POST":

        qty = int(request.POST.get("production_qty"))
        production_date = request.POST.get("production_date")

        tool = col.find_one({"tool_number": tool_number})

        current_balance = tool.get("balance_qty", tool.get("calibration_qty", 0))

        # ❌ Safety check
        if qty > current_balance:
            messages.error(
                request, f"Production qty exceeds balance ({current_balance})"
            )
            return redirect(request.path)

        entry = {
            "qty": qty,
            "date": datetime.strptime(production_date, "%Y-%m-%d"),
            "created_at": datetime.utcnow(),
        }

        # 1️⃣ Push entry
        col.update_one({"tool_number": tool_number}, {"$push": {"entries": entry}})

        # 2️⃣ Update balance
        new_balance = current_balance - qty

        col.update_one(
            {"tool_number": tool_number}, {"$set": {"balance_qty": new_balance}}
        )

        return HttpResponseRedirect(
            reverse("tool_entry_page", args=[tool_number]) + "?saved=1"
        )

    # ---------- LOAD PAGE ----------
    tool = col.find_one({"tool_number": tool_number}, {"_id": 0})

    return render(request, "ToolCalibration/Add_tooldaily_entry.html", {"tool": tool})


def tool_history_page(request, tool_number):
    """Tool History Page."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["tool_fixture_master"]

    tool = col.find_one({"tool_number": tool_number})

    # ---------- AJAX FOR TABULATOR ----------
    if request.GET.get("ajax") == "1":
        mode = (request.GET.get("mode") or "production").strip().lower()

        if mode == "calibration":
            calib_col = db["tool_calibration_history"]
            rows = []
            for d in calib_col.find({"tool_number": tool_number}).sort(
                "calibration_date", -1
            ):
                calibration_date = d.get("calibration_date")
                rows.append(
                    {
                        "tool_number": tool_number,
                        "calibration_date": (
                            calibration_date.strftime("%Y-%m-%d")
                            if isinstance(calibration_date, datetime)
                            else "-"
                        ),
                        "service_by": d.get("service_by", "-"),
                        "issued_location": d.get("issued_location", "-"),
                        "status": d.get("status", "-"),
                        "duration_minutes": d.get("duration_minutes", 0),
                        "approved_by": d.get("approved_by", "-"),
                        "created_at": str(d.get("created_at", ""))[:19],
                    }
                )
            return JsonResponse({"rows": rows})

        rows = []
        for h in tool.get("entries", []):
            entry_date = h.get("date")
            rows.append(
                {
                    "tool_number": tool_number,
                    "qty": h.get("qty"),
                    "date": (
                        entry_date.strftime("%Y-%m-%d")
                        if isinstance(entry_date, datetime)
                        else "-"
                    ),
                    "created_at": str(h.get("created_at", ""))[:19],
                }
            )
        return JsonResponse({"rows": rows})

    # ---------- PAGE LOAD ----------
    return render(
        request,
        "ToolCalibration/tool_history.html",
        {"tool_number": tool_number},
    )


@block_if_readonly_view
def tool_calibration_page(request, tool_number):
    """Tool Calibration Page."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    tool_col = db["tool_fixture_master"]
    calib_col = db["tool_calibration_history"]

    tool = tool_col.find_one({"tool_number": tool_number})

    if request.method == "POST":

        start = datetime.fromisoformat(request.POST["service_start"])
        end = datetime.fromisoformat(request.POST["service_end"])
        duration = int((end - start).total_seconds() / 60)

        fs = FileSystemStorage(
            location=os.path.join(settings.MEDIA_ROOT, "calibration_files"),
            base_url=settings.MEDIA_URL + "calibration_files/",
        )

        file = request.FILES["calibration_file"]
        filename = fs.save(file.name, file)
        file_url = fs.url(filename)

        IST = ZoneInfo("Asia/Kolkata")
        calibration_date = datetime.strptime(
            request.POST["calibration_date"], "%Y-%m-%d"
        )
        status = request.POST["status"]

        calib_col.insert_one(
            {
                "tool_number": tool_number,
                "service_by": request.POST["service_by"],
                "issued_location": request.POST["issued_location"],
                "calibration_date": calibration_date,
                "breakdown_no": request.POST.get("breakdown_no"),
                "breakdown_date": (
                    datetime.strptime(request.POST["breakdown_date"], "%Y-%m-%d")
                    if request.POST.get("breakdown_date")
                    else None
                ),
                "status": status,
                "comments": request.POST.get("comments"),
                "remarks": request.POST.get("remarks"),
                "service_start": start,
                "service_end": end,
                "duration_minutes": duration,
                "calibration_file": file_url,
                "created_at": datetime.utcnow(),
            }
        )

        # Sync tool_fixture_master so list/dashboard reflect this calibration.
        # Rejection means tool is faulty; keep existing dates so it stays overdue.
        if status != "Rejection" and tool:
            months = tool.get("calibration_months") or 0
            next_cal_date = (
                calibration_date + relativedelta(months=int(months)) if months else None
            )

            update_fields = {
                "last_calibration_date": calibration_date,
                "next_calibration_date": next_cal_date,
                "updated_at": datetime.now(IST),
            }

            # A new successful calibration resets usage/balance for the tool.
            if tool.get("calibration_qty"):
                update_fields["balance_qty"] = int(tool["calibration_qty"])
            tool_col.update_one({"tool_number": tool_number}, {"$set": update_fields})

        return redirect(
            reverse("tool_calibration_page", args=[tool_number]) + "?saved=1"
        )

    return render(
        request,
        "ToolCalibration/calibrate_tool.html",
        {
            "tool": tool,
            "service_by_list": db["service_master"].distinct("service_name"),
            "comments_master": db["comments_master"].distinct("comment"),
        },
    )


@require_home_plant_write
def service_master(request):
    """Service Master."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["service_master"]

    # ✅ HANDLE JSON POST
    if request.method == "POST" and request.content_type == "application/json":
        data = json.loads(request.body)
        services = data.get("services", [])

        docs = []
        for s in services:
            name = s.get("service_name", "").strip().upper()
            if name:  # 🔥 PREVENT EMPTY
                docs.append({"service_name": name, "created_at": datetime.utcnow()})

        if docs:
            col.insert_many(docs)

        return JsonResponse({"status": "success"})

    # AJAX request for Tabulator
    if request.GET.get("ajax"):
        data = []
        for i, s in enumerate(col.find()):
            data.append(
                {"id": str(s["_id"]), "sno": i + 1, "service_name": s["service_name"]}
            )
        return JsonResponse({"rows": data})

    return render(request, "ToolCalibration/serviceby_master.html")


@require_home_plant_write
def comments_master(request):
    """Comments Master."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["comments_master"]

    # ================= AJAX LIST =================
    if request.GET.get("ajax"):
        rows = []
        for c in col.find().sort("_id", -1):
            rows.append({"id": str(c["_id"]), "comment": c["comment"]})
        return JsonResponse({"rows": rows})

    # ================= BULK SAVE (JSON) =================
    if request.method == "POST" and request.content_type == "application/json":
        data = json.loads(request.body)
        comments = data.get("comments", [])

        docs = []
        for c in comments:
            val = c.get("comment", "").strip().upper()
            if val:  # 🔥 PREVENT EMPTY
                docs.append({"comment": val, "created_at": datetime.utcnow()})

        if docs:
            col.insert_many(docs)

        return JsonResponse({"status": "success"})

    return render(request, "ToolCalibration/comment_master.html")


@block_if_readonly_view
def update_service(request):
    """Update Service."""
    if request.method == "POST":
        plant_code = request.session.get("plant_code")
        db = get_db_connection_machine(plant_code)
        col = db["service_master"]

        service_id = request.POST.get("id")
        service_name = request.POST.get("service_name")

        col.update_one(
            {"_id": ObjectId(service_id)}, {"$set": {"service_name": service_name}}
        )

        return JsonResponse({"status": "success"})

    return JsonResponse({"status": "error", "msg": "Method not allowed"}, status=405)


@block_if_readonly_view
def delete_service(request):
    """Delete Service."""
    if request.method == "POST":
        plant_code = request.session.get("plant_code")
        db = get_db_connection_machine(plant_code)
        col = db["service_master"]

        service_id = request.POST.get("id")

        col.delete_one({"_id": ObjectId(service_id)})

        return JsonResponse({"status": "deleted"})

    return JsonResponse({"status": "error", "msg": "Method not allowed"}, status=405)


@block_if_readonly_view
def update_comment(request):
    """Update Comment."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["comments_master"]

    if request.method == "POST":
        _id = request.POST.get("id")
        comment = request.POST.get("comment")

        col.update_one({"_id": ObjectId(_id)}, {"$set": {"comment": comment}})

        return JsonResponse({"status": "updated"})

    return JsonResponse({"status": "error", "msg": "Method not allowed"}, status=405)


@block_if_readonly_view
def delete_comment(request):
    """Delete Comment."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["comments_master"]

    if request.method == "POST":
        _id = request.POST.get("id")
        col.delete_one({"_id": ObjectId(_id)})

        return JsonResponse({"status": "deleted"})

    return JsonResponse({"status": "error", "msg": "Method not allowed"}, status=405)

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


@require_home_plant_write
def vendor_master(request):
    """Vendor Master."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["vendors_master"]

    # ---------- AJAX LIST ----------
    if request.GET.get("ajax"):
        rows = []
        for v in col.find().sort("created_at", -1):
            rows.append(
                {
                    "id": str(v["_id"]),
                    "vendor_name": v["vendor_name"],
                }
            )
        return JsonResponse({"rows": rows})

    # ---------- SAVE MULTIPLE ----------
    if request.method == "POST":
        payload = json.loads(request.body)
        vendors = payload.get("vendors", [])

        docs = []
        for v in vendors:
            name = v.get("vendor_name", "").strip().upper()
            if name:  # ❌ skip empty
                docs.append(
                    {
                        "vendor_name": name,
                        "created_at": datetime.utcnow(),
                    }
                )

        if docs:
            col.insert_many(docs)

        return JsonResponse({"status": "success"})

    return render(request, "ToolCalibration/vendor_master.html")


@block_if_readonly_view
def update_vendor(request):
    """Update Vendor."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["vendors_master"]

    col.update_one(
        {"_id": ObjectId(request.POST["id"])},
        {"$set": {"vendor_name": request.POST["vendor_name"]}},
    )
    return JsonResponse({"status": "updated"})


@block_if_readonly_view
def delete_vendor(request):
    """Update Vendor."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["vendors_master"]

    col.delete_one({"_id": ObjectId(request.POST["id"])})
    return JsonResponse({"status": "deleted"})


@require_home_plant_write
def process_master(request):
    """Delete Vendor."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["process_master"]

    # ---------- AJAX LIST ----------
    if request.GET.get("ajax"):
        rows = []
        for p in col.find().sort("created_at", -1):
            rows.append(
                {
                    "id": str(p["_id"]),
                    "process_name": p["process_name"],  # already uppercase in DB
                }
            )
        return JsonResponse({"rows": rows})

    # ---------- SAVE MULTIPLE ----------
    if request.method == "POST":
        payload = json.loads(request.body)
        processes = payload.get("processes", [])

        docs = []
        for p in processes:
            name = p.get("process_name", "").strip().upper()  # 🔥 FORCE UPPERCASE
            if name:  # ❌ skip empty
                docs.append(
                    {
                        "process_name": name,
                        "created_at": datetime.utcnow(),
                    }
                )

        if docs:
            col.insert_many(docs)

        return JsonResponse({"status": "success"})

    return render(request, "ToolCalibration/process_master.html")


@block_if_readonly_view
def update_process(request):
    """Update Process."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["process_master"]

    process_id = request.POST.get("id")
    name = request.POST.get("process_name", "").strip().upper()

    if name:
        col.update_one({"_id": ObjectId(process_id)}, {"$set": {"process_name": name}})

    return JsonResponse({"status": "success"})


@block_if_readonly_view
def delete_process(request):
    """Delete Process."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["process_master"]

    col.delete_one({"_id": ObjectId(request.POST["id"])})
    return JsonResponse({"status": "deleted"})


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


def tool_dashboard(request):
    """Tool Dashboard."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    tool_col = db["tool_fixture_master"]
    calib_col = db["tool_calibration_history"]

    today = date.today()
    IST = ZoneInfo("Asia/Kolkata")

    tools = list(tool_col.find())

    # ================= TOOL AND FIXTURE COUNTS =================
    tool_count = sum(1 for t in tools if t.get("type", "").upper() == "TOOL")
    fixture_count = sum(1 for t in tools if t.get("type", "").upper() == "FIXTURE")

    # ================= VENDOR/INHOUSE COUNTS =================
    vendor_tools = sum(
        1
        for t in tools
        if t.get("issued_to") == "VENDOR" and t.get("type", "").upper() == "TOOL"
    )
    inhouse_tools = sum(
        1
        for t in tools
        if t.get("issued_to") == "INHOUSE" and t.get("type", "").upper() == "TOOL"
    )
    vendor_fixtures = sum(
        1
        for t in tools
        if t.get("issued_to") == "VENDOR" and t.get("type", "").upper() == "FIXTURE"
    )
    inhouse_fixtures = sum(
        1
        for t in tools
        if t.get("issued_to") == "INHOUSE" and t.get("type", "").upper() == "FIXTURE"
    )

    # ================= TITLE CARDS =================
    total = len(tools)
    due_soon = 0
    overdue = 0
    scheduled = 0

    for t in tools:
        next_cal = t.get("next_calibration_date")
        # Normalize date objects to datetime with IST timezone at midnight
        if (
            next_cal
            and isinstance(next_cal, date)
            and not isinstance(next_cal, datetime)
        ):
            next_cal = datetime.combine(next_cal, datetime.min.time()).replace(
                tzinfo=IST
            )
        balance = t.get("balance_qty", t.get("calibration_qty", 0))

        if next_cal:
            next_date = next_cal.date()

            if next_date < today or balance <= 0:
                overdue += 1

            elif (next_date - today).days <= 7 or balance <= 50:
                due_soon += 1

            else:
                scheduled += 1
        else:
            scheduled += 1

    completed = calib_col.count_documents({"status": {"$ne": "Rejection"}})
    approved = calib_col.count_documents({"approved_by": {"$exists": True}})
    service = calib_col.count_documents({"status": "Service"})
    rejection = calib_col.count_documents({"status": "Rejection"})

    # ================= 2026 PLAN =================
    year_plan = defaultdict(int)
    for t in tools:
        next_cal = t.get("next_calibration_date")
        if next_cal and next_cal.year == 2026:
            year_plan[next_cal.month] += 1

    year_plan_data = [year_plan.get(i, 0) for i in range(1, 13)]

    # ================= CURRENT MONTH =================
    current_year = today.year
    current_month = today.month

    current_due = 0
    current_over = 0
    current_sched = 0

    for t in tools:
        next_cal = t.get("next_calibration_date")
        # Normalize date objects to datetime with IST timezone at midnight
        if (
            next_cal
            and isinstance(next_cal, date)
            and not isinstance(next_cal, datetime)
        ):
            next_cal = datetime.combine(next_cal, datetime.min.time()).replace(
                tzinfo=IST
            )
        if (
            next_cal
            and next_cal.year == current_year
            and next_cal.month == current_month
        ):
            if next_cal.date() < today:
                current_over += 1
            elif (next_cal.date() - today).days <= 7:
                current_due += 1
            else:
                current_sched += 1

    current_completed = calib_col.count_documents(
        {
            "calibration_date": {
                "$gte": datetime(current_year, current_month, 1),
                "$lt": datetime(current_year, current_month, 28)
                + relativedelta(days=4),
            }
        }
    )

    current_approved = calib_col.count_documents(
        {"approved_at": {"$gte": datetime(current_year, current_month, 1)}}
    )

    current_chart_data = [
        {"name": "Due Soon", "y": current_due},
        {"name": "Over Due", "y": current_over},
        {"name": "Scheduled", "y": current_sched},
        {"name": "Completed", "y": current_completed},
        {"name": "Approved", "y": current_approved},
    ]

    # ================= LAST 12 MONTHS =================
    last_12_labels = []
    scheduled_data = []
    completed_data = []

    for i in range(11, -1, -1):
        d = today - relativedelta(months=i)
        month = d.month
        year = d.year

        label = f"{month_abbr[month]}{str(year)[-2:]}"
        last_12_labels.append(label)

        sch_count = sum(
            1
            for t in tools
            if t.get("next_calibration_date")
            and t["next_calibration_date"].month == month
            and t["next_calibration_date"].year == year
        )

        comp_count = calib_col.count_documents(
            {
                "calibration_date": {
                    "$gte": datetime(year, month, 1),
                    "$lt": datetime(year, month, 28) + relativedelta(days=4),
                }
            }
        )

        scheduled_data.append(sch_count)
        completed_data.append(comp_count)

    context = {
        "total": total,
        "due_soon": due_soon,
        "overdue": overdue,
        "scheduled": scheduled,
        "completed": completed,
        "approved": approved,
        "service": service,
        "rejection": rejection,
        "month_labels": json.dumps(last_12_labels),
        "scheduled_data": json.dumps(scheduled_data),
        "completed_data": json.dumps(completed_data),
        "current_chart_data": json.dumps(current_chart_data),
        "year_plan_data": json.dumps(year_plan_data),
        # Also pass individual current month values for direct use
        "current_due": current_due,
        "current_over": current_over,
        "current_sched": current_sched,
        "current_completed": current_completed,
        "current_approved": current_approved,
        "tool_count": tool_count,
        "fixture_count": fixture_count,
        "vendor_tools": vendor_tools,
        "inhouse_tools": inhouse_tools,
        "vendor_fixtures": vendor_fixtures,
        "inhouse_fixtures": inhouse_fixtures,
    }

    return render(request, "ToolCalibration/tool_calib_dashboard.html", context)
