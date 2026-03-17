"""WIP Dashboard view to display production, rejection, and revenue loss statistics."""

from datetime import datetime, timedelta
from django.shortcuts import render, redirect
from core.mongo_connection import get_db_connection_machine
import json
from django.contrib import messages
from django.http import JsonResponse
from django.utils import timezone
from core.views.machinedashboard import calculate_bulk_oee_metrics_day
from core.views.machinedashboard import get_shift_window_for_date


def wipdasboard(request):

    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    trace_collection = db["PCB_Trace"]
    cost_collection = db["PMS_partcosting"]
    planning_collection = db["PMS_timing_sprocket_planning"]

    # Get current month and year
    today = timezone.localdate()
    current_month = today.strftime("%b").upper()  # e.g., "MAR"
    current_year = today.year

    # Get planning data for current month
    planning_query = {"planning_month": current_month, "planning_year": current_year}
    planning_data = planning_collection.find_one(planning_query)

    # Calculate planned qty for month and today
    monthly_planned_qty = 0
    daily_planned_qty = 0

    if planning_data and "data" in planning_data:
        today_day = today.day
        today_date_key = str(today_day)

        for row in planning_data["data"]:
            # Get Total Qty for month
            total_qty = row.get("Total_Qty") or row.get("total_planned_qty") or 0
            try:
                monthly_planned_qty += int(total_qty)
            except (ValueError, TypeError):
                pass

            # Get today's planned qty from Date_Values
            date_values = row.get("Date_Values", {})
            # Try different date key formats
            if today_date_key in date_values:
                daily_planned_qty += int(date_values[today_date_key])
            elif str(today_day) in date_values:
                daily_planned_qty += int(date_values[str(today_day)])

    # Calculate today's actual production qty from PCB_Trace
    today_start = datetime.combine(today, datetime.min.time())
    today_end = datetime.combine(today, datetime.max.time())

    today_str = today.strftime("%Y-%m-%d")

    # ✅ USE SHIFT WINDOW (same as machine dashboard)
    today_start, today_end = get_shift_window_for_date(today_str)

    # ✅ Get all machines
    all_machines = sorted(db["PMS_machine_info"].distinct("machine_name"))

    today_actual_production = 0

    if all_machines:
        try:
            oee_today = calculate_bulk_oee_metrics_day(
                db, all_machines, today_start, today_end, 22.5 * 60
            )

            # ✅ SAME AS MACHINE DASHBOARD
            today_actual_production = sum(
                m.get("total_count", 0) - m.get("rejected_count", 0) for m in oee_today
            )

        except Exception as e:
            today_actual_production = 0

    # Determine incoming filter values (support GET default → current month)
    if request.method == "POST":
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")
        selected_part = request.POST.get("part")
    else:
        # Default: CURRENT MONTH (1st to today)
        today = timezone.localdate()
        first_day = today.replace(day=1)

        start_date = first_day.strftime("%Y-%m-%d")
        end_date = today.strftime("%Y-%m-%d")
        selected_part = ""

    # Base match filter
    match_stage = {"flag": {"$in": [0, 1]}}

    # Date filter
    if start_date and end_date:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        end_dt = end_dt.replace(hour=23, minute=59, second=59)
        match_stage["timestamp"] = {"$gte": start_dt, "$lte": end_dt}

    # Part filter
    if selected_part:
        match_stage["part_name"] = selected_part

    # Production data
    production_pipeline = [
        {"$match": match_stage},
        {
            "$group": {
                "_id": "$part_name",
                "work_order_count": {
                    "$sum": {"$cond": [{"$eq": ["$flag", 0]}, "$work_order_count", 0]}
                },
                "rejected_count": {
                    "$sum": {
                        "$cond": [{"$in": ["$flag", [0, 1]]}, "$rejected_count", 0]
                    }
                },
            }
        },
        {
            "$project": {
                "_id": 0,
                "part": "$_id",
                "work_order_count": 1,
                "rejected_count": 1,
                "production_count": {
                    "$subtract": ["$work_order_count", "$rejected_count"]
                },
            }
        },
    ]

    production_data = list(trace_collection.aggregate(production_pipeline))

    # Parts used data
    parts_used_data = list(
        trace_collection.aggregate(
            [
                {"$match": match_stage},
                {
                    "$group": {
                        "_id": "$part_name",
                        "work_orders": {"$addToSet": "$work_order"},
                    }
                },
                {
                    "$project": {
                        "part_name": "$_id",
                        "work_order_count": {"$size": "$work_orders"},
                        "_id": 0,
                    }
                },
            ]
        )
    )

    # Rejection data for revenue loss
    rejection_pipeline = [
        {"$match": match_stage},
        {
            "$group": {
                "_id": "$work_order",
                "total_rejected": {"$sum": "$rejected_count"},
                "part": {"$first": "$part_name"},
            }
        },
    ]

    rejection_data = list(trace_collection.aggregate(rejection_pipeline))

    # Calculate revenue loss
    revenue_loss_data = []
    for item in rejection_data:
        total_rejected = item["total_rejected"]
        part = item["part"]
        work_order = item["_id"]

        cost_doc = cost_collection.find_one({"part_name": part})
        if cost_doc and "partcost" in cost_doc:
            part_cost = cost_doc["partcost"]
            loss = total_rejected * part_cost

            revenue_loss_data.append(
                {
                    "work_order": work_order,
                    "part": part,
                    "loss": loss,
                    "total_rejected": total_rejected,
                }
            )

    # Work order progress data
    work_order_progress_data = list(
        trace_collection.aggregate(
            [
                {"$match": match_stage},
                {
                    "$group": {
                        "_id": "$work_order",
                        "part": {"$first": "$part_name"},
                        # ✅ TAKE COUNT ONLY ONCE
                        "total_count": {"$first": "$work_order_count"},
                        # Rejection can still be summed
                        "rejected_count": {
                            "$sum": {
                                "$cond": [
                                    {"$in": ["$flag", [0, 1]]},
                                    "$rejected_count",
                                    0,
                                ]
                            }
                        },
                    }
                },
                {
                    "$project": {
                        "_id": 0,
                        "work_order": "$_id",
                        "part": 1,
                        "total_count": 1,
                        "rejected_count": 1,
                        "passed_count": {
                            "$subtract": ["$total_count", "$rejected_count"]
                        },
                    }
                },
            ]
        )
    )

    # Machine data
    machines_data = list(
        trace_collection.aggregate(
            [
                {"$match": match_stage},
                {
                    "$group": {
                        "_id": {"machine_id": "$machine_id"},
                        "parts": {"$addToSet": "$part_name"},
                        "work_orders": {"$addToSet": "$work_order"},
                        "total_records": {"$sum": 1},
                    }
                },
                {
                    "$project": {
                        "_id": 0,
                        "machine_id": "$_id.machine_id",
                        "parts": 1,
                        "work_orders": 1,
                        "total_records": 1,
                        "parts_count": {"$size": "$parts"},
                        "work_orders_count": {"$size": "$work_orders"},
                    }
                },
                {"$sort": {"machine_id": 1}},
            ]
        )
    )

    # Summary counts
    all_parts = trace_collection.distinct("part_name", match_stage)
    total_part_count = len(all_parts)

    unique_work_orders = trace_collection.distinct("work_order", match_stage)
    total_work_order_count = len(unique_work_orders)

    total_work_order = sum(item["work_order_count"] for item in production_data)
    total_rejected = sum(item["rejected_count"] for item in production_data)
    total_production = sum(item["production_count"] for item in production_data)

    # Get total count from machines (similar to machine_dashboard)
    # Get all machines from PMS_machine_info collection
    all_machines = sorted(db["PMS_machine_info"].distinct("machine_name"))

    # Calculate OEE metrics for all machines for the current month
    machine_total_count = 0
    machine_total_rejected = 0

    if all_machines and start_date and end_date:
        try:
            start_dt = datetime.strptime(start_date, "%Y-%m-%d")
            end_dt = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(
                days=1
            )  # Add 1 day to include end date

            oee_results = calculate_bulk_oee_metrics_day(
                db, all_machines, start_dt, end_dt, 22.5 * 60
            )

            machine_total_count = sum(m.get("total_count", 0) for m in oee_results)
            machine_total_rejected = sum(
                m.get("rejected_count", 0) for m in oee_results
            )
        except Exception as e:
            # If calculation fails, fall back to 0
            machine_total_count = 0
            machine_total_rejected = 0

    context = {
        "revenue_loss_data": revenue_loss_data,
        "parts_used_data": parts_used_data,
        "work_order_progress_data": work_order_progress_data,
        "production_data": production_data,
        "machines_data": machines_data,
        "start_date": start_date,
        "end_date": end_date,
        "selected_part": selected_part,
        "all_parts": all_parts,
        "total_work_order": total_work_order,
        "total_rejected": total_rejected,
        "total_production": total_production,
        "total_part_count": total_part_count,
        "total_work_order_count": total_work_order_count,
        "monthly_planned_qty": monthly_planned_qty,
        "daily_planned_qty": daily_planned_qty,
        "today_actual_production": today_actual_production,
        "machine_total_count": machine_total_count,
        "machine_total_rejected": machine_total_rejected,
        "current_month": current_month,
        "current_date": today.strftime("%d-%b").upper(),
    }

    # For AJAX call
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse(context, safe=False)

    # For initial template load
    context_for_template = {
        "revenue_loss_data": json.dumps(revenue_loss_data),
        "parts_used_data": json.dumps(parts_used_data),
        "work_order_progress_data": json.dumps(work_order_progress_data),
        "production_data": production_data,
        "machines_data": machines_data,
        "start_date": start_date,
        "end_date": end_date,
        "selected_part": selected_part,
        "all_parts": all_parts,
        "total_work_order": total_work_order,
        "total_rejected": total_rejected,
        "total_production": total_production,
        "total_part_count": total_part_count,
        "total_work_order_count": total_work_order_count,
        "monthly_planned_qty": monthly_planned_qty,
        "daily_planned_qty": daily_planned_qty,
        "today_actual_production": today_actual_production,
        "machine_total_count": machine_total_count,
        "machine_total_rejected": machine_total_rejected,
        "current_month": current_month,
        "current_date": today.strftime("%d-%b").upper(),
    }

    return render(request, "Machinedashboard/wipdashboard.html", context_for_template)
