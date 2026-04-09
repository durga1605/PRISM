from datetime import datetime, date, timedelta
from django.shortcuts import render, redirect
from django.http import JsonResponse
from core.mongo_connection import get_db_connection_machine
import json


def reportdashboard(request):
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
    selected_machine = request.POST.get("machine") or None

    # ---------- DEFAULT TO CURRENT MONTH WHEN EMPTY ----------
    today = date.today()
    first_of_month = today.replace(day=1)
    # get first day of next month then step back one day
    next_month = (first_of_month.replace(day=28) + timedelta(days=4)).replace(day=1)
    last_of_month = next_month - timedelta(days=1)

    if not start_date:
        start_date = first_of_month.strftime("%Y-%m-%d")
    if not end_date:
        end_date = last_of_month.strftime("%Y-%m-%d")

    # prepare datetimes for timestamp-based collections (trace, stroke)
    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
    # make end at end of day for inclusivity
    end_dt = datetime.strptime(end_date, "%Y-%m-%d").replace(
        hour=23, minute=59, second=59
    )

    # ---------- MACHINE FILTER ----------
    if selected_machine:
        trace_match = {
            "$and": [
                {"flag": {"$in": [0, 1]}},
                {
                    "$or": [
                        {"machine_name": selected_machine},
                        {"machine_id": selected_machine},
                    ]
                },
                {"timestamp": {"$gte": start_dt, "$lte": end_dt}},
            ]
        }

        stroke_match = {
            "$and": [
                {
                    "$or": [
                        {"machine_name": selected_machine},
                        {"machine_id": selected_machine},
                    ]
                },
                {"timestamp": {"$gte": start_dt, "$lte": end_dt}},
            ]
        }
        downtime_match = {
            "$and": [
                {
                    "$or": [
                        {"process_name": selected_machine},
                        {"process": selected_machine},
                        {"machine": selected_machine},
                        {"machine_name": selected_machine},
                    ]
                },
                {"date": {"$gte": start_date, "$lte": end_date}},
            ]
        }
    else:
        trace_match = {
            "flag": {"$in": [0, 1]},
            "timestamp": {"$gte": start_dt, "$lte": end_dt},
        }
        stroke_match = {"timestamp": {"$gte": start_dt, "$lte": end_dt}}
        downtime_match = {"date": {"$gte": start_date, "$lte": end_date}}

    # ---------- PRODUCTION ----------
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
            "daily_data": json.dumps(daily_data),
            "downtime_data": json.dumps(downtime_data),
            "downtime_by_reason": json.dumps(downtime_by_reason),
            "start_date": start_date,
            "end_date": end_date,
        },
    )
