from celery import shared_task
from core.mongo_connection import get_db_connection_machine
import time
from django.core.cache import cache
import requests
from requests.auth import HTTPBasicAuth
from datetime import datetime, timedelta, timezone, time as dtime
from django.conf import settings
from zoneinfo import ZoneInfo
from core.views.machinedashboard import (
    calculate_bulk_oee_metrics_day,
    get_planned_actual_qty_map,
)


def get_8am_shift_window_wip(selected_date):
    """Get 8 AM to next day 8 AM IST window for given date (used for WIP dashboard)"""
    if isinstance(selected_date, str):
        selected_date = datetime.strptime(selected_date, "%Y-%m-%d").date()

    IST = ZoneInfo("Asia/Kolkata")

    # Create 8 AM IST start datetime
    shift_start = datetime.combine(selected_date, dtime(8, 0, 0)).replace(tzinfo=IST)

    # Next day 8 AM IST end datetime
    shift_end = shift_start + timedelta(days=1)

    # Convert IST to UTC for storage
    shift_start_utc = shift_start.astimezone(timezone.utc)
    shift_end_utc = shift_end.astimezone(timezone.utc)

    return shift_start_utc, shift_end_utc, shift_start, shift_end


def get_shift_from_ist_time(current_dt: datetime):
    """IST shift labels. Shift 2 spans 16:30 same calendar day → 01:00 next day."""
    t = current_dt.time()
    if dtime(8, 0) <= t < dtime(16, 30):
        return "Shift 1", current_dt.date()
    if t >= dtime(16, 30) or t < dtime(1, 0):
        if t < dtime(1, 0):
            return "Shift 2", current_dt.date() - timedelta(days=1)
        return "Shift 2", current_dt.date()
    if dtime(1, 0) <= t < dtime(8, 0):
        return "Shift 3", current_dt.date()
    return "Unknown", current_dt.date()


def resolve_shift_anchor_date(shift: str, now_ist: datetime):
    """
    Calendar date stored on shiftwise rows (midnight IST of shift-start day).

    Shift 2 crosses midnight: before 08:00 IST the anchor is the previous calendar day
    (shift started 16:30 yesterday, ends 01:00 today).
    """
    t = now_ist.time()
    d = now_ist.date()
    if shift == "Shift 1":
        return d
    if shift == "Shift 2":
        if t >= dtime(16, 30):
            return d
        return d - timedelta(days=1)
    if shift == "Shift 3":
        if t < dtime(8, 0):
            return d
        return d
    return d


def get_shift_window_ist(shift: str, anchor_date):
    """Return (start_ist, end_ist, total_minutes) for a shift on anchor_date (IST)."""
    IST = ZoneInfo("Asia/Kolkata")
    base = datetime.combine(anchor_date, dtime(0, 0), tzinfo=IST)
    if shift == "Shift 1":
        start = base.replace(hour=8, minute=0, second=0, microsecond=0)
        end = base.replace(hour=16, minute=30, second=0, microsecond=0)
    elif shift == "Shift 2":
        start = base.replace(hour=16, minute=30, second=0, microsecond=0)
        end = (base + timedelta(days=1)).replace(
            hour=1, minute=0, second=0, microsecond=0
        )
    elif shift == "Shift 3":
        start = base.replace(hour=1, minute=0, second=0, microsecond=0)
        end = base.replace(hour=8, minute=0, second=0, microsecond=0)
    else:
        raise ValueError(f"Unknown shift: {shift}")
    minutes = int((end - start).total_seconds() / 60)
    return start, end, minutes


def calculate_bulk_oee_metrics(
    db, machines, start_date_obj, end_date_obj, total_time_minutes
):

    plant_production_hour = 22.5
    IST = timezone(timedelta(hours=5, minutes=30))
    kolkata_time = datetime.now(ZoneInfo("Asia/Kolkata"))
    start_all = kolkata_time
    today = datetime.now(timezone.utc).date()

    shift_start = start_date_obj
    shift_end = end_date_obj

    cost_data = cache.get_or_set(
        "cost_data",
        lambda: {
            doc["machine_name"]: float(doc["cost"]) for doc in db["PMS_costing"].find()
        },
        60,
    )
    part_cost_data = cache.get_or_set(
        "part_cost_data",
        lambda: {
            doc["machine_name"]: float(doc.get("partcost", 0))
            for doc in db["PMS_partcosting"].find()
        },
        60,
    )

    unplanned_pipeline = [
        {
            "$match": {
                "process_name": {"$in": machines},
                "createdat": {"$gte": start_date_obj, "$lt": end_date_obj},
            }
        },
        {"$unwind": "$unplanned_downtime"},
        {
            "$group": {
                "_id": {
                    "process": "$process_name",
                    "date": {
                        "$dateToString": {"format": "%Y-%m-%d", "date": "$createdat"}
                    },
                },
                "total": {"$sum": {"$toInt": "$unplanned_downtime.minutes"}},
            }
        },
    ]

    unplanned_data_by_date = {}
    for d in db["PMS_unplanneddowntime"].aggregate(unplanned_pipeline):
        process = d["_id"]["process"]
        date_str = d["_id"]["date"]
        unplanned_data_by_date.setdefault(process, {})[date_str] = d["total"]

    rejected_pipeline = [
        {
            "$match": {
                "timestamp": {"$gte": start_date_obj, "$lt": end_date_obj},
                "machine_id": {"$in": machines},
            }
        },
        {
            "$group": {
                "_id": "$machine_id",
                "total_rejected": {"$sum": "$rejected_count"},
            }
        },
    ]
    rejected_data = {
        d["_id"]: d["total_rejected"]
        for d in db["PCB_Trace"].aggregate(rejected_pipeline)
    }

    trace_pipeline = [
        {
            "$match": {
                "timestamp": {"$gte": start_date_obj, "$lt": end_date_obj},
                "flag": 0,
                "machine_id": {"$in": machines},
            }
        },
        {"$group": {"_id": "$machine_id", "total": {"$sum": "$work_order_count"}}},
    ]
    trace_data = {
        d["_id"]: d["total"] for d in db["PCB_Trace"].aggregate(trace_pipeline)
    }

    mbd_pipeline = [
        {
            "$match": {
                "timestamp": {"$gte": shift_start, "$lt": shift_end},
                "source": {"$in": machines},
                "tag": {
                    "$in": [
                        "TOTAL PART COUNT",
                        "MACHINE CYCLE TIME",
                        "MACHINE CYCLE TIME STATION 1",
                        "MACHINE CYCLE TIME STATION 2",
                        "MACHINE CYCLE TIME STATION 3",
                    ]
                },
            }
        },
        {"$sort": {"timestamp": -1}},
        {
            "$group": {
                "_id": {"source": "$source", "tag": "$tag"},
                "value": {"$first": "$value"},
                "timestamp": {"$first": "$timestamp"},
            }
        },
    ]
    mbd_part_count_map = {}

    for d in db["Mbd"].aggregate(mbd_pipeline):
        source = d["_id"]["source"]
        tag = d["_id"]["tag"]
        value = d.get("value")

        if source not in mbd_part_count_map:
            mbd_part_count_map[source] = {"station_cycle_times": []}

        if tag == "TOTAL PART COUNT":
            try:
                mbd_part_count_map[source]["part_count"] = int(value) if value else 0
            except (ValueError, TypeError):
                mbd_part_count_map[source]["part_count"] = 0

        elif tag == "MACHINE CYCLE TIME":
            try:
                raw_ms = float(value) if value else 0
                print(raw_ms, "ssssssssssssssssss")
                cycle_time_min = (raw_ms / 1000) / 60  # ms → sec → min
                part_count = mbd_part_count_map[source].get("part_count", 0)

                if part_count > 0:
                    avg_cycle_time_min = cycle_time_min / part_count
                else:
                    avg_cycle_time_min = cycle_time_min  # fallback if no parts yet

                # Store seconds form (since rest of code expects seconds)
                mbd_part_count_map[source]["cycle_time"] = round(
                    avg_cycle_time_min * 60, 2
                )
            except (ValueError, TypeError):
                mbd_part_count_map[source]["cycle_time"] = 0

        elif tag.startswith("MACHINE CYCLE TIME STATION"):
            try:
                trimmed_val = int(str(value)[:3]) if value else 0
                mbd_part_count_map[source]["station_cycle_times"].append(trimmed_val)
            except (ValueError, TypeError):
                pass

    # Finalize station-based cycle time if direct one is missing
    for source, data in mbd_part_count_map.items():
        if "cycle_time" not in data:
            station_times = data.get("station_cycle_times", [])
            if station_times:
                avg_cycle = sum(station_times) // len(station_times)
                mbd_part_count_map[source]["cycle_time"] = avg_cycle
            else:
                mbd_part_count_map[source]["cycle_time"] = 0

    cell_docs = cache.get_or_set(
        "cell_docs",
        lambda: list(
            db["PMS_oee_cell"].find(
                {"processes.process.createdAt": {"$gte": shift_start, "$lt": shift_end}}
            )
        ),
        60,
    )

    result = []

    # Determine local "today" in IST for live-data decision
    local_now = datetime.now(IST)
    local_today = local_now.date()

    for machine in machines:
        unplanned_minutes = sum(unplanned_data_by_date.get(machine, {}).values())
        rejected_count = rejected_data.get(machine, 0)
        total_part_count = 0

        ct_minutes = 0.0
        ct_seconds = 0
        api_data_used = False
        logs = []

        mbd_machine_data = mbd_part_count_map.get(machine, {})

        if "part_count" in mbd_machine_data:
            total_part_count = mbd_machine_data["part_count"]
            print(f"📊 Using MBD part count for {machine}: {total_part_count}")

        if "cycle_time" in mbd_machine_data:
            ct_seconds = mbd_machine_data["cycle_time"]
            ct_minutes = round(ct_seconds / 60, 2)
            print(f"⏱ Using MBD cycle time for {machine}: {ct_seconds} seconds")

        # **NEW: Fetch API data if daywise flag is True**
        if start_date_obj.astimezone(IST).date() == local_today:
            # Compute IST shift window (8:00 to next day 8:00)
            start_ist = local_now.replace(hour=8, minute=0, second=0, microsecond=0)
            if local_now.hour < 8:
                start_ist -= timedelta(days=1)
            end_ist = start_ist + timedelta(days=1)

            # Convert IST window to UTC for API query
            shift_start_utc = start_ist.astimezone(timezone.utc)
            shift_end_utc = end_ist.astimezone(timezone.utc)

            api_url = f"http://10.100.5.2:3000/api/v1/equipment/{machine}/monitorings/PartsNum_path1_{machine}/logs"
            params = {
                "start": shift_start_utc.isoformat().replace("+00:00", "Z"),
                "end": shift_end_utc.isoformat().replace("+00:00", "Z"),
            }

            try:
                response = requests.get(
                    api_url,
                    auth=HTTPBasicAuth("OTadmin", "OTadmin@2025"),
                    params=params,
                    timeout=1,
                )
                response.raise_for_status()
                logs_json = response.json()
                logs = logs_json if isinstance(logs_json, list) else []
            except Exception as e:
                print(f"API error for {machine}: {e}")
                logs = []

            # Calculate part count from API logs with baseline tracking
            if logs and not total_part_count:
                processed = []
                for log in logs:
                    ts = log.get("end") or log.get("timestamp") or log.get("start")
                    if not ts:
                        continue
                    try:
                        ts_dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                    except Exception:
                        continue

                    ts_local = ts_dt.astimezone(IST)
                    if not (start_ist <= ts_local < end_ist):
                        continue

                    processed.append(
                        {
                            "timestamp": ts_dt.isoformat(),
                            "value": log.get("value", None),
                        }
                    )

                if processed:
                    sorted_logs = sorted(
                        processed, key=lambda x: x.get("timestamp", "")
                    )
                    total_count = 0
                    baseline = None
                    prev_value = None

                    for log in sorted_logs:
                        raw = log.get("value", None)
                        if raw is None:
                            continue

                        try:
                            if isinstance(raw, (int, float)):
                                current_value = int(raw)
                            else:
                                s = str(raw).strip()
                                if s == "":
                                    continue
                                if "." in s:
                                    current_value = int(float(s))
                                else:
                                    current_value = int(s)
                        except (ValueError, TypeError):
                            continue

                        if baseline is None:
                            baseline = current_value
                            prev_value = current_value
                            continue

                        if current_value < prev_value:
                            # Reset detected: add increment from baseline to reset point
                            total_count += prev_value - baseline
                            baseline = current_value
                            prev_value = current_value
                        else:
                            prev_value = current_value

                    if baseline is not None and prev_value is not None:
                        total_count += prev_value - baseline

                    total_part_count = total_count
                    api_data_used = True
                    print(
                        f"📊 Calculated API part count for {machine}: {total_part_count}"
                    )

            # Calculate cycle time from API logs if needed
            if not ct_seconds and logs:
                valid_logs = []
                for log in logs:
                    ts = log.get("end") or log.get("timestamp")
                    if not ts:
                        continue
                    try:
                        ts_dt = datetime.fromisoformat(
                            ts.replace("Z", "+00:00")
                        ).astimezone(IST)
                    except Exception:
                        continue
                    if start_ist <= ts_dt < end_ist:
                        valid_logs.append(log)

                valid_logs_sorted = sorted(
                    valid_logs, key=lambda x: x.get("timestamp", "")
                )

                cycle_times = []
                for log in valid_logs_sorted:
                    start_ts = log.get("start")
                    end_ts = log.get("end")
                    if not start_ts or not end_ts:
                        continue
                    try:
                        start_dt = datetime.fromisoformat(
                            start_ts.replace("Z", "+00:00")
                        )
                        end_dt = datetime.fromisoformat(end_ts.replace("Z", "+00:00"))
                        cycle_time_sec = (end_dt - start_dt).total_seconds()
                        if cycle_time_sec <= 3:
                            cycle_time_sec *= 60
                        if 1 <= cycle_time_sec <= 3600:
                            cycle_times.append(cycle_time_sec)
                    except Exception as e:
                        print(f"Error parsing timestamps for {machine}: {e}")
                        continue

                if cycle_times:
                    avg_cycle_time = sum(cycle_times) / len(cycle_times)
                    ct_seconds = int(avg_cycle_time)
                    ct_minutes = round(ct_seconds / 60, 2)
                    api_data_used = True
                    print(
                        f"⏱ Calculated API cycle time for {machine}: {ct_seconds} seconds"
                    )

        # **END NEW API FETCH BLOCK**

        if not total_part_count:
            # Get the part count from mbd_part_count_map if available
            mbd_machine_data = mbd_part_count_map.get(machine, {})
            mbd_part_count = (
                mbd_machine_data.get("part_count", 0)
                if isinstance(mbd_machine_data, dict)
                else 0
            )
            total_part_count = mbd_part_count or trace_data.get(machine, 0)

        if not ct_seconds:
            for doc in cell_docs:
                for cell in doc.get("processes", []):
                    for p in cell.get("process", []):
                        if p.get("processName") == machine:
                            ct_str = p.get("cycleTime")
                            if ct_str:
                                try:
                                    m, s = map(int, ct_str.split(":"))
                                    ct_seconds = m * 60 + s
                                    ct_minutes = round(ct_seconds / 60, 2)
                                    break
                                except Exception:
                                    pass
                    if ct_seconds:
                        break
                if ct_seconds:
                    break

        if ct_seconds <= 0:
            ct_seconds = 1
            ct_minutes = round(ct_seconds / 60, 2)

        good_count = max(0, total_part_count - rejected_count)
        total_downtime = unplanned_minutes
        total_runtime = max(0, total_time_minutes - total_downtime)
        planned_machine_time = total_time_minutes

        one_hour = 60 * 60
        output_qty_perhr = (one_hour / ct_seconds) if ct_seconds > 0 else 0

        perday_plannedqty = plant_production_hour * output_qty_perhr

        availability = (
            round((total_runtime / planned_machine_time) * 100, 2)
            if planned_machine_time
            else 0
        )

        performance = (
            round((total_part_count / perday_plannedqty) * 100, 2)
            if perday_plannedqty and total_part_count
            else 0
        )
        quality = (
            round((good_count / total_part_count) * 100, 2) if total_part_count else 0
        )
        overall_oee = round((availability * performance * quality) / 10000, 2)

        downtime_cost = round((total_downtime / 60) * cost_data.get(machine, 0), 2)
        rejection_loss = round(rejected_count * part_cost_data.get(machine, 0), 2)

        result.append(
            {
                "machine": machine,
                "unplanned_downtime": unplanned_minutes,
                "availability": availability,
                "performance": performance,
                "quality": quality,
                "overall_oee": overall_oee,
                "total_count": total_part_count,
                "rejected_count": rejected_count,
                "ideal_runtime": ct_seconds * total_part_count,
                "runtime_minutes": total_runtime,
                "downtime_cost": downtime_cost,
                "revenue_loss_rejection": rejection_loss,
                "cycle_time_minutes": ct_minutes,
                "cycle_time_seconds": ct_seconds,
                "output_qty_perhr": output_qty_perhr,
                "data_source": "API" if api_data_used else "MBD/Trace",
            }
        )

    return result


@shared_task(name="shiftwiseoee", bind=True)
def save_shiftwise_oee(self, shift=None):
    """
    Background task: Save OEE data shiftwise for ALL configured plants automatically.
    Windows are built in Asia/Kolkata then converted to UTC for Mongo/API alignment.
    """
    IST = ZoneInfo("Asia/Kolkata")
    now = datetime.now(IST)

    if shift:
        current_shift = shift
        anchor_date = resolve_shift_anchor_date(shift, now)
    else:
        current_shift, anchor_date = get_shift_from_ist_time(now)

    start_ist, end_ist, total_time_minutes = get_shift_window_ist(
        current_shift, anchor_date
    )

    # Do not save before the shift window ends (e.g. Shift 2 cron must run after 01:00)
    if now < end_ist:
        return (
            f"Skipped shiftwise save — {current_shift} not finished yet "
            f"(ends {end_ist.isoformat()})"
        )

    report_day_start_utc = datetime.combine(
        anchor_date, dtime(0, 0), tzinfo=IST
    ).astimezone(timezone.utc)
    start_date_obj = start_ist.astimezone(timezone.utc)
    end_date_obj = end_ist.astimezone(timezone.utc)

    print(
        f"Shiftwise {current_shift} anchor={anchor_date} "
        f"window IST {start_ist} → {end_ist}"
    )

    for plant_code in settings.PLANT_CODES:
        try:
            db = get_db_connection_machine(plant_code)
            trace_col = "work_order_entry" if plant_code == "034" else "PCB_Trace"

            all_machines = sorted(db["PMS_machine_info"].distinct("machine_name"))
            previous_shift_part_count = {machine: 0 for machine in all_machines}

            shiftwise_collection = db["PMS_shiftwise_oee"]
            prev_shift_name = (
                "Shift 1"
                if current_shift == "Shift 2"
                else ("Shift 2" if current_shift == "Shift 3" else None)
            )
            if prev_shift_name:
                prev_anchor = anchor_date
                if current_shift == "Shift 3":
                    prev_anchor = anchor_date - timedelta(days=1)
                prev_report_date = datetime.combine(
                    prev_anchor, dtime(0, 0), tzinfo=IST
                ).astimezone(timezone.utc)
                for machine in all_machines:
                    previous_shift_data = shiftwise_collection.find_one(
                        {
                            "machine": machine,
                            "date": prev_report_date,
                            "shift": prev_shift_name,
                        }
                    )
                    if previous_shift_data:
                        previous_shift_part_count[machine] = previous_shift_data.get(
                            "total_parts", 0
                        )

            oee_results = calculate_bulk_oee_metrics_day(
                db=db,
                machines=all_machines,
                start_date_obj=start_date_obj,
                end_date_obj=end_date_obj,
                total_time_minutes=total_time_minutes,
                trace_collection=trace_col,
                allow_api_fallback=False,
                use_window_runtime=True,
            )

            shift_collection = db["PMS_shiftwise_oee"]

            for result in oee_results:
                machine = result["machine"]
                current_part_count = result["total_count"]

                if (
                    current_part_count == 0
                    and previous_shift_part_count.get(machine, 0) > 0
                ):
                    result["total_count"] = previous_shift_part_count[machine] + 1

                shift_doc = {
                    "machine": machine,
                    "date": report_day_start_utc,
                    "shift": current_shift,
                    "availability": result["availability"],
                    "performance": result["performance"],
                    "quality": result["quality"],
                    "overall_oee": result["overall_oee"],
                    "total_parts": result["total_count"],
                    "downtime": result["unplanned_downtime"],
                    "runtime_minutes": round(result.get("runtime_minutes", 0), 2),
                    "cycle_time_minutes": result["cycle_time_minutes"],
                    "cycle_time_seconds": result["cycle_time_seconds"],
                    "data_source": result.get("data_source", "No Data"),
                    "business_start": start_ist,
                    "business_end": end_ist,
                    "created_at": datetime.now(IST),
                }

                shift_collection.update_one(
                    {
                        "machine": machine,
                        "date": report_day_start_utc,
                        "shift": current_shift,
                    },
                    {"$set": shift_doc},
                    upsert=True,
                )

                db["PMS_machine_info"].update_one(
                    {"machine_name": machine},
                    {"$set": {"part_count": 0, "cycle_time": 0}},
                )

        except Exception as e:
            print(f"❌ Failed for plant {plant_code}: {e}")

    return f"Shiftwise OEE saved for all plants - Shift: {current_shift}"


@shared_task(name="daywise_oee_old", bind=True)
def save_daywise_oee_old(self):
    """
    DEPRECATED: This task is duplicated and conflicts with core.tasks.save_daywise_oee.
    Use core.tasks.save_daywise_oee instead.
    """
    # Renamed to avoid Celery task name collision
    pass


@shared_task(name="save_wip_daily", bind=True)
def save_wip_daily(self):
    """
    Background task: Save WIP dashboard data daily at 7:57 AM.
    Saves data from today 8 AM to next day 7:57 AM (previous business day).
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
            planned_qty_pre_packing = (
                pre_packing_result[0]["total_qr"] if pre_packing_result else 0
            )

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
                machine_planned_qty = int(plan.get("output_per_day", 0) or 0)
                if not machine_planned_qty:
                    machine_planned_qty = int(
                        plan.get("schedule_qty") or plan.get("total_qty") or 0
                    )

                # Find actual qty
                actual_qty = 0
                for act in machine_actual_data:
                    if act.get("machine") == machine_name:
                        actual_qty = act.get("actual_qty", 0) or 0
                        break

                machine_plan_actual.append(
                    {
                        "machine": machine_name,
                        "planned_qty": machine_planned_qty,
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
                "planned_qty": planned_qty_pre_packing,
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
