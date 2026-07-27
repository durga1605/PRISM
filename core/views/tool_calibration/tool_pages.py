"""Tool entry, history, and calibration page views."""

import os
from datetime import datetime
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.contrib import messages
from django.core.files.storage import FileSystemStorage
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from core.decorators.plant_access import block_if_readonly_view
from core.mongo_connection import get_db_connection_machine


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
            return redirect("tool_entry_page")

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
