"""Shift utilities for the FANUC monitoring dashboard."""

from datetime import timedelta

from core.utility.shift_utils import (
    get_active_shifts,
    get_shift_windows_for_business_day,
)


def get_shift_windows(production_date, plant_code=None):
    """Return list of shift dicts for the given production date.

    Each dict:
        {
            "name": str,
            "display_order": int,
            "start": str,       # ISO-8601 IST
            "end": str,         # ISO-8601 IST
            "duration_seconds": float,
        }

    Shifts are fetched dynamically from PMS_shift_config. Overnight shifts
    are handled correctly by the underlying shift_utils.
    """
    if production_date is None:
        return []

    if plant_code is None:
        from django.conf import settings

        plant_code = getattr(settings, "FANUC_MTLINK_PLANT_CODE", "041")

    # production_date D corresponds to business_day D+1 in shift_utils
    business_day = production_date + timedelta(days=1)
    raw_windows = get_shift_windows_for_business_day(business_day, plant_code)

    shifts = get_active_shifts(plant_code)
    order_map = {}
    for idx, shift in enumerate(shifts, start=1):
        name = str(shift.get("name") or "").strip()
        if name:
            order_map[name] = shift.get("display_order", idx)

    result = []
    for name, start_dt, end_dt in raw_windows:
        result.append(
            {
                "name": name,
                "display_order": order_map.get(name, 0),
                "start": start_dt.isoformat(),
                "end": end_dt.isoformat(),
                "duration_seconds": (end_dt - start_dt).total_seconds(),
            }
        )

    return sorted(result, key=lambda x: x["display_order"])
