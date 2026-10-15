"""ELCO stroke dashboard backed by press_data."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.utility.shift_utils import get_shift_windows_for_business_day
from core.views.mainviews import mongo_login_required
from core.views.pressmachine.wo_utils import calendar_today, mongo_field_bounds

COLLECTION = "press_data"
IST = ZoneInfo("Asia/Kolkata")
MAX_RANGE_DAYS = 31


def _parse_date(value: str | None, default: date) -> date:
    if not value:
        return default
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError("Dates must use YYYY-MM-DD format.") from exc


def _range_bounds(
    from_date: date, to_date: date, plant_code: str, db: Any
) -> tuple[datetime, datetime, list[tuple[str, datetime, datetime]]]:
    """Load configured shift windows and resolve Shift 1 start to Shift 3 end."""
    windows = []
    first_day = []
    last_day = []
    current = from_date
    while current <= to_date:
        day_windows = get_shift_windows_for_business_day(current, plant_code, db=db)
        if current == from_date:
            first_day = day_windows
        if current == to_date:
            last_day = day_windows
        windows.extend(day_windows)
        current += timedelta(days=1)

    if len(first_day) < 1 or len(last_day) < 3:
        raise ValueError("ELCO dashboard needs Shift 1 and Shift 3 configured.")
    start = first_day[0][1]
    end = last_day[2][2]
    if end <= start:
        raise ValueError("Configured Shift 3 end must be after Shift 1 start.")
    return first_day[0][1], last_day[2][2], windows


def _machine_match(match: dict[str, Any], machine_name: str) -> dict[str, Any]:
    if not machine_name:
        return match
    return {"$and": [match, {"machine_name": machine_name}]}


def _to_ist(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=IST)
    return value.astimezone(IST)


def _counter_value(value: Any) -> int | None:
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError, OverflowError):
        return None


def _build_payload(
    db: Any,
    from_date: date,
    to_date: date,
    plant_code: str,
    machine_name: str,
) -> dict[str, Any]:
    if to_date < from_date:
        raise ValueError("End date must be on or after start date.")
    if (to_date - from_date).days > MAX_RANGE_DAYS:
        raise ValueError(f"Date range cannot exceed {MAX_RANGE_DAYS + 1} days.")

    start, end, shift_windows = _range_bounds(from_date, to_date, plant_code, db)
    collection = db[COLLECTION]
    range_match = _machine_match(
        mongo_field_bounds(start, end, "end_time"), machine_name
    )
    records = collection.find(
        range_match,
        {
            "_id": 1,
            "machine_name": 1,
            "end_time": 1,
            "stroke_count": 1,
        },
    ).sort([("end_time", 1), ("_id", 1)])

    shift_names = [name for name, _, _ in shift_windows]
    shift_totals: dict[str, int] = {name: 0 for name in shift_names}
    hourly_totals: dict[int, int] = defaultdict(int)
    minute_totals: dict[datetime, int] = defaultdict(int)
    latest_counts: dict[str, int] = {}
    reading_count = 0

    for row in records:
        name = str(row.get("machine_name") or "").strip()
        timestamp = _to_ist(row.get("end_time"))
        current_count = _counter_value(row.get("stroke_count"))
        if not name or timestamp is None or current_count is None:
            continue

        reading_count += 1
        latest_counts[name] = current_count
        shift_name = next(
            (
                shift
                for shift, shift_start, shift_end in shift_windows
                if shift_start <= timestamp < shift_end
            ),
            "Unassigned",
        )
        shift_totals[shift_name] = shift_totals.get(shift_name, 0) + current_count
        hourly_totals[timestamp.hour] += current_count
        minute = timestamp.replace(second=0, microsecond=0)
        minute_totals[minute] += current_count

    minute_data = [
        [int(moment.timestamp() * 1000), count]
        for moment, count in sorted(minute_totals.items())
    ]
    total_strokes = sum(minute_totals.values())
    duration_minutes = int((end - start).total_seconds() // 60)

    return {
        "machines": sorted(
            name
            for name in collection.distinct("machine_name")
            if isinstance(name, str) and name.strip()
        ),
        "selected_machine": machine_name,
        "total_stroke_count": total_strokes,
        "latest_stroke_count": sum(latest_counts.values()),
        "reading_count": reading_count,
        "day_timing": {
            "start": start.strftime("%Y-%m-%d %H:%M"),
            "end": end.strftime("%Y-%m-%d %H:%M"),
            "duration_minutes": duration_minutes,
        },
        "shift_chart": {
            "categories": list(shift_totals),
            "values": list(shift_totals.values()),
        },
        "hourly_chart": {
            "categories": [f"{hour:02d}:00" for hour in range(24)],
            "values": [hourly_totals.get(hour, 0) for hour in range(24)],
        },
        "minute_chart": minute_data,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
    }


@mongo_login_required
def elco_dashboard_page(request):
    """Render ELCO stroke dashboard."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    today = calendar_today().isoformat()
    return render(
        request,
        "pressmachine/elco_dashboard.html",
        {"default_date": today},
    )


@mongo_login_required
@require_GET
def elco_dashboard_api(request):
    """Return stroke totals and chart data for ELCO dashboard."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    default_date = calendar_today()
    try:
        from_date = _parse_date(request.GET.get("start_date"), default_date)
        to_date = _parse_date(request.GET.get("end_date"), default_date)
        machine_name = (request.GET.get("machine_name") or "").strip()
        db = get_db_connection_machine(plant_code)
        payload = _build_payload(db, from_date, to_date, plant_code, machine_name)
        return JsonResponse(payload)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)
