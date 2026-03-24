from datetime import datetime, timedelta, time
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
    daily_planning_collection = db["PMS_daily_planning"]
    pre_packing_collection = db["pre_packing"]
    packing_trace_collection = db["Packing_Trace"]
    if request.method == "POST":
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")
        selected_part = request.POST.get("part")
    else:
        start_date = timezone.localdate().strftime("%Y-%m-%d")
        end_date = start_date
        selected_part = ""

    # Debug: show what date is being used
    import logging

    logger = logging.getLogger("django")
    shift_start, shift_end = get_shift_window_for_date(start_date)

    # 🔥 Convert UTC → IST
    shift_start = shift_start + timedelta(hours=5, minutes=30)
    shift_end = shift_end + timedelta(hours=5, minutes=30)

    logger.error(f"FINAL SHIFT IST: {shift_start} → {shift_end}")
    logger = logging.getLogger("django")
    logger.error(f"[DEBUG] start_date from request: {start_date}")
    logger.error(f"[DEBUG] end_date from request: {end_date}")
    logger.error(f"[DEBUG] request method: {request.method}")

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

    # DEBUG: Print date key formats being searched

    logger.error(f"[DEBUG] Selected date: {selected_date}")
    logger.error(f"[DEBUG] Selected month: {selected_month}, day: {selected_day}")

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

        logger.error(
            f"[DEBUG] Using summary_row: monthly={monthly_planned_qty}, daily={daily_planned_qty}"
        )
    elif planning_data and "data" in planning_data:
        # Fallback: calculate from individual rows (old method)
        selected_date_key = str(selected_day)
        # Format like "18-Mar" for matching with Date_Values keys (title case from Excel)
        selected_date_formatted = f"{selected_day}-{selected_month.title()}"  # "18-Mar"

        # Also try uppercase and lowercase variants
        selected_date_upper = f"{selected_day}-{selected_month.upper()}"  # "18-MAR"
        selected_date_lower = f"{selected_day}-{selected_month.lower()}"  # "18-mar"

        logger.error(
            f"[DEBUG] Searching for date keys: {selected_date_key}, {selected_date_formatted}, {selected_date_upper}, {selected_date_lower}"
        )

        # Debug: Show sample of Date_Values from first row
        if planning_data["data"]:
            first_row = planning_data["data"][0]
            date_values_sample = first_row.get("Date_Values", {})
            logger.error(
                f"[DEBUG] Sample Date_Values keys: {list(date_values_sample.keys())[:10]}"
            )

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

    # Calculate actual production qty for selected date
    today_start, today_end = shift_start, shift_end

    # ✅ Get all machines
    all_machines = sorted(db["PMS_machine_info"].distinct("machine_name"))

    today_actual_production = 0
    machine_total_count = 0
    machine_total_rejected = 0

    # Use OEE calculation for both today_actual_production and machine totals
    if all_machines:
        try:
            oee_today = []
            # oee_today = [calculate_bulk_oee_metrics_day(
            #     db, all_machines, today_start, today_end, 22.5 * 60
            # )]

            # Calculate today_actual_production from OEE results
            today_actual_production = sum(
                m.get("total_count", 0) - m.get("rejected_count", 0) for m in oee_today
            )

            # Reuse OEE results for machine totals (no need to recalculate)
            machine_total_count = sum(m.get("total_count", 0) for m in oee_today)
            machine_total_rejected = sum(m.get("rejected_count", 0) for m in oee_today)

        except Exception:
            # Fallback to a lightweight trace-based computation to avoid heavy API/aggregation timeouts
            try:
                fallback = trace_collection.aggregate(
                    [
                        {
                            "$match": {
                                "timestamp": {"$gte": today_start, "$lt": today_end},
                                "flag": {"$in": [0, 1]},
                            }
                        },
                        {
                            "$group": {
                                "_id": None,
                                "production": {
                                    "$sum": {
                                        "$subtract": [
                                            "$work_order_count",
                                            "$rejected_count",
                                        ]
                                    }
                                },
                            }
                        },
                    ]
                )
                fallback_doc = next(fallback, None)
                today_actual_production = max(
                    0, fallback_doc.get("production", 0) if fallback_doc else 0
                )
            except Exception:
                today_actual_production = 0

    # Base match filter
    match_stage = {"flag": {"$in": [0, 1]}}

    # Date filter
    if start_date and end_date:
        start_dt, _ = get_shift_window_for_date(start_date)
        _, end_dt = get_shift_window_for_date(end_date)

        match_stage["timestamp"] = {"$gte": start_dt, "$lt": end_dt}

    # Part filter
    if selected_part:
        match_stage["part_name"] = selected_part

    # Production data
    production_pipeline = [
        {"$match": match_stage},
        # ✅ Step 1: Sort by latest timestamp
        {"$sort": {"timestamp": -1}},
        # ✅ Step 2: Take latest record per work_order
        {
            "$group": {
                "_id": "$work_order",
                "part": {"$first": "$part_name"},
                "work_order_count": {"$first": "$work_order_count"},
                "rejected_count": {"$first": "$rejected_count"},
            }
        },
        # ✅ Step 3: Group by part
        {
            "$group": {
                "_id": "$part",
                "work_order_count": {"$sum": "$work_order_count"},
                "rejected_count": {"$sum": "$rejected_count"},
            }
        },
        # ✅ Final format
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

    # Get count from pre_packing collection (qr_code count for shift window 8AM-8AM)
    # This will be shown in "Planned Qty" card
    # Uses 8 AM to 8 AM shift window
    pre_packing_count = 0
    try:
        pre_packing_pipeline = [
            {
                "$match": {
                    "submitted_at": {
                        "$gte": shift_start,
                        "$lt": shift_end,
                    }
                }
            },
            {"$group": {"_id": None, "total_qr": {"$sum": 1}}},
        ]

        result = list(pre_packing_collection.aggregate(pre_packing_pipeline))
        pre_packing_count = result[0]["total_qr"] if result else 0

        logger.error(f"[DEBUG] pre_packing count (shift based): {pre_packing_count}")

    except Exception as e:
        logger.error(f"[ERROR] pre_packing: {e}")
        pre_packing_query = {
            "submitted_at": {
                "$gte": shift_start,
                "$lt": shift_end,
            }
        }
        pre_packing_pipeline = [
            {
                "$match": {
                    "submitted_at": {
                        "$gte": shift_start,
                        "$lt": shift_end,
                    }
                }
            },
            {"$group": {"_id": None, "total_qr": {"$sum": 1}}},
        ]

        result = list(pre_packing_collection.aggregate(pre_packing_pipeline))
        pre_packing_count = result[0]["total_qr"] if result else 0
        # Get sample to verify date format
        sample_pre = pre_packing_collection.find_one(pre_packing_query)
        if sample_pre:
            logger.error(
                f"[DEBUG] Sample pre_packing submitted_at: {sample_pre.get('submitted_at')}"
            )
            logger.error(
                f"[DEBUG] Sample pre_packing type: {type(sample_pre.get('submitted_at'))}"
            )

        logger.error(f"[DEBUG] pre_packing count: {pre_packing_count}")

        # Let's also check what the prepackingreport shows (count documents vs count qr_codes)
        # The prepackingreport might be showing a different count
        # Let's also get the count of unique qr_codes vs document count
        unique_qr_pipeline = [
            {"$match": pre_packing_query},
            {"$group": {"_id": "$qr_code"}},
            {"$count": "unique_qr_codes"},
        ]
        unique_qr_result = list(pre_packing_collection.aggregate(unique_qr_pipeline))
        unique_qr_count = (
            unique_qr_result[0].get("unique_qr_codes", 0) if unique_qr_result else 0
        )
        logger.error(f"[DEBUG] pre_packing unique qr_codes: {unique_qr_count}")

    except Exception as e:
        logger.error(f"[DEBUG] Error getting pre_packing count: {e}")

    # Get sum of scanned_codes from Packing_Trace collection (for shift window 8AM-8AM)
    # This will be shown in "Total Count / Day" card
    # Uses 8 AM to 8 AM shift window
    packing_trace_count = 0
    try:
        packing_trace_pipeline = [
            {
                "$match": {
                    "created_date": {
                        "$gte": shift_start,
                        "$lt": shift_end,
                    },
                    "scanned_codes": {"$exists": True, "$ne": []},
                }
            },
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

        logger.error(
            f"[DEBUG] Packing_Trace FG count (LGB excluded): {packing_trace_count}"
        )

    except Exception as e:
        logger.error(f"[ERROR] Packing_Trace: {e}")
        # First, let's see how many documents exist for this shift window
        date_match_query = {
            "created_date": {
                "$gte": shift_start,
                "$lt": shift_end,
            }
        }
        total_docs = packing_trace_collection.count_documents(date_match_query)
        logger.error(f"[DEBUG] Total Packing_Trace docs for shift: {total_docs}")

        # Get sample document to understand structure
        sample_doc = packing_trace_collection.find_one(date_match_query)
        if sample_doc:
            logger.error(
                f"[DEBUG] Sample Packing_Trace created_date: {sample_doc.get('created_date')}"
            )
            logger.error(
                f"[DEBUG] Sample Packing_Trace type: {type(sample_doc.get('created_date'))}"
            )
            logger.error(
                f"[DEBUG] Sample scanned_codes: {sample_doc.get('scanned_codes')}"
            )

        # Get documents with non-empty scanned_codes
        non_empty_query = {
            "created_date": {
                "$gte": shift_start,
                "$lt": shift_end,
            },
            "scanned_codes": {"$exists": True, "$ne": []},
        }
        non_empty_count = packing_trace_collection.count_documents(non_empty_query)
        logger.error(
            f"[DEBUG] Packing_Trace docs with non-empty scanned_codes: {non_empty_count}"
        )

        # Use aggregation - only count non-empty scanned_codes arrays
        packing_trace_pipeline = [
            {
                "$match": {
                    "created_date": {
                        "$gte": shift_start,
                        "$lt": shift_end,
                    },
                    "scanned_codes": {"$exists": True, "$ne": []},
                }
            },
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
        # result = list(packing_trace_collection.aggregate(packing_trace_pipeline))
        # packing_trace_count = result[0]["total"] if result else 0
        # packing_trace_result = list(
        #     packing_trace_collection.aggregate(packing_trace_pipeline)
        # )
        # if (
        #     packing_trace_result
        #     and packing_trace_result[0].get("total_scanned") is not None
        # ):
        #     packing_trace_count = packing_trace_result[0].get("total_scanned", 0)
        logger.error(
            f"[DEBUG] Today's Packing_Trace scanned_codes (filtered): {packing_trace_count}"
        )
    except Exception as e:
        logger.error(f"[DEBUG] Error getting packing_trace count: {e}")

    # Set total_work_order to Packing_Trace count (as requested)
    total_work_order = packing_trace_count

    # Set daily_planned_qty to pre_packing count (as requested)
    daily_planned_qty = pre_packing_count

    logger.error(
        f"[DEBUG] Final - Planned Qty: {daily_planned_qty}, Total Count/Day: {total_work_order}"
    )
    logger.error(f"SHIFT START: {shift_start}")
    logger.error(f"SHIFT END: {shift_end}")
    # Get total count from machines (using already calculated OEE results)
    # The machine_total_count and machine_total_rejected are already calculated above
    # from the oee_today results, so no need to recalculate
    # If OEE calculation failed, keep the values from fallback (already set to 0)

    # Fetch today's daily planning data (machine-wise plan)
    daily_planning_query = {
        "plant_code": plant_code,
    }

    daily_planning_data = list(
        daily_planning_collection.find(daily_planning_query).sort("plan_date", -1)
    )

    # Filter manually for selected date
    daily_planning_data = [
        d for d in daily_planning_data if d.get("plan_date") == start_date
    ]
    # Get actual production per machine from trace collection
    # For each machine: sum of unique work order counts (each WO counted once)
    # Use proper date range filtering for machine actual data
    if start_date and end_date:
        act_start_dt, _ = get_shift_window_for_date(start_date)
        _, act_end_dt = get_shift_window_for_date(end_date)
    else:
        act_start_dt = today_start
        act_end_dt = today_end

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

    logger.error(f"[DEBUG] Machine Actual Data: {machine_actual_data}")

    # Create machine-wise plan vs actual data
    machine_plan_actual = []

    # First, add all machines from daily planning (with their planned qty)
    for plan in daily_planning_data:
        machine_name = plan.get("machine", "")
        planned_qty = plan.get("output_per_day", 0) or 0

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

    # logger.error(f"[DEBUG] Machine Plan vs Actual: {machine_plan_actual}")
    # logger.error(f"[DEBUG] Daily Planning Data: {daily_planning_data}")

    # Debug: Log the filtered data being returned
    # Debug: Log the date filter being used
    logger.error(f"[DEBUG] ========== DATE FILTER DEBUG ==========")
    logger.error(f"[DEBUG] start_date: {start_date}, end_date: {end_date}")
    start_dt_debug, end_dt_debug = None, None
    if start_date and end_date:
        start_dt_debug, _ = get_shift_window_for_date(start_date)
        _, end_dt_debug = get_shift_window_for_date(end_date)
    logger.error(f"[DEBUG] Query timestamp range: {start_dt_debug} to {end_dt_debug}")
    logger.error(
        f"[DEBUG] match_stage timestamp filter: {match_stage.get('timestamp', 'N/A')}"
    )

    # Debug: Check if there are any records in trace_collection for the selected date
    debug_trace_count = trace_collection.count_documents(match_stage)
    logger.error(f"[DEBUG] Trace collection count with filter: {debug_trace_count}")

    logger.error(
        f"[DEBUG] AJAX Response - revenue_loss_data count: {len(revenue_loss_data)}"
    )
    logger.error(
        f"[DEBUG] AJAX Response - parts_used_data count: {len(parts_used_data)}"
    )
    logger.error(
        f"[DEBUG] AJAX Response - work_order_progress_data count: {len(work_order_progress_data)}"
    )
    logger.error(f"[DEBUG] AJAX Response - machines_data count: {len(machines_data)}")
    logger.error(f"[DEBUG] AJAX Response - machine_plan_actual: {machine_plan_actual}")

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
        "current_month": selected_month,
        "current_date": today.strftime("%d-%b").upper(),
        "machine_plan_actual_json": json.dumps(machine_plan_actual),
    }

    return render(request, "Machinedashboard/wipdashboard.html", context_for_template)
