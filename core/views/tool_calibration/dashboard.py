"""Tool calibration dashboard view."""

import json
from calendar import month_abbr
from collections import defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine


def tool_dashboard(request):
    """Tool Dashboard."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    tool_col = db["tool_fixture_master"]
    calib_col = db["tool_calibration_history"]

    today = date.today()
    IST = ZoneInfo("Asia/Kolkata")

    tools = list(tool_col.find())

    # ================= TOOL AND FIXTURE COUNTS =================
    tool_count = sum(1 for t in tools if t.get("type", "").upper() == "TOOL")
    fixture_count = sum(1 for t in tools if t.get("type", "").upper() == "FIXTURE")

    # ================= VENDOR/INHOUSE COUNTS =================
    vendor_tools = sum(
        1
        for t in tools
        if t.get("issued_to") == "VENDOR" and t.get("type", "").upper() == "TOOL"
    )
    inhouse_tools = sum(
        1
        for t in tools
        if t.get("issued_to") == "INHOUSE" and t.get("type", "").upper() == "TOOL"
    )
    vendor_fixtures = sum(
        1
        for t in tools
        if t.get("issued_to") == "VENDOR" and t.get("type", "").upper() == "FIXTURE"
    )
    inhouse_fixtures = sum(
        1
        for t in tools
        if t.get("issued_to") == "INHOUSE" and t.get("type", "").upper() == "FIXTURE"
    )

    # ================= TITLE CARDS =================
    total = len(tools)
    due_soon = 0
    overdue = 0
    scheduled = 0

    for t in tools:
        next_cal = t.get("next_calibration_date")
        # Normalize date objects to datetime with IST timezone at midnight
        if (
            next_cal
            and isinstance(next_cal, date)
            and not isinstance(next_cal, datetime)
        ):
            next_cal = datetime.combine(next_cal, datetime.min.time()).replace(
                tzinfo=IST
            )
        balance = t.get("balance_qty", t.get("calibration_qty", 0))

        if next_cal:
            next_date = next_cal.date()

            if next_date < today or balance <= 0:
                overdue += 1

            elif (next_date - today).days <= 7 or balance <= 50:
                due_soon += 1

            else:
                scheduled += 1
        else:
            scheduled += 1

    completed = calib_col.count_documents({"status": {"$ne": "Rejection"}})
    approved = calib_col.count_documents({"approved_by": {"$exists": True}})
    service = calib_col.count_documents({"status": "Service"})
    rejection = calib_col.count_documents({"status": "Rejection"})

    # ================= 2026 PLAN =================
    year_plan = defaultdict(int)
    for t in tools:
        next_cal = t.get("next_calibration_date")
        if next_cal and next_cal.year == 2026:
            year_plan[next_cal.month] += 1

    year_plan_data = [year_plan.get(i, 0) for i in range(1, 13)]

    # ================= CURRENT MONTH =================
    current_year = today.year
    current_month = today.month

    current_due = 0
    current_over = 0
    current_sched = 0

    for t in tools:
        next_cal = t.get("next_calibration_date")
        # Normalize date objects to datetime with IST timezone at midnight
        if (
            next_cal
            and isinstance(next_cal, date)
            and not isinstance(next_cal, datetime)
        ):
            next_cal = datetime.combine(next_cal, datetime.min.time()).replace(
                tzinfo=IST
            )
        if (
            next_cal
            and next_cal.year == current_year
            and next_cal.month == current_month
        ):
            if next_cal.date() < today:
                current_over += 1
            elif (next_cal.date() - today).days <= 7:
                current_due += 1
            else:
                current_sched += 1

    current_completed = calib_col.count_documents(
        {
            "calibration_date": {
                "$gte": datetime(current_year, current_month, 1),
                "$lt": datetime(current_year, current_month, 28)
                + relativedelta(days=4),
            }
        }
    )

    current_approved = calib_col.count_documents(
        {"approved_at": {"$gte": datetime(current_year, current_month, 1)}}
    )

    current_chart_data = [
        {"name": "Due Soon", "y": current_due},
        {"name": "Over Due", "y": current_over},
        {"name": "Scheduled", "y": current_sched},
        {"name": "Completed", "y": current_completed},
        {"name": "Approved", "y": current_approved},
    ]

    # ================= LAST 12 MONTHS =================
    last_12_labels = []
    scheduled_data = []
    completed_data = []

    for i in range(11, -1, -1):
        d = today - relativedelta(months=i)
        month = d.month
        year = d.year

        label = f"{month_abbr[month]}{str(year)[-2:]}"
        last_12_labels.append(label)

        sch_count = sum(
            1
            for t in tools
            if t.get("next_calibration_date")
            and t["next_calibration_date"].month == month
            and t["next_calibration_date"].year == year
        )

        comp_count = calib_col.count_documents(
            {
                "calibration_date": {
                    "$gte": datetime(year, month, 1),
                    "$lt": datetime(year, month, 28) + relativedelta(days=4),
                }
            }
        )

        scheduled_data.append(sch_count)
        completed_data.append(comp_count)

    context = {
        "total": total,
        "due_soon": due_soon,
        "overdue": overdue,
        "scheduled": scheduled,
        "completed": completed,
        "approved": approved,
        "service": service,
        "rejection": rejection,
        "month_labels": json.dumps(last_12_labels),
        "scheduled_data": json.dumps(scheduled_data),
        "completed_data": json.dumps(completed_data),
        "current_chart_data": json.dumps(current_chart_data),
        "year_plan_data": json.dumps(year_plan_data),
        # Also pass individual current month values for direct use
        "current_due": current_due,
        "current_over": current_over,
        "current_sched": current_sched,
        "current_completed": current_completed,
        "current_approved": current_approved,
        "tool_count": tool_count,
        "fixture_count": fixture_count,
        "vendor_tools": vendor_tools,
        "inhouse_tools": inhouse_tools,
        "vendor_fixtures": vendor_fixtures,
        "inhouse_fixtures": inhouse_fixtures,
    }

    return render(request, "ToolCalibration/tool_calib_dashboard.html", context)
