"""Timestamp-gap utilization for SQF furnaces (no machine-state PLC tags)."""

from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
SHIFT_START_HOUR = 8
DEFAULT_GAP_MINUTES = 5
PRODUCTION_DAY_SECONDS = 24 * 3600

FURNACE_LABELS = []  # Plant-specific; use get_plant_sqf_labels(plant_code)


def label_to_machine_id(label: str) -> str:
    """SQF-01 -> SQF1."""
    cleaned = (label or "").strip().upper().replace("-", "")
    if cleaned.startswith("SQF"):
        num = cleaned[3:]
        if num.isdigit():
            return f"SQF{int(num)}"
    return cleaned or "SQF1"


def machine_id_to_label(machine_id: str) -> str:
    """SQF1 -> SQF-01."""
    cleaned = (machine_id or "").strip().upper()
    if cleaned.startswith("SQF"):
        num = cleaned[3:].lstrip("_-")
        if num.isdigit():
            return f"SQF-{int(num):02d}"
    return machine_id


def production_day_start(calendar_day: date) -> datetime:
    """IST production day start (08:00) for a calendar date."""
    return datetime.combine(calendar_day, time(SHIFT_START_HOUR, 0, 0), tzinfo=IST)


def production_day_for_timestamp(ts: datetime) -> date:
    """Map timestamp to calendar date of its production day."""
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=IST)
    else:
        ts = ts.astimezone(IST)
    day = ts.date()
    if ts.hour < SHIFT_START_HOUR:
        day -= timedelta(days=1)
    return day


def month_production_range(year: int, month: int) -> tuple[datetime, datetime]:
    """
    Query window for a calendar month of production days.
    Feb 2026 -> 2026-02-01 08:00 IST through 2026-03-01 08:00 IST.
    """
    start = production_day_start(date(year, month, 1))
    if month == 12:
        end = production_day_start(date(year + 1, 1, 1))
    else:
        end = production_day_start(date(year, month + 1, 1))
    return start, end


def month_key(year: int, month: int) -> str:
    """Format year/month as YYYY-MM."""
    return f"{year:04d}-{month:02d}"


def parse_month_key(key: str) -> tuple[int, int] | None:
    """Parse YYYY-MM into (year, month), or None if invalid."""
    if not key:
        return None
    try:
        year_str, month_str = key.split("-", 1)
        return int(year_str), int(month_str)
    except (ValueError, AttributeError):
        return None


def bucket_timestamps_by_production_day(
    timestamps: list[datetime],
    year: int,
    month: int,
) -> dict[date, list[datetime]]:
    """Group sorted timestamps into production-day buckets for one calendar month."""
    _, last_day = calendar.monthrange(year, month)
    month_days = {date(year, month, day) for day in range(1, last_day + 1)}
    buckets: dict[date, list[datetime]] = {day: [] for day in month_days}

    for ts in timestamps:
        prod_day = production_day_for_timestamp(ts)
        if prod_day in buckets:
            buckets[prod_day].append(ts)

    for day in buckets:
        buckets[day].sort()
    return buckets


def calc_utilization_from_timestamps(
    timestamps: list[datetime],
    window_start: datetime,
    window_end: datetime,
    gap_seconds: float = DEFAULT_GAP_MINUTES * 60,
    *,
    force_full_day: bool = False,
) -> dict:
    """
    Estimate utilization from timestamp continuity over the production window.

    For completed past days (force_full_day=True) the denominator is always
    the full 24h production day, even if the last signal is earlier.
    """
    if force_full_day:
        window_end = window_start + timedelta(days=1)
    window_seconds = max((window_end - window_start).total_seconds(), 0.0)
    if force_full_day:
        window_seconds = float(PRODUCTION_DAY_SECONDS)

    if window_seconds <= 0:
        return _empty_day_result(has_data=False)

    def _norm(ts: datetime) -> datetime:
        if ts.tzinfo is None:
            return ts.replace(tzinfo=IST)
        return ts.astimezone(IST)

    ts_list = sorted(
        {_norm(ts) for ts in timestamps if window_start <= _norm(ts) < window_end}
    )

    if not ts_list:
        return _empty_day_result(has_data=False)

    # Minute occupancy across the whole window (primary signal).
    minute_keys = {ts.replace(second=0, microsecond=0) for ts in ts_list}
    total_minutes = max(int(window_seconds // 60), 1)
    occupied = len(minute_keys)

    # Gap continuity: fill short gaps (<= gap_seconds) between signals so
    # sparse-but-running telemetry still counts as active.
    active = 0.0
    for idx in range(len(ts_list) - 1):
        gap = (ts_list[idx + 1] - ts_list[idx]).total_seconds()
        if gap <= gap_seconds:
            active += gap
        else:
            active += gap_seconds

    trailing = (window_end - ts_list[-1]).total_seconds()
    if trailing > 0:
        active += min(trailing, gap_seconds)

    # Leading grace after first signal is not counted as pre-start activity.
    # Take the better of minute-occupancy vs gap continuity, then cap at window.
    occupied_seconds = occupied * 60.0
    active = min(max(active, occupied_seconds), window_seconds)
    downtime = max(window_seconds - active, 0.0)
    utilization_pct = round((active / window_seconds) * 100.0, 2)

    return {
        "utilization_pct": utilization_pct,
        "active_seconds": active,
        "downtime_seconds": downtime,
        "active_hours": round(active / 3600.0, 2),
        "downtime_hours": round(downtime / 3600.0, 2),
        "has_data": True,
        "occupied_minutes": occupied,
        "window_minutes": total_minutes,
    }


def _empty_day_result(has_data: bool) -> dict:
    return {
        "utilization_pct": 0.0,
        "active_seconds": 0.0,
        "downtime_seconds": float(PRODUCTION_DAY_SECONDS),
        "active_hours": 0.0,
        "downtime_hours": 24.0,
        "has_data": has_data,
    }


def calc_month_utilization(
    timestamps: list[datetime],
    year: int,
    month: int,
    gap_minutes: float = DEFAULT_GAP_MINUTES,
    now_ist: datetime | None = None,
) -> dict:
    """Build daily calendar array + month summary for one machine."""
    _, last_day = calendar.monthrange(year, month)
    gap_seconds = max(float(gap_minutes), 0.0) * 60.0
    now_ist = now_ist or datetime.now(IST)
    buckets = bucket_timestamps_by_production_day(timestamps, year, month)

    daily: list[float] = []
    total_active_seconds = 0.0
    total_downtime_seconds = 0.0
    active_days = 0
    downtime_days = 0
    total_util_pct = 0.0
    elapsed_days = 0

    for day_num in range(1, last_day + 1):
        cal_day = date(year, month, day_num)
        window_start = production_day_start(cal_day)
        full_day_end = window_start + timedelta(days=1)
        # Past completed production days always use the whole 24h day.
        is_complete = full_day_end <= now_ist
        if is_complete:
            window_end = full_day_end
        else:
            window_end = min(full_day_end, now_ist)

        if window_start >= window_end:
            # Future production day — show 0%, exclude from average.
            daily.append(0.0)
            continue

        day_result = calc_utilization_from_timestamps(
            buckets[cal_day],
            window_start,
            window_end,
            gap_seconds=gap_seconds,
            force_full_day=is_complete,
        )
        pct = day_result["utilization_pct"]
        daily.append(pct)

        elapsed_days += 1
        total_util_pct += pct
        total_active_seconds += day_result["active_seconds"]
        total_downtime_seconds += day_result["downtime_seconds"]
        if pct > 0:
            active_days += 1
        else:
            downtime_days += 1

    avg_utilization = round(total_util_pct / elapsed_days, 2) if elapsed_days else 0.0

    return {
        "daily": daily,
        "summary": {
            "avg_utilization": avg_utilization,
            "total_active_hours": round(total_active_seconds / 3600.0, 2),
            "total_downtime_hours": round(total_downtime_seconds / 3600.0, 2),
            "active_days": active_days,
            "downtime_days": downtime_days,
        },
    }
