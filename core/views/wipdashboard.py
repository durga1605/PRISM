from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.shortcuts import render, redirect
from core.mongo_connection import get_db_connection_machine
from core.oeetask import get_8am_shift_window_wip
import json
import logging
from django.contrib import messages
from django.http import JsonResponse
from django.utils import timezone


def get_8am_shift_window(selected_date_str):
    """PCB_Trace window: 8 AM–next 8 AM IST as UTC instants (same as run_wip_daily / Celery)."""
    shift_start_utc, shift_end_utc, _, _ = get_8am_shift_window_wip(selected_date_str)
    return shift_start_utc, shift_end_utc


def wipdasboard(request):
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    trace_collection = db["PCB_Trace"]
    cost_collection = db["PMS_partcosting"]
    planning_collection = db["PMS_timing_sprocket_planning"]
    daily_planning_collection = db["PMS_daily_planning"]
    pre_packing_collection = db["pre_packing"]
    packing_trace_collection = db["Packing_Trace"]
    if request.method == "POST":
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")
        selected_part = request.POST.get("part")
        selected_process = request.POST.get("process", "")
    else:
        start_date = timezone.localdate().strftime("%Y-%m-%d")
        end_date = start_date
        selected_part = ""
        selected_process = ""

    # Debug: show what date is being used

    logger = logging.getLogger("django")
    # 🔥 8 AM to 8 AM IST shift window for the selected start date
    shift_start_utc, shift_end_utc, shift_start_ist, shift_end_ist = (
        get_8am_shift_window_wip(start_date)
    )

    # Use the end date range limit from the selected end date if provided.
    if end_date:
        _, selected_range_end_utc, _, selected_range_end_ist = get_8am_shift_window_wip(
            end_date
        )
    else:
        selected_range_end_utc = shift_end_utc
        selected_range_end_ist = shift_end_ist

    selected_range_start_utc = shift_start_utc
    selected_range_start_ist = shift_start_ist

    # Debug: Show IST times (shift_* are UTC-aware)
    ist_start = shift_start_utc.astimezone(ZoneInfo("Asia/Kolkata"))
    ist_end = shift_end_utc.astimezone(ZoneInfo("Asia/Kolkata"))

    selected_date = (
        datetime.strptime(start_date, "%Y-%m-%d").date()
        if start_date
        else timezone.localdate()
    )
    selected_month = selected_date.strftime("%b").upper()  # e.g., "MAR"
    selected_year = selected_date.year
    selected_day = selected_date.day

    today = selected_date
    month_abbrev = selected_month  # "MAR"
    month_full = selected_date.strftime("%B")  # "March"

    planning_query = {
        "$or": [
            {"planning_month": month_abbrev, "planning_year": selected_year},
            {"planning_month": month_full.upper(), "planning_year": selected_year},
        ]
    }
    planning_data = planning_collection.find_one(planning_query)

    # Calculate planned qty for selected date
    monthly_planned_qty = 0
    daily_planned_qty = 0

    # Check if summary_row exists (contains correct totals from Excel)
    if (
        planning_data
        and "summary_row" in planning_data
        and planning_data["summary_row"]
    ):
        summary = planning_data["summary_row"]
        monthly_planned_qty = summary.get("Total_Qty", 0) or 0

        # Get daily from summary Date_Values
        summary_date_values = summary.get("Date_Values", {})
        selected_date_key = str(selected_day)

        # Try different key formats
        for key in [selected_date_key, str(selected_day)]:
            if key in summary_date_values:
                daily_planned_qty = summary_date_values[key] or 0
                break

    elif planning_data and "data" in planning_data:
        # Fallback: calculate from individual rows (old method)
        selected_date_key = str(selected_day)
        # Format like "18-Mar" for matching with Date_Values keys (title case from Excel)
        selected_date_formatted = f"{selected_day}-{selected_month.title()}"  # "18-Mar"

        # Also try uppercase and lowercase variants
        selected_date_upper = f"{selected_day}-{selected_month.upper()}"  # "18-MAR"
        selected_date_lower = f"{selected_day}-{selected_month.lower()}"  # "18-mar"

        # Debug: Show sample of Date_Values from first row
        if planning_data["data"]:
            first_row = planning_data["data"][0]
            date_values_sample = first_row.get("Date_Values", {})

        for row in planning_data["data"]:
            # Get Total Qty for month
            total_qty = row.get("Total_Qty") or row.get("total_planned_qty") or 0
            try:
                monthly_planned_qty += int(total_qty)
            except (ValueError, TypeError):
                pass

            # Get selected date's planned qty from Date_Values
            date_values = row.get("Date_Values", {})

            # Try different date key formats: "18", "18-Mar", "18-MAR", "18-mar"
            found_value = None
            found_key = None
            for key in [
                selected_date_key,
                str(selected_day),
                selected_date_formatted,
                selected_date_upper,
                selected_date_lower,
            ]:
                if key in date_values:
                    found_value = date_values[key]
                    found_key = key
                    break

            # Debug: Log if value found for this row
            if found_value is not None:
                logger.error(
                    f"[DEBUG] Found value {found_value} for key '{found_key}' in row {row.get('Planned_Part_No', 'N/A')}"
                )

            if found_value is not None:
                try:
                    daily_planned_qty += int(found_value)
                except (ValueError, TypeError):
                    pass

    # Calculate actual production qty for selected range shift
    today_start, today_end = selected_range_start_utc, selected_range_end_utc

    # ✅ Get all machines
    all_machines = sorted(db["PMS_machine_info"].distinct("machine_name"))

    today_actual_production = 0
    machine_total_count = 0
    machine_total_rejected = 0

    # Fast summary path: lightweight trace aggregation only.
    # Avoid per-machine OEE/API calls here to keep wipdashboard load snappy.
    if all_machines:
        try:
            summary_pipeline = [
                {
                    "$match": {
                        "timestamp": {"$gte": today_start, "$lt": today_end},
                        "flag": {"$in": [0, 1]},
                    }
                },
                {
                    "$group": {
                        "_id": None,
                        "total_count": {"$sum": {"$ifNull": ["$work_order_count", 0]}},
                        "total_rejected": {"$sum": {"$ifNull": ["$rejected_count", 0]}},
                    }
                },
            ]
            summary_doc = next(trace_collection.aggregate(summary_pipeline), None)
            machine_total_count = (
                summary_doc.get("total_count", 0) if summary_doc else 0
            )
            machine_total_rejected = (
                summary_doc.get("total_rejected", 0) if summary_doc else 0
            )
            today_actual_production = max(
                0, machine_total_count - machine_total_rejected
            )
        except Exception:
            today_actual_production = 0

    # Base match filter
    match_stage = {"flag": {"$in": [0, 1]}}

    # Date filter
    match_stage["timestamp"] = {
        "$gte": selected_range_start_utc,
        "$lt": selected_range_end_utc,
    }

    # Part filter
    if selected_part:
        match_stage["part_name"] = selected_part

    # Process filter
    if selected_process:
        match_stage["process_name"] = selected_process

    # OPTIMIZATION: Combine all aggregations into single $facet pipeline
    combined_pipeline = [
        {"$match": match_stage},
        {
            "$facet": {
                # Production data by part
                "production": [
                    {"$sort": {"timestamp": -1}},
                    {
                        "$group": {
                            "_id": "$work_order",
                            "part": {"$first": "$part_name"},
                            "work_order_count": {"$first": "$work_order_count"},
                            "rejected_count": {"$first": "$rejected_count"},
                        }
                    },
                    {
                        "$group": {
                            "_id": "$part",
                            "work_order_count": {"$sum": "$work_order_count"},
                            "rejected_count": {"$sum": "$rejected_count"},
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
                ],
                # Parts used data
                "parts_used": [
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
                ],
                # Rejection data grouped by work_order + part
                "rejection_by_wo": [
                    {
                        "$group": {
                            "_id": "$work_order",
                            "total_rejected": {"$sum": "$rejected_count"},
                            "part": {"$first": "$part_name"},
                        }
                    },
                    {
                        "$project": {
                            "_id": 0,
                            "work_order": "$_id",
                            "part": 1,
                            "total_rejected": 1,
                        }
                    },
                ],
                # Work order progress
                "work_order_progress": [
                    {
                        "$group": {
                            "_id": "$work_order",
                            "part": {"$first": "$part_name"},
                            "total_count": {"$first": "$work_order_count"},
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
                ],
                # Machine data
                "machines": [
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
                ],
                # Machine description + ok_qty
                "machine_desc_ok_qty": [
                    {
                        "$group": {
                            "_id": "$machine_description",
                            "ok_qty": {"$sum": "$ok_qty"},
                        }
                    },
                    {
                        "$project": {
                            "_id": 0,
                            "machine_description": {"$ifNull": ["$_id", "Unknown"]},
                            "ok_qty": 1,
                        }
                    },
                    {"$sort": {"ok_qty": -1}},
                ],
                # Summary counts (distinct)
                "summary": [
                    {
                        "$group": {
                            "_id": None,
                            "all_parts": {"$addToSet": "$part_name"},
                            "all_work_orders": {"$addToSet": "$work_order"},
                            "all_processes": {"$addToSet": "$process_name"},
                        }
                    },
                    {
                        "$project": {
                            "_id": 0,
                            "all_parts": 1,
                            "all_work_orders": 1,
                            "all_processes": 1,
                            "part_count": {"$size": "$all_parts"},
                            "work_order_count": {"$size": "$all_work_orders"},
                        }
                    },
                ],
            }
        },
    ]

    combined_results = list(trace_collection.aggregate(combined_pipeline))
    results = combined_results[0] if combined_results else {}

    production_data = results.get("production", [])
    parts_used_data = results.get("parts_used", [])
    rejection_data = results.get("rejection_by_wo", [])
    work_order_progress_data = results.get("work_order_progress", [])
    machines_data = results.get("machines", [])
    machine_description_ok_qty_data = results.get("machine_desc_ok_qty", [])
    summary_data = results.get("summary", [{}])[0] if results.get("summary") else {}

    # Get all parts and processes for dropdowns (unfiltered - all unique values)
    all_parts = trace_collection.distinct("part_name", {"flag": {"$in": [0, 1]}})
    all_processes = pre_packing_collection.distinct("process_name", {})

    # Get filtered summary data from facet
    summary_data = results.get("summary", [{}])[0] if results.get("summary") else {}
    total_part_count = summary_data.get("part_count", 0)
    unique_work_orders = summary_data.get("all_work_orders", [])
    total_work_order_count = summary_data.get("work_order_count", 0)

    total_work_order = sum(item["work_order_count"] for item in production_data)
    total_rejected = sum(item["rejected_count"] for item in production_data)
    total_production = sum(item["production_count"] for item in production_data)

    # Calculate revenue loss with bulk lookup
    revenue_loss_data = []
    if rejection_data:
        parts_in_rejection = list(set(item["part"] for item in rejection_data))
        cost_docs = {
            doc["part_name"]: doc
            for doc in cost_collection.find({"part_name": {"$in": parts_in_rejection}})
        }
        for item in rejection_data:
            total_rejected = item["total_rejected"]
            part = item["part"]
            work_order = item["work_order"]
            cost_doc = cost_docs.get(part)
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

    # Get count from pre_packing collection (qr_code count for shift window 8AM-8AM IST)
    # This will be shown in "Planned Qty" card
    # Uses 8 AM to 8 AM IST window
    pre_packing_count = 0

    # Same IST bounds as run_wip_daily (aware IST → consistent with Packing_Trace / pre_packing)
    ist_shift_start = selected_range_start_ist
    ist_shift_end = selected_range_end_ist
    ist_shift_start_naive = selected_range_start_ist.replace(tzinfo=None)
    ist_shift_end_naive = selected_range_end_ist.replace(tzinfo=None)

    try:
        pre_packing_query = {
            "submitted_at": {
                "$gte": ist_shift_start_naive,
                "$lt": ist_shift_end_naive,
            }
        }

        pre_packing_pipeline = [
            {"$match": pre_packing_query},
            {"$group": {"_id": None, "total_qr": {"$sum": 1}}},
        ]

        result = list(pre_packing_collection.aggregate(pre_packing_pipeline))
        pre_packing_count = result[0]["total_qr"] if result else 0

        # Get sample to verify format
        sample_pre = pre_packing_collection.find_one(pre_packing_query)
        if sample_pre:
            logger.error(
                f"[DEBUG] Sample submitted_at: {sample_pre.get('submitted_at')}"
            )
            logger.error(
                f"[DEBUG] Sample submitted_at type: {type(sample_pre.get('submitted_at'))}"
            )

    except Exception as e:
        logger.error(f"[ERROR] pre_packing: {e}")

    # Get sum of scanned_codes from Packing_Trace collection (for shift window 8AM-8AM IST)
    # This will be shown in "Total Production FG" card
    packing_trace_count = 0
    try:
        packing_trace_query = {
            "created_date": {"$gte": ist_shift_start_naive, "$lt": ist_shift_end_naive},
            "scanned_codes": {"$exists": True, "$ne": []},
        }

        packing_trace_pipeline = [
            {"$match": packing_trace_query},
            {
                "$project": {
                    "filtered_codes": {
                        "$filter": {
                            "input": "$scanned_codes",
                            "as": "code",
                            "cond": {
                                "$not": {
                                    "$regexMatch": {"input": "$$code", "regex": "^LGB"}
                                }
                            },
                        }
                    }
                }
            },
            {"$project": {"count": {"$size": "$filtered_codes"}}},
            {"$group": {"_id": None, "total": {"$sum": "$count"}}},
        ]

        result = list(packing_trace_collection.aggregate(packing_trace_pipeline))
        packing_trace_count = result[0]["total"] if result else 0

        # Get sample to verify format
        sample_packing = packing_trace_collection.find_one(packing_trace_query)
        if sample_packing:
            logger.error(
                f"[DEBUG] Sample created_date: {sample_packing.get('created_date')}"
            )
            logger.error(
                f"[DEBUG] Sample created_date type: {type(sample_packing.get('created_date'))}"
            )

    except Exception as e:
        logger.error(f"[ERROR] Packing_Trace: {e}")

    total_work_order = packing_trace_count

    daily_planned_qty = pre_packing_count

    # Optimized: filter by plan_date at database level instead of fetching all and filtering in Python
    daily_planning_query = {
        "plant_code": plant_code,
        "plan_date": start_date,
    }

    daily_planning_data = list(daily_planning_collection.find(daily_planning_query))

    act_start_dt = selected_range_start_utc
    act_end_dt = selected_range_end_utc

    machine_actual_pipeline = [
        {
            "$match": {
                "timestamp": {"$gte": act_start_dt, "$lt": act_end_dt},
                "flag": {"$in": [0, 1]},
            }
        },
        {
            "$group": {
                "_id": {"machine_id": "$machine_id", "work_order": "$work_order"},
                "work_order_count": {"$first": "$work_order_count"},
            }
        },
        {
            "$group": {
                "_id": "$_id.machine_id",
                "actual_qty": {"$sum": "$work_order_count"},
            }
        },
        {"$project": {"_id": 0, "machine": "$_id", "actual_qty": 1}},
    ]
    machine_actual_data = list(trace_collection.aggregate(machine_actual_pipeline))

    # Create machine-wise plan vs actual data
    machine_plan_actual = []

    # First, add all machines from daily planning (with their planned qty)
    # Prefer output_per_day (daily plan slice for the chart); schedule_qty/total_qty
    # are often monthly/total commitments and inflate bars vs legacy dashboard.
    for plan in daily_planning_data:
        machine_name = plan.get("machine", "")
        planned_qty = int(plan.get("output_per_day", 0) or 0)
        if not planned_qty:
            planned_qty = int(plan.get("schedule_qty") or plan.get("total_qty") or 0)

        # Find actual qty for this machine
        actual_qty = 0
        for act in machine_actual_data:
            if act.get("machine") == machine_name:
                actual_qty = act.get("actual_qty", 0) or 0
                break

        machine_plan_actual.append(
            {
                "machine": machine_name,
                "planned_qty": planned_qty,
                "actual_qty": actual_qty,
            }
        )

    # Add machines with actual but no plan (like KM-VM-23)
    for act in machine_actual_data:
        machine_name = act.get("machine", "")
        # Check if already in list
        if not any(m.get("machine") == machine_name for m in machine_plan_actual):
            machine_plan_actual.append(
                {
                    "machine": machine_name,
                    "planned_qty": 0,
                    "actual_qty": act.get("actual_qty", 0) or 0,
                }
            )

    # Sort by machine name for consistent display
    machine_plan_actual = sorted(
        machine_plan_actual, key=lambda x: x.get("machine", "")
    )

    context = {
        "revenue_loss_data": revenue_loss_data,
        "parts_used_data": parts_used_data,
        "work_order_progress_data": work_order_progress_data,
        "production_data": production_data,
        "machines_data": machines_data,
        "machine_description_ok_qty_data": machine_description_ok_qty_data,
        "start_date": start_date,
        "end_date": end_date,
        "selected_part": selected_part,
        "all_parts": all_parts,
        "all_processes": all_processes,
        "selected_process": selected_process,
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
        "current_month": selected_month,
        "current_date": today.strftime("%d-%b").upper(),
        "machine_plan_actual": machine_plan_actual,
        "selected_date_label": start_date,
    }
    # For AJAX call
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        # Add machine_plan_actual to context for AJAX response
        context["machine_plan_actual"] = machine_plan_actual
        return JsonResponse(context, safe=False)

    # For initial template load
    context_for_template = {
        "revenue_loss_data": json.dumps(revenue_loss_data),
        "parts_used_data": json.dumps(parts_used_data),
        "work_order_progress_data": json.dumps(work_order_progress_data),
        "production_data": production_data,
        "machines_data": machines_data,
        "machine_description_ok_qty_data": json.dumps(machine_description_ok_qty_data),
        "start_date": start_date,
        "end_date": end_date,
        "selected_part": selected_part,
        "all_parts": all_parts,
        "all_processes": all_processes,
        "selected_process": selected_process,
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
        "current_month": selected_month,
        "current_date": today.strftime("%d-%b").upper(),
        "machine_plan_actual_json": json.dumps(machine_plan_actual),
    }

    return render(request, "Machinedashboard/wipdashboard.html", context_for_template)


def get_parts_for_process(request):
    """
    Backward-compatible endpoint for older URL mappings.
    Returns distinct part names filtered by process from PCB_Trace.
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"parts": []})

    process = (request.GET.get("process") or "").strip()
    if not process:
        return JsonResponse({"parts": []})

    db = get_db_connection_machine(plant_code)
    trace_collection = db["PCB_Trace"]

    parts = trace_collection.distinct(
        "part_name",
        {
            "flag": {"$in": [0, 1]},
            "$or": [{"process_name": process}, {"process": process}],
        },
    )
    parts = sorted([part for part in parts if part])

    return JsonResponse({"parts": parts})
