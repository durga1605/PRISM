"""
Shift utility — DB-driven shift windows.

All shift timings come from MongoDB (PMS_shift_config).
No hardcoded times here.
"""

from datetime import datetime
from datetime import time as dtime
from datetime import timedelta
from zoneinfo import ZoneInfo

from core.mongo_connection import get_db_connection_machine

IST = ZoneInfo("Asia/Kolkata")
SHIFT_COLLECTION = "PMS_shift_config"

# --- Default shifts seeded on first use ---
_DEFAULT_SHIFTS = [
    {
        "name": "Shift 1",
        "start_time": "08:00",
        "end_time": "16:30",
        "shift_type": "Working Shift",
        "display_order": 1,
        "is_active": True,
    },
    {
        "name": "Shift 2",
        "start_time": "16:30",
        "end_time": "01:00",
        "shift_type": "Working Shift",
        "display_order": 2,
        "is_active": True,
    },
    {
        "name": "Shift 3",
        "start_time": "01:00",
        "end_time": "08:00",
        "shift_type": "Working Shift",
        "display_order": 3,
        "is_active": True,
    },
]


def _parse_time(t_str):
    """'HH:MM' → time object."""
    h, m = (int(x) for x in str(t_str).strip().split(":"))
    return dtime(h, m)


def _duration_minutes(start: dtime, end: dtime) -> int:
    """Overnight-safe duration in minutes."""
    s = start.hour * 60 + start.minute
    e = end.hour * 60 + end.minute
    if e <= s:
        e += 1440  # next day
    return e - s


def _seed_defaults(db):
    """Insert default shifts when collection is empty."""
    col = db[SHIFT_COLLECTION]
    if col.count_documents({}) == 0:
        from datetime import timezone

        now = datetime.now(timezone.utc)
        for s in _DEFAULT_SHIFTS:
            col.insert_one({**s, "created_at": now, "updated_at": now})


def get_active_shifts(plant_code):
    """
    Return list of active shift dicts sorted by display_order.
    Each dict: name, start_time, end_time, shift_type, display_order, is_active.
    """
    db = get_db_connection_machine(plant_code)
    _seed_defaults(db)
    col = db[SHIFT_COLLECTION]
    docs = list(col.find({"is_active": True}, {"_id": 0}).sort("display_order", 1))
    return docs


def get_all_shifts(plant_code):
    """Return all shifts (including inactive) sorted by display_order."""
    db = get_db_connection_machine(plant_code)
    _seed_defaults(db)
    col = db[SHIFT_COLLECTION]
    return list(col.find({}, {"_id": 0}).sort("display_order", 1))


def get_shift_windows_for_day(business_day, plant_code):
    """
    Return list of (name, start_datetime_ist, end_datetime_ist) for a business day.
    Overnight shifts span into next calendar day.
    """
    shifts = get_active_shifts(plant_code)
    windows = []
    next_day = business_day + timedelta(days=1)

    for shift in shifts:
        start_t = _parse_time(shift["start_time"])
        end_t = _parse_time(shift["end_time"])

        # Determine which calendar dates to use
        start_dt = datetime.combine(business_day, start_t, tzinfo=IST)
        if end_t <= start_t:
            # Overnight: end is on next calendar day
            end_dt = datetime.combine(next_day, end_t, tzinfo=IST)
        else:
            end_dt = datetime.combine(business_day, end_t, tzinfo=IST)

        windows.append((shift["name"], start_dt, end_dt))

    return windows


def get_current_shift(plant_code):
    """
    Return (shift_name, business_date) for the current IST moment.
    business_date = the date when the "day" started (first shift start).
    Returns (None, None) if no active shifts.
    """
    shifts = get_active_shifts(plant_code)
    if not shifts:
        return None, None

    now_ist = datetime.now(IST)
    current_t = now_ist.time()
    today = now_ist.date()
    yesterday = today - timedelta(days=1)

    # Build windows for today and yesterday (overnight shifts may belong to yesterday)
    for biz_day in (yesterday, today):
        for shift in shifts:
            start_t = _parse_time(shift["start_time"])
            end_t = _parse_time(shift["end_time"])

            start_dt = datetime.combine(biz_day, start_t, tzinfo=IST)
            if end_t <= start_t:
                end_dt = datetime.combine(
                    biz_day + timedelta(days=1), end_t, tzinfo=IST
                )
            else:
                end_dt = datetime.combine(biz_day, end_t, tzinfo=IST)

            if start_dt <= now_ist < end_dt:
                return shift["name"], biz_day

    return None, None


def get_shift_by_datetime(dt_ist, plant_code):
    """
    Return (shift_name, business_date) for a given IST datetime.
    dt_ist must be timezone-aware (IST).
    """
    shifts = get_active_shifts(plant_code)
    if not shifts:
        return None, None

    cal_day = dt_ist.date()
    yesterday = cal_day - timedelta(days=1)

    for biz_day in (yesterday, cal_day):
        for shift in shifts:
            start_t = _parse_time(shift["start_time"])
            end_t = _parse_time(shift["end_time"])

            start_dt = datetime.combine(biz_day, start_t, tzinfo=IST)
            if end_t <= start_t:
                end_dt = datetime.combine(
                    biz_day + timedelta(days=1), end_t, tzinfo=IST
                )
            else:
                end_dt = datetime.combine(biz_day, end_t, tzinfo=IST)

            if start_dt <= dt_ist < end_dt:
                return shift["name"], biz_day

    return None, None


def get_shift_window(shift_name, business_day, plant_code):
    """
    Return (start_ist, end_ist) for a named shift on a given business_day.
    Returns (None, None) if shift not found.
    """
    shifts = get_active_shifts(plant_code)
    for shift in shifts:
        if shift["name"] == shift_name:
            start_t = _parse_time(shift["start_time"])
            end_t = _parse_time(shift["end_time"])
            start_dt = datetime.combine(business_day, start_t, tzinfo=IST)
            if end_t <= start_t:
                end_dt = datetime.combine(
                    business_day + timedelta(days=1), end_t, tzinfo=IST
                )
            else:
                end_dt = datetime.combine(business_day, end_t, tzinfo=IST)
            return start_dt, end_dt
    return None, None
