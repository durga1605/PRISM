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

    bd = record.get("business_date")
    if isinstance(bd, str) and len(bd) >= 10:
        d = datetime.strptime(bd[:10], "%Y-%m-%d").date()
    else:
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


def _row_has_meaningful_data(record):
    return (
        float(record.get("overall_oee") or 0) > 0
        or int(record.get("total_parts") or 0) > 0
        or int(record.get("actual") or 0) > 0
        or int(record.get("planned") or 0) > 0
        or float(record.get("downtime") or 0) > 0
    )


def _numeric_or_zero(v):
    if v is None:
        return 0
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _format_date_for_display(date_field, business_date_label=None):
    if isinstance(business_date_label, str) and len(business_date_label) >= 10:
        return business_date_label[:10]
    if isinstance(date_field, datetime):
        if date_field.tzinfo:
            return date_field.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d")
        return date_field.strftime("%Y-%m-%d")
    if isinstance(date_field, str) and len(date_field) >= 10:
        return date_field[:10]
    return date_field


def _records_to_oee_results(records):
    """Map Mongo rows to UI payload (one row per machine per business day)."""
    out = []
    for r in records:
        date_field = r.get("date")
        date_str = _format_date_for_display(date_field, r.get("business_date"))
        created_at = r.get("created_at")
        if date_str:
            created_at_str = date_str
        elif isinstance(created_at, datetime):
            created_at_str = created_at.isoformat()
        else:
            created_at_str = created_at

        out.append(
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
    return out


def _business_date_query(start_date, end_date, mongo_date):
    """
    Filter by production business day (e.g. 21-May).
    New rows: `business_date` string + `date` at 08:00 IST.
    Legacy rows: `date` at midnight IST.
    """
    IST = ZoneInfo("Asia/Kolkata")
    sd = datetime.strptime(start_date, "%Y-%m-%d").date()
    ed = datetime.strptime(end_date, "%Y-%m-%d").date()
    clauses = [{"business_date": {"$gte": start_date, "$lte": end_date}}]
    if isinstance(mongo_date, datetime):
        start_8 = datetime.combine(sd, dtime(8, 0), tzinfo=IST)
        end_8 = datetime.combine(ed, dtime(8, 0), tzinfo=IST)
        start_0 = datetime.combine(sd, dtime(0, 0), tzinfo=IST)
        end_legacy = datetime.combine(ed, dtime(23, 59, 59, 999999), tzinfo=IST)
        clauses.append({"date": {"$gte": start_8, "$lte": end_8}})
        clauses.append({"date": {"$gte": start_0, "$lte": end_legacy}})
    else:
        clauses.append({"date": {"$gte": start_date, "$lte": end_date}})
    return {"$or": clauses}


def _enrich_planned_actual_on_records(records, db, plant_code):
    """
    Fill planned/actual using machine dashboard logic.

    Rows often have planned=0 & actual=0 persisted (Celery wrote keys with no planning
    data) — still recompute so Actual at least follows total_parts / trace like daywise.
    """
    trace_col = "work_order_entry" if plant_code == "034" else "PCB_Trace"
    groups = defaultdict(list)
    for idx, rec in enumerate(records):
        if _numeric_or_zero(rec.get("planned")) != 0:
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
            db,
            machines,
            ss,
            ee,
            ps,
            trace_col,
            total_by,
            plant_code=plant_code,
        )
        for i in indices:
            m = records[i].get("machine")
            pa = pa_map.get(m, {"planned": 0, "actual": 0})
            if _numeric_or_zero(records[i].get("planned")) == 0:
                records[i]["planned"] = pa["planned"]
            # Actual always follows OEE part count (same as machine dashboard)
            tp = int(records[i].get("total_parts") or 0)
            if tp > 0:
                records[i]["actual"] = tp
            elif _numeric_or_zero(records[i].get("actual")) == 0:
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
                query.update(_business_date_query(start_date, end_date, mongo_date))
            except Exception as e:
                print("Date filter error:", e)

        if selected_machine:
            query["machine"] = selected_machine

        if selected_shift:
            query["shift"] = selected_shift

        # If this is an AJAX request, return JSON (for client-side filtering)
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            records = merge_daywise_oee_records(list(machine_report.find(query)))
            records = [r for r in records if _row_has_meaningful_data(r)]
            _enrich_planned_actual_on_records(records, db, plant_code)
            return JsonResponse({"oee_results": _records_to_oee_results(records)})

    else:
        yesterday = (datetime.now(ZoneInfo("Asia/Kolkata")) - timedelta(days=1)).date()
        yesterday_str = yesterday.strftime("%Y-%m-%d")
        query.update(_business_date_query(yesterday_str, yesterday_str, mongo_date))
        start_date = end_date = yesterday_str

    records = merge_daywise_oee_records(list(machine_report.find(query)))
    records = [r for r in records if _row_has_meaningful_data(r)]
    _enrich_planned_actual_on_records(records, db, plant_code)
    oee_results = _records_to_oee_results(records)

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
