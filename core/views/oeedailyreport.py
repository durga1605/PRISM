from collections import defaultdict

from django.shortcuts import redirect, render
from django.contrib import messages
from core.mongo_connection import get_db_connection_machine
from datetime import datetime, timedelta, time as dtime, timezone
from django.http import JsonResponse
from zoneinfo import ZoneInfo

from core.views.machinedashboard import get_planned_actual_qty_map
from core.tasks import merge_daywise_oee_records


def _record_business_window_utc_plan_date(record):
    """
    Return (start_utc, end_utc, plan_date_str) for 08:00–08:00 IST business day,
    using business_start/business_end when present (from daywise save).
    """
    IST = ZoneInfo("Asia/Kolkata")
    bs = record.get("business_start")
    be = record.get("business_end")
    if isinstance(bs, datetime) and isinstance(be, datetime):
        if bs.tzinfo is None:
            bs = bs.replace(tzinfo=IST)
        if be.tzinfo is None:
            be = be.replace(tzinfo=IST)
        plan_d = bs.astimezone(IST).date()
        return (
            bs.astimezone(timezone.utc),
            be.astimezone(timezone.utc),
            plan_d.strftime("%Y-%m-%d"),
        )

    df = record.get("date")
    if isinstance(df, datetime):
        if df.tzinfo is None:
            df = df.replace(tzinfo=IST)
        d = df.astimezone(IST).date()
    elif isinstance(df, str) and len(df) >= 10:
        d = datetime.strptime(df[:10], "%Y-%m-%d").date()
    else:
        return None, None, None

    start_ist = datetime.combine(d, dtime(8, 0), tzinfo=IST)
    end_ist = start_ist + timedelta(days=1)
    return (
        start_ist.astimezone(timezone.utc),
        end_ist.astimezone(timezone.utc),
        d.strftime("%Y-%m-%d"),
    )


def _numeric_or_zero(v):
    if v is None:
        return 0
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _enrich_planned_actual_on_records(records, db, plant_code):
    """
    Fill planned/actual using machine dashboard logic.

    Rows often have planned=0 & actual=0 persisted (Celery wrote keys with no planning
    data) — still recompute so Actual at least follows total_parts / trace like daywise.
    """
    trace_col = "work_order_entry" if plant_code == "034" else "PCB_Trace"
    groups = defaultdict(list)
    for idx, rec in enumerate(records):
        if (
            _numeric_or_zero(rec.get("planned")) != 0
            or _numeric_or_zero(rec.get("actual")) != 0
        ):
            continue
        ss, ee, ps = _record_business_window_utc_plan_date(rec)
        if ss is None or ee is None or not ps:
            continue
        groups[(ss, ee, ps)].append(idx)

    for (ss, ee, ps), indices in groups.items():
        machines = sorted(
            {records[i].get("machine") for i in indices if records[i].get("machine")}
        )
        if not machines:
            continue
        total_by = {
            records[i].get("machine"): int(records[i].get("total_parts") or 0)
            for i in indices
            if records[i].get("machine")
        }
        pa_map = get_planned_actual_qty_map(
            db, machines, ss, ee, ps, trace_col, total_by
        )
        for i in indices:
            m = records[i].get("machine")
            pa = pa_map.get(m, {"planned": 0, "actual": 0})
            records[i]["planned"] = pa["planned"]
            records[i]["actual"] = pa["actual"]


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
                IST = ZoneInfo("Asia/Kolkata")
                if isinstance(mongo_date, datetime):
                    sd = datetime.strptime(start_date, "%Y-%m-%d").date()
                    ed = datetime.strptime(end_date, "%Y-%m-%d").date()
                    start_dt = datetime.combine(sd, dtime(0, 0), tzinfo=IST)
                    end_dt = datetime.combine(ed, dtime(23, 59, 59, 999999), tzinfo=IST)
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
            records = merge_daywise_oee_records(list(machine_report.find(query)))
            _enrich_planned_actual_on_records(records, db, plant_code)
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
                        "planned": r.get("planned") or 0,
                        "actual": r.get("actual") or 0,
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

    # --- Fetch OEE records (merge day + night segments per machine/date) ---
    records = merge_daywise_oee_records(list(machine_report.find(query)))
    _enrich_planned_actual_on_records(records, db, plant_code)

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
                "planned": r.get("planned") or 0,
                "actual": r.get("actual") or 0,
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
