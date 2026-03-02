from celery import shared_task
from datetime import datetime, timedelta, timezone, time as dtime
from zoneinfo import ZoneInfo
from django.conf import settings
from core.mongo_connection import get_db_connection_machine
from core.views.machinedashboard import calculate_bulk_oee_metrics_day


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
