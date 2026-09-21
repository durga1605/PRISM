"""Daily Dashboard views — KPI cards and Highcharts panels."""

from datetime import datetime, timedelta, timezone

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.views.mainviews import mongo_login_required

IST = timezone(timedelta(hours=5, minutes=30))


def _display_date(date_str=None):
    """Return (iso_date, display_dd_mm_yyyy)."""
    if date_str:
        try:
            dt = datetime.strptime(date_str, "%Y-%m-%d")
            return dt.strftime("%Y-%m-%d"), dt.strftime("%d-%m-%Y")
        except ValueError:
            pass
    now = datetime.now(IST)
    return now.strftime("%Y-%m-%d"), now.strftime("%d-%m-%Y")


def _sample_payload(display_date):
    """Chart-shaped sample payload matching Daily Dashboard layout."""
    return {
        "date": display_date,
        "activity": {
            "total_machines": 13,
            "missed_checkins": 8,
            "no_workorder": 8,
            "run_time": "23:30 hrs",
            "idle_time": "21:36 hrs",
            "downtime": "18:27 hrs",
        },
        "machine_performance": {
            "run_minutes": 0,
            "idle_minutes": 0,
            "off_minutes": 31,
            "labels": {
                "run": "00 hrs 00 mins Run",
                "idle": "00 hrs 00 mins Idle",
                "off": "00 hrs 31 mins Off Time",
            },
        },
        "production": {
            "total": 10563,
            "categories": ["250t m1", "400t m2", "650t m2", "650t m1", "400t m1"],
            "values": [4541, 2540, 1737, 1048, 597],
        },
        "stroke": {
            "total": 10500,
            "categories": [
                "250t m1",
                "400t m2",
                "650t m2",
                "650t m1",
                "400t m1",
                "400t m4",
                "320t s2",
                "710 t",
            ],
            "values": [4541, 2677, 1737, 1048, 597, 0, 0, 0],
        },
        "machine_downtime": {
            "total_label": "18h 26m",
            "categories": ["400T M2", "650T M2", "400T M1", "250T M1", "650T M1"],
            "values_minutes": [378, 271, 241, 133, 83],
            "labels": ["6h 18m", "4h 31m", "4h 1m", "2h 13m", "1h 23m"],
        },
        "per_day_machine": {
            "subtitle": "All Machine",
            "categories": [
                "400T M4 - 9h 1m",
                "250T M1 - 9h 1m",
                "400T M1 - 9h 1m",
                "650T M1 - 9h 1m",
                "650T M2 - 9h 1m",
                "400T M2 - 9h 1m",
            ],
            "series": [
                {
                    "name": "Run Time",
                    "color": "#22c55e",
                    "data": [0, 0, 0, 0, 16, 0],
                    "labels": ["", "", "", "", "0h 16m", ""],
                },
                {
                    "name": "Idle Time",
                    "color": "#eab308",
                    "data": [16, 0, 0, 0, 0, 0],
                    "labels": ["0h 16m", "", "", "", "", ""],
                },
                {
                    "name": "Off Time",
                    "color": "#ef4444",
                    "data": [0, 0, 0, 0, 0, 0],
                    "labels": ["", "", "", "", "", ""],
                },
                {
                    "name": "Total Off Time",
                    "color": "#3b82f6",
                    "data": [525, 541, 541, 541, 525, 541],
                    "labels": [
                        "8h 45m",
                        "9h 1m",
                        "9h 1m",
                        "9h 1m",
                        "8h 45m",
                        "9h 1m",
                    ],
                },
            ],
        },
        "downtime_employee": {
            "total_label": "18h 26m",
            "categories": [
                "K GUNASEELAN 8h 52m",
                "SUVITHA K 4h 31m",
                "RAJKUMAR 4h 1m",
                "BALAMURUGAN 1h 2m",
            ],
            "reasons": [
                "Coil Change",
                "Tool Setting",
                "Mechanical Breakdown",
                "Waiting for Inspection",
                "Tool Trouble",
                "Lunch Time",
                "Cleaning",
                "Tea Time",
                "Development Time",
                "Waiting for Operator",
                "Coil Loading",
                "Power Cut",
                "Electrical Breakdown",
            ],
            "series": [
                {
                    "name": "Coil Change",
                    "color": "#f97316",
                    "data": [264, 0, 0, 0],
                },
                {
                    "name": "Tool Setting",
                    "color": "#22c55e",
                    "data": [45, 0, 30, 0],
                },
                {
                    "name": "Mechanical Breakdown",
                    "color": "#a855f7",
                    "data": [0, 0, 90, 0],
                },
                {
                    "name": "Waiting for Inspection",
                    "color": "#06b6d4",
                    "data": [20, 0, 0, 0],
                },
                {
                    "name": "Tool Trouble",
                    "color": "#ef4444",
                    "data": [80, 120, 0, 0],
                },
                {
                    "name": "Lunch Time",
                    "color": "#84cc16",
                    "data": [30, 30, 30, 30],
                },
                {
                    "name": "Cleaning",
                    "color": "#eab308",
                    "data": [15, 0, 15, 0],
                },
                {
                    "name": "Tea Time",
                    "color": "#14b8a6",
                    "data": [15, 15, 15, 15],
                },
                {
                    "name": "Development Time",
                    "color": "#6366f1",
                    "data": [40, 60, 0, 0],
                },
                {
                    "name": "Waiting for Operator",
                    "color": "#ec4899",
                    "data": [10, 20, 40, 17],
                },
                {
                    "name": "Coil Loading",
                    "color": "#8b5cf6",
                    "data": [5, 0, 10, 0],
                },
                {
                    "name": "Power Cut",
                    "color": "#64748b",
                    "data": [0, 16, 0, 0],
                },
                {
                    "name": "Electrical Breakdown",
                    "color": "#0ea5e9",
                    "data": [8, 0, 11, 0],
                },
            ],
        },
        "downtime_reason": {
            "total_label": "18h 26m",
            "categories": [
                "Coil Change",
                "Tool Trouble",
                "Development Time",
                "Mechanical Breakdown",
                "Tool Setting",
                "Waiting for Operator",
                "Waiting for Inspection",
                "Lunch Time",
                "Tea Time",
                "Cleaning",
                "Coil Loading",
                "Electrical Breakdown",
                "Power Cut",
            ],
            "values_minutes": [264, 162, 141, 90, 75, 62, 45, 40, 35, 30, 25, 22, 16],
            "labels": [
                "4h 24m",
                "2h 42m",
                "2h 21m",
                "1h 30m",
                "1h 15m",
                "1h 2m",
                "0h 45m",
                "0h 40m",
                "0h 35m",
                "0h 30m",
                "0h 25m",
                "0h 22m",
                "0h 16m",
            ],
        },
    }


@mongo_login_required
def daily_dashboard_page(request):
    """Render Daily Dashboard page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    iso_date, display_date = _display_date()
    return render(
        request,
        "DailyDashboard/daily_dashboard.html",
        {
            "default_date": iso_date,
            "display_date": display_date,
            "plant_code": plant_code,
        },
    )


@mongo_login_required
@require_GET
def daily_dashboard_api(request):
    """JSON payload for Daily Dashboard charts."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    iso_date, display_date = _display_date(request.GET.get("date"))
    payload = _sample_payload(display_date)
    payload["iso_date"] = iso_date
    payload["plant_code"] = plant_code
    return JsonResponse(payload)
