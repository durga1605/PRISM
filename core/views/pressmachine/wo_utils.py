"""Shared work_order_entry helpers for pressmachine views.

Shift windows are DB-driven via core.utility.shift_utils.
No hardcoded shift timings in Press module logic.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from core.utility.shift_utils import (
    get_business_day,
    get_report_day_window,
    get_shift_windows_for_report_date,
)

IST = ZoneInfo("Asia/Kolkata")
WO_COL = "work_order_entry"
MS_COL = "machine_status"
MAX_ROWS = 5000
QUERY_MAX_TIME_MS = 20000


def _machine_status_mongo_time(dt):
    """Convert a datetime to naive IST for MongoDB queries."""
    if dt is None:
        return None

    if dt.tzinfo is not None:
        return dt.replace(tzinfo=None)

    return dt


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
    """Return (start, end) IST for the UI calendar date *selected*.

    Date pickers pass calendar date D. Production window is:
    ALL / FULL / '' → [Shift 1 start on D, Shift 1 start on D+1)
    Named shift     → that shift inside the same 24h window
    """
    if not plant_code:
        plant_code = ""

    shift_key = (shift or "ALL").strip().upper()

    if shift_key in ("ALL", "FULL", ""):
        start, end, _ = get_report_day_window(selected, plant_code)
        return start, end

    windows = get_shift_windows_for_report_date(selected, plant_code)
    for name, start_dt, end_dt in windows:
        if name.strip().upper() == shift_key:
            return start_dt, end_dt

    if shift_key in ("1", "2", "3", "A", "B", "C"):
        idx_map = {"1": 0, "A": 0, "2": 1, "B": 1, "3": 2, "C": 2}
        idx = idx_map.get(shift_key, 0)
        if idx < len(windows):
            return windows[idx][1], windows[idx][2]

    start, end, _ = get_report_day_window(selected, plant_code)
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


def _as_ist(dt: datetime) -> datetime:
    """Normalize a datetime to timezone-aware IST."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def _as_utc(dt: datetime) -> datetime:
    """Normalize a datetime to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST).astimezone(timezone.utc)
    return dt.astimezone(timezone.utc)


def _as_ist(dt: datetime) -> datetime:
    """Convert IST datetime to UTC for MongoDB query."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)

    return dt.astimezone(timezone.utc)


def mongo_field_bounds(start: datetime, end: datetime, *fields: str) -> dict[str, Any]:
    """Match datetime fields whether stored as IST-naive, UTC-naive, or aware BSON.

    Plants differ: some write wall-clock IST as naive, others write true UTC.
    PyMongo treats naive query values as UTC, so a single naive-IST window
    misses true-UTC documents (e.g. Annur 003 morning shift rows).
    """
    start_ist = _as_ist(start)
    end_ist = _as_ist(end)
    start_utc = start_ist.astimezone(timezone.utc)
    end_utc = end_ist.astimezone(timezone.utc)
    start_naive_ist = start_ist.replace(tzinfo=None)
    end_naive_ist = end_ist.replace(tzinfo=None)
    start_naive_utc = start_utc.replace(tzinfo=None)
    end_naive_utc = end_utc.replace(tzinfo=None)
    start_str = start_naive_ist.strftime("%Y-%m-%d %H:%M:%S")
    end_str = end_naive_ist.strftime("%Y-%m-%d %H:%M:%S")

    bounds: list[dict[str, Any]] = []
    for field in fields:
        bounds.extend(
            [
                {field: {"$gte": start_ist, "$lt": end_ist}},
                {field: {"$gte": start_naive_ist, "$lt": end_naive_ist}},
                {field: {"$gte": start_utc, "$lt": end_utc}},
                {field: {"$gte": start_naive_utc, "$lt": end_naive_utc}},
                {field: {"$gte": start_str, "$lt": end_str}},
            ]
        )
    return {"$or": bounds}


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


def wo_window_match(start: datetime, end: datetime) -> dict[str, Any]:
    """Match records whose timestamp or work_start_time falls in [start, end)."""
    return mongo_field_bounds(
        start,
        end,
        "timestamp",
        "work_start_time",
    )


def wo_time_match(
    start: datetime,
    end: datetime,
) -> dict[str, Any]:

    start_utc = _as_utc(start)
    end_utc = _as_utc(end)

    return {
        "timestamp": {
            "$gte": start_utc,
            "$lt": end_utc,
        }
    }


def time_match(
    start: datetime,
    end: datetime,
) -> dict[str, Any]:

    start_ist = start.astimezone(IST) if start.tzinfo else start
    end_ist = end.astimezone(IST) if end.tzinfo else end

    return {
        "work_start_time": {
            "$gte": start_ist.replace(tzinfo=None),
            "$lt": end_ist.replace(tzinfo=None),
        }
    }


def production_event_key(row: dict[str, Any]) -> Any:
    """Stable id for one production event across plants (reference_id / reference / _id)."""
    for field in ("reference_id", "reference"):
        value = row.get(field)
        if value is not None and value != "":
            return value
    return row.get("_id")


def flag_allows_dashboard(flag: Any) -> bool:
    """Keep almost all rows; exclude only clearly deleted/inactive markers."""
    if flag is None:
        return True
    if isinstance(flag, bool):
        return flag is not False
    if isinstance(flag, (int, float)):
        return int(flag) not in (-1, 9, 99)
    text = str(flag).strip().lower()
    return text not in {"false", "inactive", "deleted", "disabled", "-1", "9", "99"}


def parse_event_ts(value: Any) -> datetime | None:
    """Parse timestamp / work_start_time from datetime or common string forms."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:26], fmt)
        except ValueError:
            continue
    return None


def event_in_window(value: Any, start: datetime, end: datetime) -> bool:
    """True if event time falls in [start, end) under IST-naive or UTC storage."""
    ts = parse_event_ts(value)
    if ts is None:
        return False
    start_ist = _as_ist(start)
    end_ist = _as_ist(end)
    if ts.tzinfo is not None:
        ts_ist = ts.astimezone(IST)
        return start_ist <= ts_ist < end_ist

    start_naive_ist = start_ist.replace(tzinfo=None)
    end_naive_ist = end_ist.replace(tzinfo=None)
    start_naive_utc = start_ist.astimezone(timezone.utc).replace(tzinfo=None)
    end_naive_utc = end_ist.astimezone(timezone.utc).replace(tzinfo=None)
    return (start_naive_ist <= ts < end_naive_ist) or (
        start_naive_utc <= ts < end_naive_utc
    )


def event_on_calendar_day(value: Any, selected: date) -> bool:
    """True if event falls on UI calendar date D (IST or UTC date part)."""
    ts = parse_event_ts(value)
    if ts is None:
        # last-resort: string prefix YYYY-MM-DD
        text = str(value or "").strip()
        return text.startswith(selected.strftime("%Y-%m-%d"))
    if ts.tzinfo is not None:
        return (
            ts.astimezone(IST).date() == selected
            or ts.astimezone(timezone.utc).date() == selected
        )
    return ts.date() == selected


def event_matches_dashboard(
    value: Any,
    selected: date,
    start: datetime,
    end: datetime,
    shift: str = "ALL",
) -> bool:
    """Filter fetched rows to the selected date/shift for dashboard display."""
    shift_key = (shift or "ALL").strip().upper()
    if shift_key in ("ALL", "FULL", ""):
        return event_on_calendar_day(value, selected)
    return event_in_window(value, start, end)


def wo_calendar_day_match(selected: date) -> dict[str, Any]:
    """Wide Mongo match for UI calendar date D (handles UTC / IST / string dates).

    Fetches a generous day±1 window, then callers should filter with event_in_window().
    """
    day = selected.strftime("%Y-%m-%d")
    d0 = datetime(selected.year, selected.month, selected.day)
    d_prev = d0 - timedelta(days=1)
    d_next = d0 + timedelta(days=2)
    ts_or_start = {"$ifNull": ["$timestamp", "$work_start_time"]}
    return {
        "$or": [
            {"timestamp": {"$gte": d_prev, "$lt": d_next}},
            {"work_start_time": {"$gte": d_prev, "$lt": d_next}},
            {
                "$expr": {
                    "$eq": [
                        {
                            "$dateToString": {
                                "format": "%Y-%m-%d",
                                "date": {"$toDate": ts_or_start},
                                "timezone": "Asia/Kolkata",
                            }
                        },
                        day,
                    ]
                }
            },
            {
                "$expr": {
                    "$eq": [
                        {
                            "$dateToString": {
                                "format": "%Y-%m-%d",
                                "date": {"$toDate": ts_or_start},
                                "timezone": "UTC",
                            }
                        },
                        day,
                    ]
                }
            },
            {"timestamp": {"$regex": f"^{day}"}},
            {"work_start_time": {"$regex": f"^{day}"}},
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


def build_match(filters: dict[str, Any]) -> dict[str, Any]:
    """Full $match for work_order_entry from report filters."""
    and_parts: list[dict[str, Any]] = [time_match(filters["start_n"], filters["end_n"])]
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


def parse_machine(value: str | None) -> str:
    """Normalize machine filter value from UI.

    Returns '' for All/None/- so no machine filter is applied.
    """
    raw = str(value or "").strip()
    if raw.lower() in ("", "all", "none", "-", "all machines"):
        return ""
    return raw


# ---------------------------------------------------------------------------
# machine_status helpers
# ---------------------------------------------------------------------------


def ms_time_match(start: datetime, end: datetime) -> dict[str, Any]:
    start_utc = _as_utc(start)
    end_utc = _as_utc(end)

    return {
        "start_time": {
            "$gte": start_utc,
            "$lt": end_utc,
        }
    }


def ms_machine_match(machine: str | None) -> dict[str, Any]:
    """Match machine_status docs by machine_id or machine_name."""
    if not machine:
        return {}
    return {
        "$or": [
            {"machine_id": machine},
            {"machine_name": machine},
        ]
    }


def get_ms_stroke_map(db, start, end, machine=None):

    if start is None or end is None:
        return {}

    mongo_start = _machine_status_mongo_time(start)
    mongo_end = _machine_status_mongo_time(end)

    match = {
        "start_time": {
            "$gte": mongo_start,
            "$lt": mongo_end,
        }
    }

    if machine:
        match["$or"] = [
            {"machine_name": machine},
            {"machine_id": machine},
        ]

    cursor = db[MS_COL].aggregate(
        [
            {"$match": match},
            {
                "$group": {
                    "_id": {
                        "machine_id": "$machine_id",
                        "machine_name": "$machine_name",
                    },
                    "total_stroke_count": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                }
            },
            {"$sort": {"_id.machine_name": 1}},
        ],
        allowDiskUse=True,
        maxTimeMS=QUERY_MAX_TIME_MS,
    )

    result = {}

    for doc in cursor:
        doc_id = doc.get("_id", {})

        machine_name = doc_id.get("machine_name")

        if machine_name is None:
            continue

        result[str(machine_name)] = int(doc.get("total_stroke_count", 0))

    return result


def get_ms_stroke_hourly(
    db: Any,
    start: datetime,
    end: datetime,
    machine: str | None = None,
) -> tuple[list[str], list[int]]:
    """Return hourly stroke buckets from machine_status."""

    if start is None or end is None:
        return [], []

    # ---------------------------------------------------------
    # Mongo datetime range
    # ---------------------------------------------------------
    mongo_start = start.replace(tzinfo=None) if start.tzinfo is not None else start

    mongo_end = end.replace(tzinfo=None) if end.tzinfo is not None else end

    tm = {
        "start_time": {
            "$gte": mongo_start,
            "$lt": mongo_end,
        }
    }

    if machine:
        machine_match = {
            "$or": [
                {"machine_id": machine},
                {"machine_name": machine},
            ]
        }

        match = {
            "$and": [
                tm,
                machine_match,
            ]
        }
    else:
        match = tm

    # ---------------------------------------------------------
    # Aggregation
    # ---------------------------------------------------------
    cursor = db[MS_COL].aggregate(
        [
            {"$match": match},
            {
                "$group": {
                    "_id": {
                        "hour": {
                            "$dateToString": {
                                "format": "%H:00",
                                "date": "$start_time",
                                "timezone": "UTC",
                            }
                        },
                        "hour_sort": {
                            "$dateToString": {
                                "format": "%Y-%m-%d %H:00:00",
                                "date": "$start_time",
                                "timezone": "UTC",
                            }
                        },
                    },
                    "strokes": {
                        "$sum": {
                            "$ifNull": [
                                "$stroke_count",
                                0,
                            ]
                        }
                    },
                }
            },
            {"$sort": {"_id.hour_sort": 1}},
        ],
        allowDiskUse=True,
        maxTimeMS=QUERY_MAX_TIME_MS,
    )

    # ---------------------------------------------------------
    # Result
    # ---------------------------------------------------------
    categories: list[str] = []
    values: list[int] = []

    for doc in cursor:
        doc_id = doc.get("_id", {})
        hour = doc_id.get("hour")

        if not hour:
            continue

        strokes = int(num(doc.get("strokes")))

        categories.append(hour)
        values.append(strokes)

    return categories, values


def get_ms_stroke_daily(
    db: Any,
    start: datetime,
    end: datetime,
    machine: str | None = None,
) -> tuple[list[str], list[int]]:
    """Return daily stroke buckets from machine_status.

    Returns (categories, values) where categories are "DD-MM-YYYY" labels
    and values are stroke counts. Sorted by date ascending.
    """

    if start is None or end is None:
        return [], []

    mongo_start = start.replace(tzinfo=None) if start.tzinfo is not None else start

    mongo_end = end.replace(tzinfo=None) if end.tzinfo is not None else end

    tm = {
        "start_time": {
            "$gte": mongo_start,
            "$lt": mongo_end,
        }
    }

    mc = ms_machine_match(machine)

    match = {"$and": [tm, mc]} if mc else tm

    cursor = db[MS_COL].aggregate(
        [
            {"$match": match},
            {
                "$group": {
                    "_id": {
                        "$dateToString": {
                            "format": "%d-%m-%Y",
                            "date": "$start_time",
                            "timezone": "Asia/Kolkata",
                        }
                    },
                    "strokes": {"$sum": {"$ifNull": ["$stroke_count", 0]}},
                }
            },
            {"$sort": {"_id": 1}},
        ],
        allowDiskUse=True,
        maxTimeMS=QUERY_MAX_TIME_MS,
    )

    categories: list[str] = []
    values: list[int] = []

    for doc in cursor:
        if doc.get("_id"):
            categories.append(doc["_id"])
            values.append(int(num(doc.get("strokes"))))

    return categories, values
