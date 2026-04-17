from celery import shared_task
from datetime import datetime, timedelta, timezone, time as dtime
from zoneinfo import ZoneInfo
from django.conf import settings
from core.mongo_connection import get_db_connection_machine
from core.views.machinedashboard import calculate_bulk_oee_metrics_day
from core.oeetask import get_8am_shift_window_wip


def run_daywise_oee():
    """
    Saves dashboard business window
    8:00 AM IST → next day 8:00 AM IST
    (Fully aligned with downtime logic)
    """

    ist = ZoneInfo("Asia/Kolkata")
    kolkata_now = datetime.now(ist)

    # Determine business day (same as old working code)
    if kolkata_now.time() >= dtime(8, 0):
        business_day = kolkata_now.date()
    else:
        business_day = (kolkata_now - timedelta(days=1)).date()

    # ✅ KEEP 8AM boundary (important)
    start_ist = datetime.combine(
        business_day,
        dtime(8, 0),
        tzinfo=ist,
    )

    end_ist = start_ist + timedelta(days=1)

    business_date = datetime.combine(
        business_day,
        dtime(0, 0),
        tzinfo=ist,
    )

    # Convert to UTC (all queries use UTC)
    start_date_obj = start_ist.astimezone(timezone.utc)
    end_date_obj = end_ist.astimezone(timezone.utc)

    total_time_minutes = int((end_ist - start_ist).total_seconds() / 60)

    print("Business Window IST:", start_ist, "→", end_ist)

    for plant_code in settings.PLANT_CODES:
        try:
            print(f"im into {plant_code} database")

            db = get_db_connection_machine(plant_code)

            all_machines = sorted(db["PMS_machine_info"].distinct("machine_name"))

            oee_results = calculate_bulk_oee_metrics_day(
                db=db,
                machines=all_machines,
                start_date_obj=start_date_obj,
                end_date_obj=end_date_obj,
                total_time_minutes=total_time_minutes,
            )

            day_collection = db["daily_oee_report"]

            for result in oee_results:
                machine = result["machine"]

                day_doc = {
                    "machine": machine,
                    "date": business_date,
                    "availability": result["availability"],
                    "performance": result["performance"],
                    "quality": result["quality"],
                    "overall_oee": result["overall_oee"],
                    "total_parts": result["total_count"],
                    "downtime": result["unplanned_downtime"],  # ✅ will now match
                    "cycle_time_minutes": result["cycle_time_minutes"],
                    "cycle_time_seconds": result["cycle_time_seconds"],
                    "data_source": result.get("data_source", "No Data"),
                    "business_start": start_ist,
                    "business_end": end_ist,
                    "created_at": datetime.now(ist),
                }

                day_collection.update_one(
                    {"machine": machine, "date": business_date},
                    {"$set": day_doc},
                    upsert=True,
                )

            print(f"✔ Daywise OEE saved for plant {plant_code}")

        except Exception as e:
            print(f"❌ Failed Daywise save for plant {plant_code}: {e}")


@shared_task(name="daywise_oee")
def save_daywise_oee():
    """
    Celery wrapper (optional).
    Cron or manual command can call run_daywise_oee().
    """
    run_daywise_oee()
    return "Daywise OEE saved successfully"


def run_wip_daily():
    """
    Save WIP dashboard data for the business day window.
    """
    kolkata_now = datetime.now(ZoneInfo("Asia/Kolkata"))
    current_time = kolkata_now.time()

    # Determine the business day (7:57 AM cutoff - before 8 AM means previous day)
    if current_time >= dtime(8, 0):
        business_day = kolkata_now.date()
    else:
        business_day = (kolkata_now - timedelta(days=1)).date()

    print(f"📊 WIP Dashboard: Saving data for business day: {business_day}")

    for plant_code in settings.PLANT_CODES:
        try:
            db = get_db_connection_machine(plant_code)

            # Get shift window for business day (8 AM to next day 8 AM IST)
            shift_start_utc, shift_end_utc, shift_start_ist, shift_end_ist = (
                get_8am_shift_window_wip(business_day.strftime("%Y-%m-%d"))
            )

            # Collections
            trace_collection = db["PCB_Trace"]
            cost_collection = db["PMS_partcosting"]
            planning_collection = db["PMS_timing_sprocket_planning"]
            pre_packing_collection = db["pre_packing"]
            packing_trace_collection = db["Packing_Trace"]

            # Get month/year for planning query
            month_abbrev = business_day.strftime("%b").upper()
            month_full = business_day.strftime("%B")
            year = business_day.year

            # Get all machines
            all_machines = sorted(db["PMS_machine_info"].distinct("machine_name"))

            # ===== Calculate metrics =====

            # 1. Production data (from PCB_Trace)
            match_stage = {
                "timestamp": {"$gte": shift_start_utc, "$lt": shift_end_utc},
                "flag": {"$in": [0, 1]},
            }

            production_pipeline = [
                {"$match": match_stage},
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
            ]
            production_data = list(trace_collection.aggregate(production_pipeline))

            # Calculate totals
            total_work_order = sum(item["work_order_count"] for item in production_data)
            total_rejected = sum(item["rejected_count"] for item in production_data)
            total_production = sum(item["production_count"] for item in production_data)
            total_part_count = len(production_data)

            # 2. Planned Qty from pre_packing
            pre_packing_pipeline = [
                {
                    "$match": {
                        "submitted_at": {"$gte": shift_start_ist, "$lt": shift_end_ist}
                    }
                },
                {"$group": {"_id": None, "total_qr": {"$sum": 1}}},
            ]
            pre_packing_result = list(
                pre_packing_collection.aggregate(pre_packing_pipeline)
            )
            planned_qty = pre_packing_result[0]["total_qr"] if pre_packing_result else 0

            # 3. Total Production FG from Packing_Trace
            packing_trace_pipeline = [
                {
                    "$match": {
                        "created_date": {"$gte": shift_start_ist, "$lt": shift_end_ist},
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
                                        "$regexMatch": {
                                            "input": "$$code",
                                            "regex": "^LGB",
                                        }
                                    }
                                },
                            }
                        }
                    }
                },
                {"$project": {"count": {"$size": "$filtered_codes"}}},
                {"$group": {"_id": None, "total": {"$sum": "$count"}}},
            ]
            packing_result = list(
                packing_trace_collection.aggregate(packing_trace_pipeline)
            )
            total_fg = packing_result[0]["total"] if packing_result else 0

            # 4. Revenue loss from rejections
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

            total_revenue_loss = 0
            for item in rejection_data:
                part = item.get("part")
                total_rejected = item.get("total_rejected", 0)
                cost_doc = cost_collection.find_one({"part_name": part})
                if cost_doc and "partcost" in cost_doc:
                    part_cost = cost_doc["partcost"]
                    total_revenue_loss += total_rejected * part_cost

            # 5. Machine-wise data
            machine_data_pipeline = [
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
            machine_data = list(trace_collection.aggregate(machine_data_pipeline))

            # 6. Machine description OK qty
            machine_desc_ok_pipeline = [
                {"$match": match_stage},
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
            ]
            machine_desc_ok_data = list(
                trace_collection.aggregate(machine_desc_ok_pipeline)
            )

            # 7. Parts used data
            parts_used_pipeline = [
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
            parts_used_data = list(trace_collection.aggregate(parts_used_pipeline))

            # 8. Work order progress
            work_order_progress_pipeline = [
                {"$match": match_stage},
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
            ]
            work_order_progress = list(
                trace_collection.aggregate(work_order_progress_pipeline)
            )

            # 9. Machine plan vs actual data
            daily_planning_collection = db["PMS_daily_planning"]

            daily_planning_query = {
                "plant_code": plant_code,
                "plan_date": business_day.strftime("%Y-%m-%d"),
            }

            daily_planning_data = list(
                daily_planning_collection.find(daily_planning_query)
            )

            # Get machine actual qty from trace
            machine_actual_pipeline = [
                {"$match": match_stage},
                {
                    "$group": {
                        "_id": {
                            "machine_id": "$machine_id",
                            "work_order": "$work_order",
                        },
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
            machine_actual_data = list(
                trace_collection.aggregate(machine_actual_pipeline)
            )

            # Build machine plan vs actual
            machine_plan_actual = []

            # First, add machines from daily planning (with planned qty)
            for plan in daily_planning_data:
                machine_name = plan.get("machine", "")
                planned_qty = plan.get("output_per_day", 0) or 0

                # Find actual qty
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

            # Add machines with actual but no plan
            for act in machine_actual_data:
                machine_name = act.get("machine", "")
                if not any(
                    m.get("machine") == machine_name for m in machine_plan_actual
                ):
                    machine_plan_actual.append(
                        {
                            "machine": machine_name,
                            "planned_qty": 0,
                            "actual_qty": act.get("actual_qty", 0) or 0,
                        }
                    )

            # Sort by machine name
            machine_plan_actual = sorted(
                machine_plan_actual, key=lambda x: x.get("machine", "")
            )

            # Create the document to save
            wip_doc = {
                "business_date": business_day.strftime("%Y-%m-%d"),
                "shift_start_ist": shift_start_ist.isoformat(),
                "shift_end_ist": shift_end_ist.isoformat(),
                "created_at": datetime.now(ZoneInfo("Asia/Kolkata")),
                "plant_code": plant_code,
                # Summary metrics
                "total_work_order": total_work_order,
                "total_rejected": total_rejected,
                "total_production": total_production,
                "total_part_count": total_part_count,
                "planned_qty": planned_qty,
                "total_fg": total_fg,
                "total_revenue_loss": total_revenue_loss,
                # Detailed data
                "production_data": production_data,
                "machine_data": machine_data,
                "machine_desc_ok_data": machine_desc_ok_data,
                "parts_used_data": parts_used_data,
                "work_order_progress": work_order_progress,
                "machine_plan_actual": machine_plan_actual,
            }

            # Save to collection
            wip_collection = db["PMS_wip_daily"]
            wip_collection.update_one(
                {
                    "business_date": business_day.strftime("%Y-%m-%d"),
                    "plant_code": plant_code,
                },
                {"$set": wip_doc},
                upsert=True,
            )

            print(f"✔ WIP daily saved for plant {plant_code}, date: {business_day}")

        except Exception as e:
            print(f"❌ Failed WIP daily save for plant {plant_code}: {e}")
            import traceback

            traceback.print_exc()

    return f"WIP daily saved for business day: {business_day}"


@shared_task(name="save_wip_daily", bind=True)
def save_wip_daily(self):
    return run_wip_daily()
