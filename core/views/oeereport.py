from django.shortcuts import redirect, render
from django.contrib import messages
from core.mongo_connection import get_db_connection_machine
from datetime import datetime, timedelta, time as dtime
from zoneinfo import ZoneInfo


def oeereport(request):
    """
    Renders the OEE Dashboard with filter options and report data.
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    machine_report = db["PMS_shiftwise_oee"]

    query = {}
    start_date = end_date = selected_machine = selected_shift = None

    # --- Detect date type in MongoDB (datetime or string) ---
    sample_record = machine_report.find_one()
    mongo_date = sample_record.get("created_at") if sample_record else None

    if request.method == "POST":
        # --- Filters applied ---
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")
        selected_machine = request.POST.get("machine")
        selected_shift = request.POST.get("shift")

        if start_date and end_date:
            try:
                IST = ZoneInfo("Asia/Kolkata")
                sd = datetime.strptime(start_date, "%Y-%m-%d").date()
                ed = datetime.strptime(end_date, "%Y-%m-%d").date()
                start_anchor = datetime.combine(sd, dtime(0, 0), tzinfo=IST)
                end_anchor = datetime.combine(ed, dtime(23, 59, 59, 999999), tzinfo=IST)
                # Shift rows keyed by business `date` (midnight IST), not only created_at
                query["date"] = {
                    "$gte": start_anchor,
                    "$lte": end_anchor,
                }
            except Exception as e:
                print("Date filter error:", e)

        if selected_machine:
            query["machine"] = selected_machine

        if selected_shift:
            query["shift"] = selected_shift

    else:
        # --- Default: yesterday + today business dates (Shift 2 night appears on prior date) ---
        IST = ZoneInfo("Asia/Kolkata")
        today_ist = datetime.now(IST).date()
        yesterday_ist = today_ist - timedelta(days=1)
        start_anchor = datetime.combine(yesterday_ist, dtime(0, 0), tzinfo=IST)
        end_anchor = datetime.combine(today_ist, dtime(23, 59, 59, 999999), tzinfo=IST)
        query["date"] = {"$gte": start_anchor, "$lte": end_anchor}
        start_date = yesterday_ist.strftime("%Y-%m-%d")
        end_date = today_ist.strftime("%Y-%m-%d")

    # --- Fetch OEE records ---
    records = list(machine_report.find(query))

    # Convert Mongo results into clean dicts
    oee_results = []
    for r in records:
        oee_results.append(
            {
                "machine": r.get("machine"),
                "availability": r.get("availability"),
                "performance": r.get("performance"),
                "quality": r.get("quality"),
                "overall_oee": r.get("overall_oee"),
                "downtime": r.get("downtime"),
                "total_count": r.get("total_parts"),
                "shift": r.get("shift"),
                "created_at": r.get("created_at"),
            }
        )

    # --- Get all machines & shifts for dropdowns ---
    all_machines = machine_report.distinct("machine")
    all_shifts = machine_report.distinct("shift")

    return render(
        request,
        "Report/oeereport.html",
        {
            "oee_results": oee_results,
            "all_machines": all_machines,
            "all_shifts": all_shifts,
            "selected_machine": selected_machine,
            "selected_shift": selected_shift,
            "start_date": start_date,
            "end_date": end_date,
        },
    )
