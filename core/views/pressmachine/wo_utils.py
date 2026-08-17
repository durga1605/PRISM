"""Shared work_order_entry helpers for pressmachine views."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))
WO_COL = "work_order_entry"
MAX_ROWS = 5000
QUERY_MAX_TIME_MS = 20000
PROD_DAY_START_HOUR = 8  # production day: 08:00 → next 08:00 IST


def production_day(now: datetime | date | None = None) -> date:
    """Plant production day date (08:00 IST → next day 08:00).

    Before 08:00, still previous production day.
    Plain ``date`` values returned as-is (already a day label).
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
        return datetime.now(IST).date()
    if now.hour < PROD_DAY_START_HOUR:
        return (now - timedelta(days=1)).date()
    return now.date()


def production_day_key(value: Any) -> str | None:
    """Map timestamp/date → YYYY-MM-DD production day."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return production_day(value).strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    if not text:
        return None
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        # Date-only string → treat as production-day label
        if len(text) == 10 or text[10:11] in ("", " ", "T"):
            # If time present and parseable, use full production-day rules
            if len(text) > 10:
                try:
                    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
                    return production_day(parsed).strftime("%Y-%m-%d")
                except ValueError:
                    pass
            return text[:10]
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return production_day(parsed).strftime("%Y-%m-%d")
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


def to_seconds(value: Any) -> float:  # pylint: disable=too-many-return-statements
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
            nums = [float(part) for part in parts]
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


def shift_window(selected: date, shift: str) -> tuple[datetime, datetime]:
    """IST shift windows matching plant convention.

    ALL / FULL = production day: selected 08:00 → next day 08:00.
    """
    shift = (shift or "ALL").upper()
    if shift in ("1", "A"):
        start = datetime.combine(selected, time(PROD_DAY_START_HOUR, 0), tzinfo=IST)
        end = datetime.combine(selected, time(16, 30), tzinfo=IST)
    elif shift in ("2", "B"):
        start = datetime.combine(selected, time(16, 30), tzinfo=IST)
        end = datetime.combine(selected + timedelta(days=1), time(1, 0), tzinfo=IST)
    elif shift in ("3", "C"):
        start = datetime.combine(selected, time(1, 0), tzinfo=IST)
        end = datetime.combine(selected, time(PROD_DAY_START_HOUR, 0), tzinfo=IST)
    else:
        start = datetime.combine(selected, time(PROD_DAY_START_HOUR, 0), tzinfo=IST)
        end = start + timedelta(days=1)
    return start, end


def naive_bounds(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    """Strip tz for Mongo naive IST timestamps."""
    return start.replace(tzinfo=None), end.replace(tzinfo=None)


def date_range_bounds(
    from_date: date, to_date: date, shift: str
) -> tuple[datetime, datetime]:
    """Build [start, end) covering from_date..to_date with shift rules."""
    if to_date < from_date:
        from_date, to_date = to_date, from_date
    start, _ = shift_window(from_date, shift)
    shift_u = (shift or "ALL").upper()
    if shift_u in ("ALL", "", "FULL"):
        end = datetime.combine(
            to_date + timedelta(days=1), time(PROD_DAY_START_HOUR, 0), tzinfo=IST
        )
    else:
        _, end = shift_window(to_date, shift)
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


def num(value: Any) -> float:
    """Safe numeric cast."""
    if value is None or value == "" or value == "-":
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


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
