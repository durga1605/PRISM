"""Production day utilities for the FANUC monitoring dashboard."""

from datetime import datetime
from datetime import time as dtime
from datetime import timedelta

from core.fanuc.utils.timezone import IST


def get_production_window(production_date, plant_code=None):
    """Return (start_ist, end_ist) for the production day starting on production_date.

    The production day boundary is Shift 1 start time from PMS_shift_config,
    fetched dynamically via shift_utils. This avoids hardcoding 08:00 and
    ensures the window moves if the configured Shift 1 start changes.

    For production_date = 2026-10-05 and Shift 1 start = 08:00:
        start = 2026-10-05 08:00 IST
        end   = 2026-10-06 08:00 IST

    Args:
        production_date: date object representing the production day start.
        plant_code: optional plant code; falls back to FANUC_MTLINK_PLANT_CODE.

    Returns:
        Tuple of (start_ist, end_ist) as timezone-aware datetimes in IST,
        or (None, None) if production_date is None.
    """
    if production_date is None:
        return None, None

    if plant_code is None:
        from django.conf import settings

        plant_code = getattr(settings, "FANUC_MTLINK_PLANT_CODE", "041")

    shift1_start = _resolve_shift1_start(plant_code)
    start = datetime.combine(production_date, shift1_start, tzinfo=IST)
    end = start + timedelta(days=1)
    return start, end


def _resolve_shift1_start(plant_code):
    """Return Shift 1 start time from PMS_shift_config, or 08:00 fallback."""
    try:
        from core.utility.shift_utils import _parse_time, get_active_shifts

        shifts = get_active_shifts(plant_code)
        if shifts:
            return _parse_time(shifts[0]["start_time"])
    except Exception:
        pass
    return dtime(8, 0)


def get_business_day(reference_dt, plant_code):
    """Return the business day date for the given reference datetime.

    Delegates to shift_utils so the boundary always matches active shifts.
    """
    from core.utility.shift_utils import get_business_day as _get_business_day

    return _get_business_day(reference_dt, plant_code)


def get_production_day_window(reference_dt, plant_code):
    """Return (start_ist, end_ist) for the production day containing reference_dt.

    The window is derived from PMS_shift_config via shift_utils, so it moves
    with the configured Shift 1 start time instead of a hardcoded 08:00.
    """
    from core.utility.shift_utils import get_daily_window

    if reference_dt is None:
        return None, None
    business_day = get_business_day(reference_dt, plant_code)
    start, end, _ = get_daily_window(business_day, plant_code)
    return start, end
