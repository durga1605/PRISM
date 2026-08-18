"""Shared work_order_entry helpers for pressmachine views.

Shift windows are DB-driven via core.utility.shift_utils.
No hardcoded 08:00 / 16:30 / 01:00 here.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))
WO_COL = "work_order_entry"
MAX_ROWS = 5000
QUERY_MAX_TIME_MS = 20000

# ---------------------------------------------------------------------------
# DB-driven shift resolution
# ---------------------------------------------------------------------------


def _get_shifts(plant_code: str | None) -> list[dict]:
    """Load active shifts from MongoDB for the given plant.

    Falls back to a single 24-h window if no plant_code or DB unreachable.
    """
    if not plant_code:
        return []
    try:
        from core.utility.shift_utils import get_active_shifts

        return get_active_shifts(plant_code) or []
    except Exception:
        return []


def _parse_t(t_str: str) -> time:
    h, m = (int(x) for x in str(t_str).strip().split(":"))
    return time(h, m)


def _shift_to_window(shift: dict, biz_day: date) -> tuple[datetime, datetime]:
    """Convert one shift dict to (start, end) IST datetimes for a business day."""
    start_t = _parse_t(shift["start_time"])
    end_t = _parse_t(shift["end_time"])
    start_dt = datetime.combine(biz_day, start_t, tzinfo=IST)
    if end_t <= start_t:  # overnight shift
        end_dt = datetime.combine(biz_day + timedelta(days=1), end_t, tzinfo=IST)
    else:
        end_dt = datetime.combine(biz_day, end_t, tzinfo=IST)
    return start_dt, end_dt


def _day_start_time(plant_code: str | None) -> time:
    """The IST time when the production day begins (start of first shift)."""
    shifts = _get_shifts(plant_code)
    if shifts:
        return _parse_t(shifts[0]["start_time"])
    return time(8, 0)  # absolute fallback only when DB empty


# ---------------------------------------------------------------------------
# Public API — plant_code is an optional kwarg; callers pass request.session
# ---------------------------------------------------------------------------


def production_day(
    now: datetime | date | None = None,
    *,
    plant_code: str | None = None,
) -> date:
    """Production day date for the current (or given) moment.

    The day boundary is the start of the first active shift for the plant.
    """
    day_start = _day_start_time(plant_code)

    if now is None:
        now = datetime.now(IST)
    elif isinstance(now, date) and not isinstance(now, datetime):
        return now  # already a day label
    elif isinstance(now, datetime):
        if now.tzinfo is None:
            now = now.replace(tzinfo=IST)
        else:
            now = now.astimezone(IST)
    else:
        now = datetime.now(IST)

    if now.time() < day_start:
        return (now - timedelta(days=1)).date()
    return now.date()


def production_day_key(
    value: Any,
    *,
    plant_code: str | None = None,
) -> str | None:
    """Map timestamp/date → YYYY-MM-DD production day."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return production_day(value, plant_code=plant_code).strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if not text:
        return None
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        if len(text) == 10 or text[10:11] in ("", " ", "T"):
            if len(text) > 10:
                try:
                    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
                    return production_day(parsed, plant_code=plant_code).strftime(
                        "%Y-%m-%d"
                    )
                except ValueError:
                    pass
            return text[:10]
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return production_day(parsed, plant_code=plant_code).strftime("%Y-%m-%d")
    except ValueError:
        return None


def parse_date(value: str | None) -> date | None:
    """Parse YYYY-MM-DD into a date."""
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def shift_window(
    selected: date,
    shift: str,
    *,
    plant_code: str | None = None,
) -> tuple[datetime, datetime]:
    """Return (start, end) IST for the given shift on the selected business day.

    shift = 'ALL' / '' / 'FULL'  → entire production day (first shift start → last shift end)
    shift = shift name from DB    → exact window for that shift
    """
    shifts = _get_shifts(plant_code)

    shift_key = (shift or "ALL").strip().upper()

    # Full production day
    if shift_key in ("ALL", "FULL", ""):
        if shifts:
            first_start, _ = _shift_to_window(shifts[0], selected)
            _, last_end = _shift_to_window(shifts[-1], selected)
            # last_end may be <= first_start if last shift is overnight;
            # ensure the window spans forward
            if last_end <= first_start:
                last_end = last_end + timedelta(days=1)
            return first_start, last_end
        # absolute fallback — 08:00 → next 08:00
        start = datetime.combine(selected, time(8, 0), tzinfo=IST)
        return start, start + timedelta(days=1)

    # Named shift lookup (case-insensitive, e.g. "Shift 1" / "SHIFT 1")
    if shifts:
        for s in shifts:
            if s["name"].strip().upper() == shift_key:
                return _shift_to_window(s, selected)
        # Positional shorthand: "1" / "2" / "3" → index into sorted shifts
        if shift_key in ("1", "2", "3", "A", "B", "C"):
            idx_map = {"1": 0, "A": 0, "2": 1, "B": 1, "3": 2, "C": 2}
            idx = idx_map.get(shift_key, 0)
            if idx < len(shifts):
                return _shift_to_window(shifts[idx], selected)

    # Hardcoded fallback when no DB shifts exist
    _fallback_map = {
        "1": (time(8, 0), time(16, 30), False),
        "A": (time(8, 0), time(16, 30), False),
        "2": (time(16, 30), time(1, 0), True),
        "B": (time(16, 30), time(1, 0), True),
        "3": (time(1, 0), time(8, 0), False),
        "C": (time(1, 0), time(8, 0), False),
    }
    if shift_key in _fallback_map:
        st, et, overnight = _fallback_map[shift_key]
        start = datetime.combine(selected, st, tzinfo=IST)
        end = datetime.combine(
            selected + timedelta(days=1) if overnight else selected, et, tzinfo=IST
        )
        return start, end

    # Final fallback: full day
    start = datetime.combine(selected, time(8, 0), tzinfo=IST)
    return start, start + timedelta(days=1)


def get_shift_options(plant_code: str | None) -> list[dict]:
    """Return shift option list for front-end dropdowns.

    Each item: { name, start_time, end_time, label }
    Always includes "ALL" as first entry.
    """
    options = [{"name": "ALL", "start_time": "", "end_time": "", "label": "All Shifts"}]
    for s in _get_shifts(plant_code):
        label = f"{s['name']} ({s['start_time']} – {s['end_time']})"
        options.append(
            {
                "name": s["name"],
                "start_time": s["start_time"],
                "end_time": s["end_time"],
                "label": label,
            }
        )
    return options


def naive_bounds(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    """Strip tz for Mongo naive IST timestamps."""
    return start.replace(tzinfo=None), end.replace(tzinfo=None)


def date_range_bounds(
    from_date: date,
    to_date: date,
    shift: str,
    *,
    plant_code: str | None = None,
) -> tuple[datetime, datetime]:
    """Build [start, end) covering from_date..to_date with shift rules."""
    if to_date < from_date:
        from_date, to_date = to_date, from_date
    start, _ = shift_window(from_date, shift, plant_code=plant_code)
    shift_key = (shift or "ALL").strip().upper()
    if shift_key in ("ALL", "", "FULL"):
        # end = last-shift end of to_date
        _, end = shift_window(to_date, "ALL", plant_code=plant_code)
    else:
        _, end = shift_window(to_date, shift, plant_code=plant_code)
    return start, end


def wo_time_match(start_n: datetime, end_n: datetime) -> dict[str, Any]:
    """Match work_order_entry rows overlapping the time window."""
    return {
        "$or": [
            {"timestamp": {"$gte": start_n, "$lt": end_n}},
            {"work_start_time": {"$gte": start_n, "$lt": end_n}},
            {
                "$and": [
                    {"work_start_time": {"$lte": end_n}},
                    {
                        "$or": [
                            {"work_end_time": {"$gte": start_n}},
                            {"work_end_time": None},
                            {"work_end_time": {"$exists": False}},
                        ]
                    },
                ]
            },
        ]
    }


def build_wo_match(filters: dict[str, Any]) -> dict[str, Any]:
    """Full $match for work_order_entry from report filters."""
    and_parts: list[dict[str, Any]] = [
        wo_time_match(filters["start_n"], filters["end_n"])
    ]
    if filters.get("machine"):
        and_parts.append(
            {
                "$or": [
                    {"machine_id": filters["machine"]},
                    {"machine_name": filters["machine"]},
                ]
            }
        )
    if filters.get("work_order"):
        and_parts.append({"work_order": filters["work_order"]})
    if filters.get("employee"):
        and_parts.append({"operator_id": filters["employee"]})
    if filters.get("process"):
        and_parts.append(
            {
                "$or": [
                    {"old_material": filters["process"]},
                    {"process_name": filters["process"]},
                ]
            }
        )
    return {"$and": and_parts} if len(and_parts) > 1 else and_parts[0]


def to_seconds(value: Any) -> float:
    """Normalize duration fields (seconds / HH:MM:SS) to seconds."""
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return 0.0
    if ":" in text:
        parts = text.split(":")
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            return 0.0
        if len(nums) == 3:
            return round(nums[0] * 3600 + nums[1] * 60 + nums[2], 2)
        if len(nums) == 2:
            return round(nums[0] * 60 + nums[1], 2)
        return 0.0
    try:
        return float(text)
    except ValueError:
        return 0.0


def fmt_duration(secs: float) -> str:
    """Format seconds as compact duration text."""
    total = int(round(secs or 0))
    if total < 60:
        return f"{total}s"
    if total < 3600:
        mins, rem = divmod(total, 60)
        return f"{mins}m {rem:02d}s" if rem else f"{mins}m"
    hours, rem = divmod(total, 3600)
    mins = rem // 60
    return f"{hours}h {mins:02d}m"


def fmt_date_display(value: Any) -> str:
    """Format date/datetime as DD-MM-YYYY."""
    if value is None or value == "":
        return "-"
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        else:
            dt = dt.astimezone(IST)
        return dt.strftime("%d-%m-%Y")
    if isinstance(value, date):
        return value.strftime("%d-%m-%Y")
    text = str(value).strip()
    if not text:
        return "-"
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return fmt_date_display(parsed)
    except ValueError:
        return text[:10]


def num(value: Any) -> float:
    """Safe numeric cast."""
    if value is None or value == "" or value == "-":
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def dash_or_num(value: Any) -> Any:
    """Return '-' when empty/zero-like for display fields."""
    if value is None or value == "":
        return "-"
    try:
        if float(value) == 0:
            return "-"
    except (TypeError, ValueError):
        return value
    return value
