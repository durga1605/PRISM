from django.shortcuts import redirect, render
from django.contrib import messages
from django.http import JsonResponse
from core.mongo_connection import get_db_connection_machine
from datetime import datetime, timedelta


def wip_report(request):
    """
    Renders the WIP Daily Report with filter options and saved data.
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    wip_collection = db["PMS_wip_daily"]

    query = {}
    start_date = end_date = None

    # Default: show last 7 days
    today = datetime.now().date()
    default_start = (today - timedelta(days=7)).strftime("%Y-%m-%d")
    default_end = today.strftime("%Y-%m-%d")

    if request.method == "POST":
        start_date = request.POST.get("start_date") or default_start
        end_date = request.POST.get("end_date") or default_end
    else:
        start_date = default_start
        end_date = default_end

    # Query for date range
    if start_date and end_date:
        query["business_date"] = {"$gte": start_date, "$lte": end_date}

    # Add plant_code filter
    query["plant_code"] = plant_code

    # Fetch WIP records
    records = list(wip_collection.find(query).sort("business_date", -1))

    # Convert Mongo results into clean dicts
    wip_data = []
    total_work_order = 0
    total_production = 0
    total_planned_qty = 0
    total_fg = 0

    for r in records:
        wip_data.append(
            {
                "business_date": r.get("business_date"),
                "total_work_order": r.get("total_work_order", 0),
                "total_rejected": r.get("total_rejected", 0),
                "total_production": r.get("total_production", 0),
                "planned_qty": r.get("planned_qty", 0),
                "total_fg": r.get("total_fg", 0),
                "total_revenue_loss": r.get("total_revenue_loss", 0),
            }
        )
        total_work_order += r.get("total_work_order", 0)
        total_production += r.get("total_production", 0)
        total_planned_qty += r.get("planned_qty", 0)
        total_fg += r.get("total_fg", 0)

    summary = {
        "total_work_order": total_work_order,
        "total_production": total_production,
        "planned_qty": total_planned_qty,
        "total_fg": total_fg,
    }

    return render(
        request,
        "Report/wip_report.html",
        {
            "wip_data": wip_data,
            "summary": summary,
            "start_date": start_date,
            "end_date": end_date,
        },
    )


def wip_report_detail(request):
    """
    Renders the WIP Detailed Report with machine-level data using Tabulator.
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"error": "Session expired"}, status=401)
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    wip_collection = db["PMS_wip_daily"]

    query = {"plant_code": plant_code}
    start_date = end_date = None
    machine_filter = None

    today = datetime.now().date()
    default_start = (today - timedelta(days=7)).strftime("%Y-%m-%d")
    default_end = today.strftime("%Y-%m-%d")

    if request.method == "POST":
        start_date = request.POST.get("start_date") or default_start
        end_date = request.POST.get("end_date") or default_end
        machine_filter = request.POST.get("machine", "").strip() or None
    else:
        start_date = default_start
        end_date = default_end

    if start_date and end_date:
        query["business_date"] = {"$gte": start_date, "$lte": end_date}

    if machine_filter:
        query["machine_plan_actual.machine"] = machine_filter

    records = list(wip_collection.find(query).sort("business_date", -1))

    table_data = []
    for r in records:
        business_date = r.get("business_date", "")
        machine_plan_actual = r.get("machine_plan_actual", [])

        for mpa in machine_plan_actual:
            table_data.append(
                {
                    "date": business_date,
                    "machine_id": mpa.get("machine", ""),
                    "planned_qty": mpa.get("planned_qty", 0),
                    "actual_qty": mpa.get("actual_qty", 0),
                    "variance": mpa.get("planned_qty", 0) - mpa.get("actual_qty", 0),
                }
            )

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"table_data": table_data})

    return render(
        request,
        "Report/wip_report_detail.html",
        {
            "table_data": table_data,
            "start_date": start_date,
            "end_date": end_date,
            "machine_filter": machine_filter or "",
        },
    )
