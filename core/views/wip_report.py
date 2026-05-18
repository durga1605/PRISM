import json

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
    Renders the WIP Detailed Report with part-level data aggregated from machine data.
    Columns: date, part name, process name, planned qty FG, production qty FG, production qty wip in,
    planned qty (machines), rework qty, rejection qty
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"error": "Session expired"}, status=401)
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    wip_collection = db["PMS_wip_daily"]
    project_collection = db["PMS_project"]
    daily_planning_collection = db["PMS_daily_planning"]

    query = {"plant_code": plant_code}
    start_date = end_date = None
    part_filter = None

    today = datetime.now().date()
    default_start = (today - timedelta(days=7)).strftime("%Y-%m-%d")
    default_end = today.strftime("%Y-%m-%d")

    if request.method == "POST":
        start_date = request.POST.get("start_date") or default_start
        end_date = request.POST.get("end_date") or default_end
        part_filter = request.POST.get("part", "").strip().upper() or None
    else:
        start_date = default_start
        end_date = default_end

    if start_date and end_date:
        query["business_date"] = {"$gte": start_date, "$lte": end_date}

    part_to_process = {}
    for proj in project_collection.find({"plant_code": plant_code}):
        process_name = proj.get("project_name", "")
        partnos = proj.get("partnos", [])
        for p in partnos:
            part_no = str(p.get("part_number", "")).strip().upper()
            if part_no:
                part_to_process[part_no] = process_name

    part_to_machines = {}
    for dp in daily_planning_collection.find({"plant_code": plant_code}):
        part_no = str(dp.get("part_no", "")).strip().upper()
        machine = str(dp.get("machine", "")).strip()
        if part_no and machine:
            if part_no not in part_to_machines:
                part_to_machines[part_no] = set()
            part_to_machines[part_no].add(machine)

    records = list(wip_collection.find(query).sort("business_date", -1))

    table_data = []
    for r in records:
        business_date = r.get("business_date", "")
        machine_plan_actual = r.get("machine_plan_actual", [])
        machine_data = r.get("machine_data", [])
        parts_used_data = r.get("parts_used_data", [])

        planned_qty_fg = r.get("planned_qty", 0)
        total_fg = r.get("total_fg", 0)
        total_production = r.get("total_production", 0)
        total_rejected = r.get("total_rejected", 0)
        rework_qty = r.get("rework_qty", 0)

        all_parts = set()
        for md in machine_data:
            for part in md.get("parts", []):
                all_parts.add(str(part).strip().upper())
        for pud in parts_used_data:
            part_name = str(pud.get("part_name", "")).strip().upper()
            if part_name:
                all_parts.add(part_name)

        if not all_parts:
            all_parts.add("")

        for part_upper in all_parts:
            if part_filter and part_filter != part_upper:
                continue

            process_name = part_to_process.get(part_upper, "")
            part_machines = part_to_machines.get(part_upper, set())

            planned_qty_machines = 0
            for mpa in machine_plan_actual:
                machine_id = mpa.get("machine", "")
                if machine_id in part_machines:
                    planned_qty_machines += mpa.get("planned_qty", 0)

            table_data.append(
                {
                    "date": business_date,
                    "part": part_upper,
                    "process_name": process_name,
                    "planned_qty_fg": planned_qty_fg,
                    "production_qty_fg": total_fg,
                    "production_qty_wip": total_production,
                    "planned_qty_machines": planned_qty_machines,
                    "rework_qty": rework_qty,
                    "rejection_qty": total_rejected,
                }
            )

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"table_data": table_data})

    return render(
        request,
        "Report/wip_report_detail.html",
        {
            "table_data": table_data,
            "table_data_json": json.dumps(table_data, default=str),
            "start_date": start_date,
            "end_date": end_date,
            "part_filter": part_filter or "",
        },
    )
