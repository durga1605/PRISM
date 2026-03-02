from django.shortcuts import redirect, render
from django.contrib import messages
from core.mongo_connection import get_db_connection_machine
from datetime import datetime, timedelta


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
                if isinstance(mongo_date, datetime):
                    # Mongo stores datetime
                    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
                    end_dt = (
                        datetime.strptime(end_date, "%Y-%m-%d")
                        + timedelta(days=1)
                        - timedelta(seconds=1)
                    )
                    query["created_at"] = {"$gte": start_dt, "$lte": end_dt}
                else:
                    # Mongo stores string
                    query["created_at"] = {"$gte": start_date, "$lte": end_date}
            except Exception as e:
                print("Date filter error:", e)

        if selected_machine:
            query["machine"] = selected_machine

        if selected_shift:
            query["shift"] = selected_shift

    else:
        # --- Default: show today's data ---
        today = datetime.now()
        if isinstance(mongo_date, datetime):
            start_dt = today.replace(hour=0, minute=0, second=0, microsecond=0)
            end_dt = today.replace(hour=23, minute=59, second=59, microsecond=999999)
            query["created_at"] = {"$gte": start_dt, "$lte": end_dt}
            # For UI default
            start_date = end_date = today.strftime("%Y-%m-%d")
        else:
            today_str = today.strftime("%Y-%m-%d")
            query["created_at"] = {"$eq": today_str}
            start_date = end_date = today_str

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
