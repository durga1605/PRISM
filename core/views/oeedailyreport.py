from django.shortcuts import redirect, render
from django.contrib import messages
from core.mongo_connection import get_db_connection_machine
from datetime import datetime, timedelta
from django.http import JsonResponse


def oeedailyreport(request):
    """
    Renders the OEE Dashboard with filter options and report data.
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    machine_report = db["daily_oee_report"]

    query = {}
    start_date = end_date = selected_machine = selected_shift = None

    # --- Detect date type in MongoDB (datetime or string) ---
    sample_record = machine_report.find_one()
    mongo_date = sample_record.get("date") if sample_record else None

    if request.method == "POST":
        # --- Filters applied ---
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")
        selected_machine = request.POST.get("machine")
        selected_shift = request.POST.get("shift")

        if start_date and end_date:
            try:
                today_str = datetime.now().strftime("%Y-%m-%d")

                if start_date == today_str and end_date == today_str:
                    yesterday = datetime.now() - timedelta(days=1)
                    start_date = yesterday.strftime("%Y-%m-%d")
                    end_date = yesterday.strftime("%Y-%m-%d")

                if isinstance(mongo_date, datetime):
                    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
                    end_dt = (
                        datetime.strptime(end_date, "%Y-%m-%d")
                        + timedelta(days=1)
                        - timedelta(seconds=1)
                    )
                    query["created_at"] = {"$gte": start_dt, "$lte": end_dt}
                else:
                    query["created_at"] = {"$gte": start_date, "$lte": end_date}

            except Exception as e:
                print("Date filter error:", e)

        if selected_machine:
            query["machine"] = selected_machine

        if selected_shift:
            query["shift"] = selected_shift

        # If this is an AJAX request, return JSON (for client-side filtering)
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            records = list(machine_report.find(query))
            oee_results = []
            for r in records:
                # Serialize date fields safely
                created_at = r.get("created_at")
                date_field = r.get("date")
                created_at_str = (
                    created_at.isoformat()
                    if isinstance(created_at, datetime)
                    else created_at
                )
                date_str = (
                    date_field.isoformat()
                    if isinstance(date_field, datetime)
                    else date_field
                )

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
                        "created_at": created_at_str,
                        "date": date_str,
                    }
                )
            return JsonResponse({"oee_results": oee_results})

    else:
        # --- Default: show today's data ---
        today = datetime.now() - timedelta(days=1)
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

    # Convert Mongo results into clean dicts for server-render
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
                "date": r.get("date"),
            }
        )

    # --- Get all machines & shifts for dropdowns ---
    all_machines = machine_report.distinct("machine")
    all_shifts = machine_report.distinct("shift")

    return render(
        request,
        "Report/oeedailyreport.html",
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
