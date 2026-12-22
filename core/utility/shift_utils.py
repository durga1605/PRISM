"""
Shift utility — DB-driven shift windows.
"""

from datetime import datetime
from datetime import time as dtime
from datetime import timedelta
from zoneinfo import ZoneInfo

from core.mongo_connection import get_db_connection_machine

IST = ZoneInfo("Asia/Kolkata")
SHIFT_COLLECTION = "PMS_shift_config"

PLC_DASHBOARD_SHIFT_CACHE_PREFIX = "plc-dashboard-shift-config:"


def plc_dashboard_shift_cache_key(plant_code):
    """Cache key for configured working shifts, scoped per plant."""
    return f"{PLC_DASHBOARD_SHIFT_CACHE_PREFIX}{plant_code}"


def invalidate_plc_dashboard_shift_cache(plant_code):
    """Invalidate the per-plant shift configuration cache."""
    from django.core.cache import cache

    cache.delete(plc_dashboard_shift_cache_key(plant_code))


class ShiftConfigurationError(ValueError):
    """Raised when the database does not contain usable shift configuration."""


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
    """Parse shift clock to time. Accepts HH:MM, HH:MM:SS, datetime, and AM/PM."""
    if isinstance(t_str, datetime):
        return dtime(t_str.hour, t_str.minute)
    if isinstance(t_str, dtime):
        return dtime(t_str.hour, t_str.minute)
    text = str(t_str or "").strip().upper().replace(".", "")
    if not text:
        raise ValueError("empty time")
    meridian = None
    if text.endswith("AM") or text.endswith("PM"):
        meridian = text[-2:]
        text = text[:-2].strip()
    parts = [p for p in text.replace("-", ":").split(":") if p != ""]
    if not parts:
        raise ValueError(f"Invalid time format: {t_str!r}")
    h = int(parts[0])
    m = int(parts[1]) if len(parts) > 1 else 0
    if meridian == "PM" and h < 12:
        h += 12
    if meridian == "AM" and h == 12:
        h = 0
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"Time out of range: {t_str!r}")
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


def _first_present(doc, keys):
    for key in keys:
        value = doc.get(key)
        if value not in (None, ""):
            return value
    return None


def _is_shift_active(doc):
    value = doc.get("is_active", True)
    if value is False or value == 0:
        return False
    if isinstance(value, str) and value.strip().lower() in ("false", "no", "0"):
        return False
    return True


def _normalize_shift_doc(doc, display_order=1):
    """Map a PMS_shift_config document to name/start_time/end_time."""
    if not isinstance(doc, dict):
        return None
    name = str(
        _first_present(doc, ("name", "shift_name", "shiftName", "ShiftName")) or ""
    ).strip()
    start_raw = _first_present(
        doc, ("start_time", "startTime", "StartTime", "start", "from")
    )
    end_raw = _first_present(doc, ("end_time", "endTime", "EndTime", "end", "to"))
    if not name or start_raw is None or end_raw is None:
        return None
    try:
        start_time = _parse_time(start_raw).strftime("%H:%M")
        end_time = _parse_time(end_raw).strftime("%H:%M")
    except (TypeError, ValueError):
        return None
    order = doc.get("display_order", display_order)
    try:
        order = int(order)
    except (TypeError, ValueError):
        order = display_order
    return {
        "name": name,
        "start_time": start_time,
        "end_time": end_time,
        "shift_type": doc.get("shift_type") or "Working Shift",
        "display_order": order,
        "is_active": _is_shift_active(doc),
    }


def _expand_shift_docs(raw_docs):
    """Flatten one-doc-per-shift and wrapper docs that contain a shifts array."""
    expanded = []
    for doc in raw_docs or []:
        nested = doc.get("shifts") if isinstance(doc, dict) else None
        if isinstance(nested, list) and nested:
            expanded.extend(nested)
        else:
            expanded.append(doc)
    out = []
    for idx, doc in enumerate(expanded, start=1):
        normalized = _normalize_shift_doc(doc, display_order=idx)
        if normalized:
            out.append(normalized)
    out.sort(key=lambda item: (item.get("display_order") or 0, item.get("name") or ""))
    return out


def _load_shift_docs(db):
    """Same documents Settings → Shift uses (PMS_shift_config)."""
    _seed_defaults(db)
    return list(db[SHIFT_COLLECTION].find({}, {"_id": 0}).sort("display_order", 1))


def get_active_shifts(plant_code, db=None):
    """
    Return list of active shift dicts sorted by display_order.
    Each dict: name, start_time, end_time, shift_type, display_order, is_active.
    """
    if db is None:
        db = get_db_connection_machine(plant_code)
    docs = _expand_shift_docs(_load_shift_docs(db))
    active = [doc for doc in docs if doc.get("is_active", True)]
    return active or docs


def get_configured_shifts(plant_code, db=None):
    """Read active shift documents without inserting seeded defaults."""
    if db is None:
        db = get_db_connection_machine(plant_code)

    raw_docs = list(db[SHIFT_COLLECTION].find({}, {"_id": 0}).sort("display_order", 1))
    if not raw_docs:
        raise ShiftConfigurationError(
            f"{SHIFT_COLLECTION} contains no shift configuration."
        )

    expanded = []
    for raw_doc in raw_docs:
        nested = raw_doc.get("shifts") if isinstance(raw_doc, dict) else None
        if isinstance(nested, list) and nested:
            expanded.extend(nested)
        else:
            expanded.append(raw_doc)

    configured = []
    for raw_shift in expanded:
        if not isinstance(raw_shift, dict) or not _is_shift_active(raw_shift):
            continue
        if str(raw_shift.get("shift_type") or "Working Shift").strip().casefold() != (
            "working shift"
        ):
            continue

        try:
            display_order = int(raw_shift["display_order"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ShiftConfigurationError(
                f"{SHIFT_COLLECTION} active working shift is missing a valid "
                "display_order."
            ) from exc
        if isinstance(raw_shift["display_order"], bool) or display_order < 1:
            raise ShiftConfigurationError(
                f"{SHIFT_COLLECTION} active working shift has an invalid "
                "display_order."
            )

        shift = _normalize_shift_doc(raw_shift, display_order=display_order)
        if shift is None:
            name = _first_present(
                raw_shift, ("name", "shift_name", "shiftName", "ShiftName")
            )
            shift_label = f" {name!r}" if name else ""
            raise ShiftConfigurationError(
                f"{SHIFT_COLLECTION} has an invalid active working shift"
                f"{shift_label}; check its name, start_time, "
                "and end_time fields."
            )
        if shift["start_time"] == shift["end_time"]:
            raise ShiftConfigurationError(
                f"{SHIFT_COLLECTION} shift {shift['name']!r} has identical "
                "start_time and end_time."
            )
        configured.append(shift)

    configured.sort(
        key=lambda item: (item.get("display_order") or 0, item.get("name") or "")
    )
    return configured


def _format_shift_clock(t_str):
    """Match Settings → Shift display: '08:00 AM', '16:40 PM'."""
    try:
        parsed = _parse_time(t_str)
    except (TypeError, ValueError):
        return str(t_str or "").strip()
    suffix = "AM" if parsed.hour < 12 else "PM"
    return f"{parsed.strftime('%H:%M')} {suffix}"


def get_shift_dropdown_options(plant_code, db=None, shifts=None):
    """
    Plant-specific shift dropdown: [(name, 'Name (start – end)'), ...].

    Names and times come from PMS_shift_config for this plant.
    """
    options = []
    active_shifts = (
        shifts if shifts is not None else get_active_shifts(plant_code, db=db)
    )
    for shift in active_shifts:
        name = str(shift.get("name") or "").strip()
        if not name:
            continue
        start_label = _format_shift_clock(shift.get("start_time"))
        end_label = _format_shift_clock(shift.get("end_time"))
        options.append((name, f"{name} ({start_label} – {end_label})"))
    return options


def get_all_shifts(plant_code, db=None):
    """Return all shifts (including inactive) sorted by display_order."""
    if db is None:
        db = get_db_connection_machine(plant_code)
    return _expand_shift_docs(_load_shift_docs(db))


def _shift1_start_time(plant_code, db=None, shifts=None):
    """IST time when Shift 1 (first active shift) begins."""
    if shifts is None:
        try:
            shifts = get_active_shifts(plant_code, db=db) if plant_code else []
        except Exception:
            shifts = []
    if shifts:
        return _parse_time(shifts[0]["start_time"])
    return dtime(8, 0)  # fallback only when DB empty


def get_daily_window(business_day, plant_code, db=None, shifts=None):
    """
    Return (start_ist, end_ist, duration_minutes) for production/business day D.

    Daily Start = Shift 1 start on D-1
    Daily End   = Shift 1 start on D  (exclusive upper bound for queries)
    """
    shift1_start = _shift1_start_time(plant_code, db=db, shifts=shifts)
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


def _shift_window_on_report_date(shift, report_d, shift1_start):

    start_t = _parse_time(shift["start_time"])
    end_t = _parse_time(shift["end_time"])

    if start_t < shift1_start:
        start_dt = datetime.combine(
            report_d + timedelta(days=1),
            start_t,
            tzinfo=IST,
        )
    else:
        start_dt = datetime.combine(
            report_d,
            start_t,
            tzinfo=IST,
        )

    # If end time is earlier than or equal to start time,
    # the shift crosses midnight.
    if end_t <= start_t:
        end_dt = datetime.combine(
            start_dt.date() + timedelta(days=1),
            end_t,
            tzinfo=IST,
        )
    else:
        end_dt = datetime.combine(
            start_dt.date(),
            end_t,
            tzinfo=IST,
        )

    return start_dt, end_dt


def _build_report_shift_windows(report_d, plant_code, db=None, shifts=None):
    """Shift windows for report calendar date using PMS_shift_config clock times."""
    if shifts is None:
        try:
            shifts = get_active_shifts(plant_code, db=db) if plant_code else []
        except Exception:
            shifts = []
    if not shifts:
        start, end, _ = get_daily_window(
            report_d + timedelta(days=1), plant_code, db=db
        )
        return [("Shift 1", start, end)]

    shift1_start = _parse_time(shifts[0]["start_time"])
    windows = []
    for shift in shifts:
        name = str(shift.get("name") or "").strip()
        if not name:
            continue
        start_dt, end_dt = _shift_window_on_report_date(shift, report_d, shift1_start)
        windows.append((name, start_dt, end_dt))
    return windows


def get_shift_windows_for_business_day(business_day, plant_code, db=None):
    """
    Return list of (name, start_ist, end_ist) for each shift within business day D.

    Business day D covers [shift1 start on D-1, shift1 start on D).
    Windows use configured clock times from PMS_shift_config.
    """
    report_d = business_day - timedelta(days=1)
    return _build_report_shift_windows(report_d, plant_code, db=db)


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


def get_report_day_window(report_date, plant_code, db=None, shifts=None):
    """
    Report UI calendar date D → [D shift1 start, D+1 shift1 start) in IST.

    Example: report date 2026-08-18 → 18 Aug 08:00 .. 19 Aug 08:00 (when shift1=08:00).
    Shift timings come from PMS_shift_config via get_daily_window().
    """
    report_d = _coerce_report_date(report_date)
    return get_daily_window(
        report_d + timedelta(days=1), plant_code, db=db, shifts=shifts
    )


def get_shift_windows_for_report_date(report_date, plant_code, db=None, shifts=None):
    """Shift windows for report calendar date D (same clocks as get_shift_dropdown_options)."""
    report_d = _coerce_report_date(report_date)
    return _build_report_shift_windows(report_d, plant_code, db=db, shifts=shifts)
