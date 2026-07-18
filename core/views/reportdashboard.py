"""Package/module `core.views.reportdashboard`."""

import json
from datetime import date, datetime, timedelta

from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine


def reportdashboard(request):  # pylint: disable=too-many-statements
    """Reportdashboard."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    trace_col = db["PCB_Trace"]
    stroke_col = db["work_order_entry"]
    downtime_col = db["PMS_unplanneddowntime"]
    machine_col = db["PMS_machine_info"]

    machines = list(
        machine_col.find({"status": "Active"}, {"_id": 0, "machine_name": 1})
    )

    start_date = request.POST.get("start_date") or None
    end_date = request.POST.get("end_date") or None
    start_time = request.POST.get("start_time") or "00:00"
    end_time = request.POST.get("end_time") or "23:59"
    selected_shift = request.POST.get("shift") or None
    selected_machine = request.POST.get("machine") or None

    # ---------- SHIFT TIMING OVERRIDE ----------
    if selected_shift:
        if selected_shift == "1":  # Shift 1: 8:00 AM - 4:29 PM
            start_time = "08:00"
            end_time = "16:29"
        elif selected_shift == "2":  # Shift 2: 4:30 PM - 12:59 AM
            start_time = "16:30"
            end_time = "23:59"
        elif selected_shift == "3":  # Shift 3: 1:00 AM - 7:59 AM
            start_time = "01:00"
            end_time = "07:59"
    # ---------- DEFAULT TO CURRENT MONTH WHEN EMPTY ----------
    today = date.today()
    first_of_month = today.replace(day=1)
    next_month = (first_of_month.replace(day=28) + timedelta(days=4)).replace(day=1)
    last_of_month = next_month - timedelta(days=1)

    if not start_date:
        start_date = first_of_month.strftime("%Y-%m-%d")
    if not end_date:
        end_date = last_of_month.strftime("%Y-%m-%d")

    # ---------- BUILD DATE LIST ----------
    start_dt_obj = datetime.strptime(start_date, "%Y-%m-%d")
    end_dt_obj = datetime.strptime(end_date, "%Y-%m-%d")
    date_list = []
    current = start_dt_obj
    while current <= end_dt_obj:
        date_list.append(current.strftime("%Y-%m-%d"))
        current += timedelta(days=1)

    # ---------- SHIFT TIME RANGE FUNCTION ----------
    def get_shift_time_range(date_str, shift):
        """Get Shift Time Range."""
        if shift == "1":  # 8:00 AM - 4:29 PM (same day)
            return (
                datetime.strptime(f"{date_str} 08:00", "%Y-%m-%d %H:%M"),
                datetime.strptime(f"{date_str} 16:29", "%Y-%m-%d %H:%M"),
            )
        if shift == "2":  # 4:30 PM - 12:59 AM (crosses to next day)
            return (
                datetime.strptime(f"{date_str} 16:30", "%Y-%m-%d %H:%M"),
                datetime.strptime(f"{date_str} 23:59", "%Y-%m-%d %H:%M")
                + timedelta(days=1),
            )
        if shift == "3":  # 1:00 AM - 7:59 AM
            return (
                datetime.strptime(f"{date_str} 01:00", "%Y-%m-%d %H:%M"),
                datetime.strptime(f"{date_str} 07:59", "%Y-%m-%d %H:%M"),
            )
        # No shift - use manual time inputs
        return (
            datetime.strptime(f"{date_str} {start_time}", "%Y-%m-%d %H:%M"),
            datetime.strptime(f"{date_str} {end_time}", "%Y-%m-%d %H:%M"),
        )

    # ---------- GET OVERALL RANGE FOR MACHINE FILTER ----------
    if selected_shift:
        first_range = get_shift_time_range(start_date, selected_shift)
        last_range = get_shift_time_range(end_date, selected_shift)
        overall_start_dt = first_range[0]
        overall_end_dt = last_range[1]
    else:
        overall_start_dt = datetime.strptime(
            f"{start_date} {start_time}", "%Y-%m-%d %H:%M"
        )
        overall_end_dt = datetime.strptime(f"{end_date} {end_time}", "%Y-%m-%d %H:%M")

    # ---------- MACHINE FILTER ----------
    def build_machine_or_filter():
        """Build Machine Or Filter."""
        if selected_machine:
            return [
                {"machine_name": selected_machine},
                {"machine_id": selected_machine},
            ]
        return []

    machine_or = build_machine_or_filter()

    # ---------- PRODUCTION ----------
    if selected_shift:
        prod = []
        for dt in date_list:
            shift_start, shift_end = get_shift_time_range(dt, selected_shift)
            match = {
                "flag": {"$in": [0, 1]},
                "timestamp": {"$gte": shift_start, "$lte": shift_end},
            }
            if machine_or:
                match["$or"] = machine_or
            result = list(
                trace_col.aggregate(
                    [
                        {"$match": match},
                        {
                            "$group": {
                                "_id": {"date": dt},
                                "total_production": {"$sum": "$work_order_count"},
                                "total_rejected": {"$sum": "$rejected_count"},
                            }
                        },
                    ]
                )
            )
            prod.extend(result)
        prod.sort(key=lambda x: x["_id"]["date"])
    else:
        trace_match = {
            "flag": {"$in": [0, 1]},
            "timestamp": {"$gte": overall_start_dt, "$lte": overall_end_dt},
        }
        if machine_or:
            trace_match["$or"] = machine_or

        prod = list(
            trace_col.aggregate(
                [
                    {"$match": trace_match},
                    {
                        "$group": {
                            "_id": {
                                "date": {
                                    "$dateToString": {
                                        "format": "%Y-%m-%d",
                                        "date": "$timestamp",
                                    }
                                }
                            },
                            "total_production": {"$sum": "$work_order_count"},
                            "total_rejected": {"$sum": "$rejected_count"},
                        }
                    },
                    {"$sort": {"_id.date": 1}},
                ]
            )
        )

    # ---------- STROKE ----------
    if selected_shift:
        stroke = []
        for dt in date_list:
            shift_start, shift_end = get_shift_time_range(dt, selected_shift)
            match = {"timestamp": {"$gte": shift_start, "$lte": shift_end}}
            if machine_or:
                match["$or"] = machine_or
            result = list(
                stroke_col.aggregate(
                    [
                        {"$match": match},
                        {
                            "$group": {
                                "_id": {"date": dt},
                                "total_stroke": {"$sum": "$stroke_count"},
                            }
                        },
                    ]
                )
            )
            stroke.extend(result)
        stroke.sort(key=lambda x: x["_id"]["date"])
    else:
        stroke_match = {"timestamp": {"$gte": overall_start_dt, "$lte": overall_end_dt}}
        if machine_or:
            stroke_match["$or"] = machine_or
        stroke = list(
            stroke_col.aggregate(
                [
                    {"$match": stroke_match},
                    {
                        "$group": {
                            "_id": {
                                "date": {
                                    "$dateToString": {
                                        "format": "%Y-%m-%d",
                                        "date": "$timestamp",
                                    }
                                }
                            },
                            "total_stroke": {"$sum": "$stroke_count"},
                        }
                    },
                    {"$sort": {"_id.date": 1}},
                ]
            )
        )

    # ---------- MERGE ----------
    date_map = {}

    for d in prod:
        date_map[d["_id"]["date"]] = {
            "total_production": d["total_production"],
            "total_rejected": d["total_rejected"],
            "total_stroke": 0,
        }

    for s in stroke:
        date_map.setdefault(
            s["_id"]["date"],
            {"total_production": 0, "total_rejected": 0, "total_stroke": 0},
        )["total_stroke"] = s["total_stroke"]

    daily_data = [{"_id": {"date": k}, **v} for k, v in sorted(date_map.items())]

    # ---------- DOWNTIME ----------
    downtime_match = {"date": {"$gte": start_date, "$lte": end_date}}
    if selected_machine:
        downtime_match["$or"] = [
            {"process_name": selected_machine},
            {"process": selected_machine},
            {"machine": selected_machine},
            {"machine_name": selected_machine},
        ]

    downtime_data = list(
        downtime_col.aggregate(
            [
                {"$match": downtime_match},
                {"$unwind": "$unplanned_downtime"},
                {
                    "$group": {
                        "_id": {"date": "$date"},
                        "total_downtime_minutes": {
                            "$sum": "$unplanned_downtime.minutes"
                        },
                    }
                },
                {"$sort": {"_id.date": 1}},
            ]
        )
    )

    downtime_by_reason = list(
        downtime_col.aggregate(
            [
                {"$match": downtime_match},
                {"$unwind": "$unplanned_downtime"},
                {
                    "$group": {
                        "_id": {
                            "date": "$date",
                            "machine": "$machine_name",
                            "code": "$unplanned_downtime.code_group",
                            "text": "$unplanned_downtime.short_text",
                        },
                        "total_minutes": {"$sum": "$unplanned_downtime.minutes"},
                    }
                },
                {
                    "$project": {
                        "date": "$_id.date",
                        "machine_name": "$_id.machine",
                        "reason_name": {
                            "$cond": [
                                {"$eq": ["$_id.text", ""]},
                                "$_id.code",
                                {"$concat": ["$_id.code", " - ", "$_id.text"]},
                            ]
                        },
                        "total_minutes": 1,
                    }
                },
                {"$sort": {"date": 1, "total_minutes": -1}},
            ]
        )
    )

    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse(
            {
                "daily_data": daily_data,
                "downtime_data": downtime_data,
                "downtime_by_reason": downtime_by_reason,
            }
        )

    return render(
        request,
        "Machinedashboard/reportdashboard.html",
        {
            "machines": machines,
            "selected_machine": selected_machine,
            "selected_shift": selected_shift,
            "daily_data": json.dumps(daily_data),
            "downtime_data": json.dumps(downtime_data),
            "downtime_by_reason": json.dumps(downtime_by_reason),
            "start_date": start_date,
            "end_date": end_date,
            "start_time": start_time,
            "end_time": end_time,
        },
    )
