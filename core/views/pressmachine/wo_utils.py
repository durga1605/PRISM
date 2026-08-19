"""Shared work_order_entry helpers for pressmachine views.

Shift windows are DB-driven via core.utility.shift_utils.
No hardcoded shift timings in Press module logic.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from core.utility.shift_utils import (
    get_business_day,
    get_daily_window,
    get_shift_windows_for_business_day,
)

IST = ZoneInfo("Asia/Kolkata")
WO_COL = "work_order_entry"
MAX_ROWS = 5000
QUERY_MAX_TIME_MS = 20000

# ---------------------------------------------------------------------------
# DB-driven shift resolution (Press module)
# ---------------------------------------------------------------------------


def _get_shifts(plant_code: str | None) -> list[dict]:
    """Load active shifts from MongoDB for the given plant."""
    if not plant_code:
        return []
    try:
        from core.utility.shift_utils import get_active_shifts

        return get_active_shifts(plant_code) or []
    except Exception:
        return []


def calendar_today() -> date:
    """IST calendar date — use for date-picker defaults (not production day)."""
    return datetime.now(IST).date()


def production_day(
    now: datetime | date | None = None,
    *,
    plant_code: str | None = None,
) -> date:
    """Production/business day for the current (or given) moment.

    Boundary = Shift 1 start from MongoDB (not midnight, not hardcoded 08:00).
    """
    if now is None:
        now = datetime.now(IST)
    elif isinstance(now, date) and not isinstance(now, datetime):
        return now
    elif isinstance(now, datetime):
        if now.tzinfo is None:
            now = now.replace(tzinfo=IST)
        else:
            now = now.astimezone(IST)
    else:
        now = datetime.now(IST)

    if plant_code:
        return get_business_day(now, plant_code)

    day_start = _day_start_time(None)
    if now.time() < day_start:
        return (now - timedelta(days=1)).date()
    return now.date()


def _day_start_time(plant_code: str | None) -> time:
    """IST time when the production day begins (Shift 1 start from DB)."""
    shifts = _get_shifts(plant_code)
    if shifts:
        h, m = (int(x) for x in str(shifts[0]["start_time"]).strip().split(":"))
        return time(h, m)
    return time(8, 0)  # fallback only when DB empty and no plant_code


def shift_window(
    selected: date,
    shift: str,
    *,
    plant_code: str | None = None,
) -> tuple[datetime, datetime]:
    """Return (start, end) IST for shift on business day *selected*.

    ALL / FULL / '' → full production day [Shift1 start on D-1, Shift1 start on D)
    Named shift     → exact DB-driven window within that business day
    """
    if not plant_code:
        plant_code = ""

    shift_key = (shift or "ALL").strip().upper()

    if shift_key in ("ALL", "FULL", ""):
        start, end, _ = get_daily_window(selected, plant_code)
        return start, end

    windows = get_shift_windows_for_business_day(selected, plant_code)
    for name, start_dt, end_dt in windows:
        if name.strip().upper() == shift_key:
            return start_dt, end_dt

    if shift_key in ("1", "2", "3", "A", "B", "C"):
        idx_map = {"1": 0, "A": 0, "2": 1, "B": 1, "3": 2, "C": 2}
        idx = idx_map.get(shift_key, 0)
        if idx < len(windows):
            return windows[idx][1], windows[idx][2]

    start, end, _ = get_daily_window(selected, plant_code)
    return start, end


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


def get_shift_options(plant_code: str | None) -> list[dict]:
    """Return shift option list for front-end dropdowns.

    Each item: { name, start_time, end_time, label }
    Always includes "ALL" as first entry.
    """
    options = [{"name": "ALL", "start_time": "", "end_time": "", "label": "All Shifts"}]
    shifts = _get_shifts(plant_code)
    if not shifts and plant_code:
        try:
            from core.utility.shift_utils import get_all_shifts

            shifts = get_all_shifts(plant_code) or []
        except Exception:
            shifts = []
    for s in shifts:
        label = f"{s['name']} ({s['start_time']} - {s['end_time']})"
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
