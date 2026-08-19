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
    docs = list(
        col.find({"is_active": {"$ne": False}}, {"_id": 0}).sort("display_order", 1)
    )
    if not docs:
        docs = list(col.find({}, {"_id": 0}).sort("display_order", 1))
    return docs


def get_all_shifts(plant_code):
    """Return all shifts (including inactive) sorted by display_order."""
    db = get_db_connection_machine(plant_code)
    _seed_defaults(db)
    col = db[SHIFT_COLLECTION]
    return list(col.find({}, {"_id": 0}).sort("display_order", 1))


def _shift1_start_time(plant_code):
    """IST time when Shift 1 (first active shift) begins."""
    shifts = []
    if plant_code:
        try:
            shifts = get_active_shifts(plant_code)
        except Exception:
            shifts = []
    if shifts:
        return _parse_time(shifts[0]["start_time"])
    return dtime(8, 0)  # fallback only when DB empty


def get_daily_window(business_day, plant_code):
    """
    Return (start_ist, end_ist, duration_minutes) for production/business day D.

    Daily Start = Shift 1 start on D-1
    Daily End   = Shift 1 start on D  (exclusive upper bound for queries)
    """
    shift1_start = _shift1_start_time(plant_code)
    start = datetime.combine(business_day - timedelta(days=1), shift1_start, tzinfo=IST)
    end = datetime.combine(business_day, shift1_start, tzinfo=IST)
    duration = int((end - start).total_seconds() // 60)
    return start, end, duration


def get_business_day(dt_ist, plant_code):
    """
    Map an IST-aware datetime to its production/business day label (date).

    Business day D covers [Shift1 start on D-1, Shift1 start on D).
    """
    if dt_ist.tzinfo is None:
        dt_ist = dt_ist.replace(tzinfo=IST)
    else:
        dt_ist = dt_ist.astimezone(IST)

    cal_day = dt_ist.date()
    shift1_start = _shift1_start_time(plant_code)

    window_start = datetime.combine(
        cal_day - timedelta(days=1), shift1_start, tzinfo=IST
    )
    window_end = datetime.combine(cal_day, shift1_start, tzinfo=IST)
    if window_start <= dt_ist < window_end:
        return cal_day

    next_start = window_end
    next_end = datetime.combine(cal_day + timedelta(days=1), shift1_start, tzinfo=IST)
    if next_start <= dt_ist < next_end:
        return cal_day + timedelta(days=1)

    return cal_day


def get_shift_windows_for_business_day(business_day, plant_code):
    """
    Return list of (name, start_ist, end_ist) for each shift within business day D.

    Shifts are sequential within the 24h daily window; durations come from DB config.
    """
    shifts = []
    if plant_code:
        try:
            shifts = get_active_shifts(plant_code)
        except Exception:
            shifts = []
    if not shifts:
        start, end, _ = get_daily_window(business_day, plant_code)
        return [("Shift 1", start, end)]

    windows = []
    current_start = get_daily_window(business_day, plant_code)[0]
    for shift in shifts:
        start_t = _parse_time(shift["start_time"])
        end_t = _parse_time(shift["end_time"])
        duration = _duration_minutes(start_t, end_t)
        end_dt = current_start + timedelta(minutes=duration)
        windows.append((shift["name"], current_start, end_dt))
        current_start = end_dt
    return windows


def get_shift_windows_for_day(business_day, plant_code):
    """Alias — same as get_shift_windows_for_business_day."""
    return get_shift_windows_for_business_day(business_day, plant_code)


def get_current_shift(plant_code):
    """
    Return (shift_name, business_date) for the current IST moment.
    Returns (None, None) if no active shifts or moment falls outside all windows.
    """
    shifts = get_active_shifts(plant_code)
    if not shifts:
        return None, None

    now_ist = datetime.now(IST)
    business_day = get_business_day(now_ist, plant_code)
    for name, start_dt, end_dt in get_shift_windows_for_business_day(
        business_day, plant_code
    ):
        if start_dt <= now_ist < end_dt:
            return name, business_day
    return None, None


def get_shift_by_datetime(dt_ist, plant_code):
    """
    Return (shift_name, business_date) for a given IST datetime.
    dt_ist must be timezone-aware (IST).
    """
    shifts = get_active_shifts(plant_code)
    if not shifts:
        return None, None

    if dt_ist.tzinfo is None:
        dt_ist = dt_ist.replace(tzinfo=IST)
    else:
        dt_ist = dt_ist.astimezone(IST)

    business_day = get_business_day(dt_ist, plant_code)
    for name, start_dt, end_dt in get_shift_windows_for_business_day(
        business_day, plant_code
    ):
        if start_dt <= dt_ist < end_dt:
            return name, business_day
    return None, None


def get_shift_window(shift_name, business_day, plant_code):
    """
    Return (start_ist, end_ist) for a named shift on business day D.
    Returns (None, None) if shift not found.
    """
    key = (shift_name or "").strip().upper()
    for name, start_dt, end_dt in get_shift_windows_for_business_day(
        business_day, plant_code
    ):
        if name.strip().upper() == key:
            return start_dt, end_dt
    return None, None


def _coerce_report_date(report_date):
    if isinstance(report_date, str):
        return datetime.strptime(report_date, "%Y-%m-%d").date()
    return report_date


def get_report_day_window(report_date, plant_code):
    """
    Report UI calendar date D → [D shift1 start, D+1 shift1 start) in IST.

    Example: report date 2026-08-18 → 18 Aug 08:00 .. 19 Aug 08:00 (when shift1=08:00).
    Shift timings come from PMS_shift_config via get_daily_window().
    """
    report_d = _coerce_report_date(report_date)
    return get_daily_window(report_d + timedelta(days=1), plant_code)


def get_shift_windows_for_report_date(report_date, plant_code):
    """Shift windows for report calendar date D (same 24h window as get_report_day_window)."""
    report_d = _coerce_report_date(report_date)
    return get_shift_windows_for_business_day(report_d + timedelta(days=1), plant_code)
