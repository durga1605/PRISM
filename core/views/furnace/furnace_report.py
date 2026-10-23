"""Furnace Data Logger Report views (`core.views.furnace.furnace_report`)."""

import io
import json
import re
import traceback
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from bson import ObjectId
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from core.utility.log import log_traceability

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )
except ImportError:
    colors = None
    landscape = letter = getSampleStyleSheet = None
    Paragraph = SimpleDocTemplate = Spacer = Table = TableStyle = None
    ImageReader = None

from core.mongo_connection import get_db_connection_machine
from core.plants import PLANT_NAMES, get_plant_display
from core.views.mainviews import mongo_login_required, resolve_plant_code

from .dashboard import get_cached_sqf_machine_ids

IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_PAGE_SIZE = 50
MAX_EXPORT_ROWS = 5000
MAX_RAW_FETCH = 150000
QUERY_MAX_TIME_MS = 30000

FURNACE_FALLBACK_NUMBERS = (1, 2, 3)

PERIOD_CHOICES = ("hour", "day", "week", "month")

_TAG_SQF_RE = re.compile(r"^SQF(\d+)_", re.I)
_SCANNED_SQF_RE = re.compile(r"^SQF[-_]?(\d+)", re.I)


def _parse_date(value):
    """Parse YYYY-MM-DD to date."""
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_timestamp(value, source_is_ist=False):
    """Normalize Mongo / epoch timestamps to timezone-aware datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST if source_is_ist else timezone.utc)
        return dt
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(cleaned)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=IST if source_is_ist else timezone.utc)
            return dt
        except ValueError:
            return None
    return None


def _doc_timestamp_ist(doc):
    """Resolve row timestamp in IST (primary filter field)."""
    for key, ist in (("timestamp_ist", True), ("timestamp", False)):
        ts = _parse_timestamp(doc.get(key), source_is_ist=ist)
        if ts:
            return ts.astimezone(IST)
    msg = doc.get("message")
    if isinstance(msg, dict):
        for key, ist in (("timestamp_ist", True), ("timestamp", False)):
            ts = _parse_timestamp(msg.get(key), source_is_ist=ist)
            if ts:
                return ts.astimezone(IST)
    return None


def _format_timestamp_display(dt):
    """Display format: DD-MM-YYYY HH:MM AM/PM."""
    if not dt:
        return "-"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    else:
        dt = dt.astimezone(IST)
    return dt.strftime("%d-%m-%Y %I:%M %p")


def _resolve_period_range(selected_date, period, hour_value=None):
    """
    Build IST [start, end) window from date + period.
    hour_value: 0-23 when period is hour.
    """
    if not selected_date:
        selected_date = datetime.now(IST).date()

    period = (period or "day").lower()
    if period not in PERIOD_CHOICES:
        period = "day"

    if period == "hour":
        hour = 0
        if hour_value is not None and str(hour_value).strip().isdigit():
            hour = max(0, min(23, int(hour_value)))
        start = datetime.combine(selected_date, time(hour, 0, 0), tzinfo=IST)
        end = start + timedelta(hours=1)
        return start, end

    if period == "day":
        start = datetime.combine(selected_date, time(0, 0, 0), tzinfo=IST)
        end = start + timedelta(days=1)
        return start, end

    if period == "week":
        start = datetime.combine(selected_date, time(0, 0, 0), tzinfo=IST)
        start = start - timedelta(days=start.weekday())
        end = start + timedelta(days=7)
        return start, end

    # month
    start = datetime.combine(selected_date.replace(day=1), time(0, 0, 0), tzinfo=IST)
    if start.month == 12:
        end = datetime(start.year + 1, 1, 1, tzinfo=IST)
    else:
        end = datetime(start.year, start.month + 1, 1, tzinfo=IST)
    return start, end


def _normalize_furnace_number(value):
    """Return SQF furnace number or None for ALL."""
    raw = str(value or "ALL").strip().upper()
    if raw in ("ALL", ""):
        return None
    if raw.startswith("SQF"):
        match = re.search(r"(\d+)", raw)
        return int(match.group(1)) if match else None
    match = re.search(r"(\d+)", raw)
    if not match:
        return None
    number = int(match.group(1))
    return number if number > 0 else None


def _furnace_label(number):
    return f"SQF {number}" if number else "All"


def _sqf_number_from_topic(topic):
    if not topic:
        return None
    match = re.search(r"SQF[-_]?(\d+)", str(topic), re.I)
    return int(match.group(1)) if match else None


def _discover_sqf_furnaces(db, plant_code=None):
    """Plant SQF furnace numbers — shared discovery with furnace dashboards."""
    if plant_code:
        try:
            return [
                int(mid[3:])
                for mid in get_cached_sqf_machine_ids(plant_code)
                if re.fullmatch(r"SQF\d+", mid)
            ]
        except Exception:
            log_traceability(
                f"Error discovering SQF furnaces for plant {plant_code}: "
                f"{traceback.format_exc()}"
            )

    numbers = set()
    sqf_col = _get_sqf_collection(db)

    try:
        topics = sqf_col.distinct(
            "topic",
            {"topic": {"$regex": r"factory/opcua/SQF", "$options": "i"}},
            maxTimeMS=8000,
        )
        for topic in topics:
            n = _sqf_number_from_topic(topic)
            if n:
                numbers.add(n)
    except Exception:
        log_traceability(
            f"Error discovering SQF furnaces from topics: {traceback.format_exc()}"
        )

    try:
        cursor = (
            sqf_col.find(
                {
                    "$or": [
                        {"message.name": {"$regex": r"^SQF\d+_", "$options": "i"}},
                        {"name": {"$regex": r"^SQF\d+_", "$options": "i"}},
                    ]
                },
                {"message.name": 1, "name": 1},
            )
            .limit(3000)
            .max_time_ms(8000)
        )
        for doc in cursor:
            record = _record_from_doc(doc)
            tag = (record or doc).get("name") or ""
            tag_match = _TAG_SQF_RE.match(str(tag))
            if tag_match:
                numbers.add(int(tag_match.group(1)))
    except Exception:
        log_traceability(
            f"Error discovering SQF furnaces from tags: {traceback.format_exc()}"
        )

    if numbers:
        return sorted(numbers)

    if "heat_treatment" in set(db.list_collection_names()):
        try:
            scanned = db["heat_treatment"].distinct("scanned_machine", maxTimeMS=8000)
            for name in scanned:
                n = _sqf_number_from_scanned(name)
                if n:
                    numbers.add(n)
        except Exception:
            log_traceability(
                f"Error discovering SQF furnaces from heat_treatment: {traceback.format_exc()}"
            )

    if not numbers:
        numbers.update(FURNACE_FALLBACK_NUMBERS)
    return sorted(numbers)


def _furnace_options_for_plant(plant_code):
    """Build furnace dropdown from sqf_data + heat_treatment for the plant."""
    options = [{"value": "ALL", "label": "All"}]
    numbers = list(FURNACE_FALLBACK_NUMBERS)
    if plant_code:
        try:
            db = get_db_connection_machine(plant_code)
            numbers = _discover_sqf_furnaces(db, plant_code=plant_code)
        except Exception:
            log_traceability(
                f"Error discovering SQF furnaces for plant {plant_code}: {traceback.format_exc()}"
            )
    for n in numbers:
        options.append({"value": str(n), "label": f"SQF {n}"})
    return options


def _machine_topics(furnace_number):
    """Mongo topic strings for one SQF furnace."""
    n = int(furnace_number)
    return [
        f"factory/opcua/SQF{n}",
        f"factory/opcua/SQF_{n}",
        f"factory/opcua/SQF-{n:02d}",
    ]


def _machine_topic_query(furnace_number):
    """Mongo filter for one SQF furnace topic (exact + regex spellings)."""
    n = int(furnace_number)
    topics = _machine_topics(n)
    return {
        "$or": [
            {"topic": {"$in": topics}},
            {
                "topic": {
                    "$regex": rf"SQF[-_]?0?{n}(?:[^0-9]|$)",
                    "$options": "i",
                }
            },
        ]
    }


def _topic_matches_furnace(topic, furnace_number):
    """True when Mongo topic belongs to the selected SQF."""
    if not furnace_number:
        return bool(_sqf_number_from_topic(topic))
    return _sqf_number_from_topic(topic) == int(furnace_number)


def _doc_projection():
    return {
        "_id": 1,
        "message": 1,
        "name": 1,
        "value": 1,
        "timestamp": 1,
        "timestamp_ist": 1,
        "topic": 1,
    }


def _all_furnace_topic_query():
    """Mongo filter for any SQF furnace topic."""
    return {"topic": {"$regex": r"factory/opcua/SQF", "$options": "i"}}


def _timestamp_ist_query(range_start, range_end):
    """Primary timestamp filter using timestamp (UTC)."""
    range_start_utc = range_start.astimezone(timezone.utc)
    range_end_utc = range_end.astimezone(timezone.utc)
    return {"timestamp": {"$gte": range_start_utc, "$lt": range_end_utc}}


def _get_sqf_collection(db):
    """Return sqf_data telemetry collection for the plant."""
    names = set(db.list_collection_names())
    if "sqf_data" in names:
        return db["sqf_data"]
    for name in ("sfq_data", "mqtt_data", "opcua_data"):
        if name in names:
            return db[name]
    return db["sqf_data"]


def _parameter_catalog(furnace_numbers=None):
    """Known logger parameters for dropdown (tags from sqf_data naming)."""
    suffixes = [
        "FURNACE_TEMP_PV",
        "FURNACE_TEMP_SP",
        "FURNACE_CP_PV",
        "FURNACE_CP_SP",
        "OIL_TEMP_L_PV",
        "OIL_TEMP_R_PV",
        "OIL_TEMP_SP",
        "CHARGE_NUMBER",
        "Furnace_RPM",
        "Agt1_RPM",
        "Agt2_RPM",
        "AGIT_SPEED_PV",
        "AGIT_SPEED_SP",
        "IDEAL_AGIT_SPEED",
        "Alarm1",
        "Alarm2",
        "Alarm3",
        "Alarm4",
    ]
    if furnace_numbers is None:
        numbers = list(FURNACE_FALLBACK_NUMBERS)
    elif isinstance(furnace_numbers, int):
        numbers = [furnace_numbers]
    else:
        numbers = list(furnace_numbers) or list(FURNACE_FALLBACK_NUMBERS)
    tags = []
    seen = set()
    for n in numbers:
        machine_id = f"SQF{n}"
        legacy = f"SQF{n}A"
        candidates = [f"{machine_id}_{s}" for s in suffixes]
        candidates.extend(
            [
                f"{legacy}_CP_PV",
                f"{legacy}_CP_SP",
                f"{legacy}_TP_PV",
                f"{legacy}_OIL_TEMP_PV",
            ]
        )
        for tag in candidates:
            if tag not in seen:
                seen.add(tag)
                tags.append(tag)
    tags.sort()
    return tags


def _record_from_doc(doc):
    """Extract tag record from nested or flat Mongo document."""
    if not doc:
        return None
    msg = doc.get("message")
    if isinstance(msg, dict) and msg.get("name"):
        return msg
    if doc.get("name") is not None:
        return doc
    return None


def _record_value(record):
    if not record:
        return None
    value = record.get("value")
    if value is None:
        return None
    try:
        if isinstance(value, (int, float)):
            num = float(value)
        else:
            num = float(str(value).strip())
        if num.is_integer():
            return int(num)
        return round(num, 3)
    except (TypeError, ValueError):
        return str(value)


def _furnace_number_from_doc(doc):
    topic = doc.get("topic") or ""
    match = re.search(r"SQF[-_]?(\d+)", str(topic), re.I)
    if match:
        return int(match.group(1))
    record = _record_from_doc(doc)
    if record:
        tag = record.get("name") or ""
        tag_match = _TAG_SQF_RE.match(str(tag))
        if tag_match:
            return int(tag_match.group(1))
    return None


def _build_heat_treatment_query(
    range_start, range_end, furnace_number=None, charge_number=None
):
    """Mongo filter for charges active during the report window."""
    query = {
        "start_time": {"$lt": range_end},
        "end_time": {"$gte": range_start},
    }
    if furnace_number:
        scanned = f"SQF-{int(furnace_number):02d}"
        query["scanned_machine"] = scanned
    if charge_number:
        query["chargeno"] = {"$regex": re.escape(charge_number), "$options": "i"}
    return query


def _format_nested_list(items, key):
    """Join nested list field values for display."""
    if not items or not isinstance(items, list):
        return "-"
    values = []
    for item in items:
        if isinstance(item, dict):
            val = item.get(key)
            if val:
                values.append(str(val))
        elif item:
            values.append(str(item))
    return ", ".join(values) if values else "-"


def _cycle_duration_display(start, end):
    """Human-readable cycle duration."""
    if not start or not end:
        return "-"
    minutes = (end - start).total_seconds() / 60.0
    if minutes <= 0:
        return "-"
    if minutes >= 60:
        hours = int(minutes // 60)
        remainder = int(minutes % 60)
        return f"{hours}h {remainder}m"
    return f"{int(round(minutes))} min"


def _normalize_ist_datetime(value):
    """Parse and normalize a timestamp to IST."""
    ts = _parse_timestamp(value)
    if not ts:
        return None
    if ts.tzinfo is None:
        return ts.replace(tzinfo=IST)
    return ts.astimezone(IST)


def _row_from_heat_treatment_doc(doc):
    """Map one heat_treatment document to a table row."""
    start = _normalize_ist_datetime(doc.get("start_time"))
    end = _normalize_ist_datetime(doc.get("end_time"))
    furnace_number = _sqf_number_from_scanned(doc.get("scanned_machine"))
    return {
        "charge_number": (doc.get("chargeno") or "").strip() or "-",
        "batch_numbers": _format_nested_list(doc.get("batch_no"), "batch_no"),
        "operator_id": doc.get("operator_id") or "-",
        "machine": doc.get("scanned_machine") or "-",
        "furnace": (
            _furnace_label(furnace_number)
            if furnace_number
            else (doc.get("scanned_machine") or "-")
        ),
        "process_name": doc.get("process_name") or "-",
        "start_time": _format_timestamp_display(start),
        "end_time": _format_timestamp_display(end) if end else "-",
        "duration": _cycle_duration_display(start, end),
        "work_orders": _format_nested_list(doc.get("work_orders"), "workorder_no"),
        "start_sort": start.isoformat() if start else "",
        "start_iso": start.isoformat() if start else "",
        "end_iso": end.isoformat() if end else "",
        "furnace_number": furnace_number,
    }


def _fetch_heat_treatment_rows(filters):
    """Load heat_treatment charge details for the same report filters."""
    plant_code = filters["plant_code"]
    if not plant_code:
        return []

    db = get_db_connection_machine(plant_code)
    if "heat_treatment" not in db.list_collection_names():
        return []

    query = _build_heat_treatment_query(
        filters["range_start"],
        filters["range_end"],
        filters["furnace_number"],
        filters["charge_number"] or None,
    )
    projection = {
        "_id": 0,
        "chargeno": 1,
        "batch_no": 1,
        "operator_id": 1,
        "scanned_machine": 1,
        "process_name": 1,
        "start_time": 1,
        "end_time": 1,
        "work_orders": 1,
    }

    try:
        cursor = (
            db["heat_treatment"]
            .find(query, projection)
            .sort("start_time", -1)
            .limit(200)
            .max_time_ms(10000)
        )
        docs = list(cursor)
    except Exception:
        return []

    rows = [_row_from_heat_treatment_doc(doc) for doc in docs]
    rows.sort(key=lambda item: item.get("start_sort") or "", reverse=True)
    for idx, row in enumerate(rows, start=1):
        row["row_num"] = idx
    return rows


def _load_charge_windows(db, range_start, range_end, furnace_number=None):
    """Load heat_treatment charge windows overlapping the query range."""
    query = _build_heat_treatment_query(range_start, range_end, furnace_number)

    rows = []
    try:
        cursor = (
            db["heat_treatment"]
            .find(
                query,
                {
                    "_id": 0,
                    "chargeno": 1,
                    "scanned_machine": 1,
                    "start_time": 1,
                    "end_time": 1,
                },
            )
            .max_time_ms(5000)
            .limit(200)
        )

        for doc in cursor:
            start = _normalize_ist_datetime(doc.get("start_time"))
            end = _normalize_ist_datetime(doc.get("end_time"))
            if not start:
                continue
            if not end:
                continue
            number = _sqf_number_from_scanned(doc.get("scanned_machine"))
            rows.append(
                {
                    "charge_no": (doc.get("chargeno") or "").strip(),
                    "furnace_number": number,
                    "start": start,
                    "end": end,
                }
            )
    except Exception:
        return []
    return rows


def _sqf_number_from_scanned(name):
    if not name:
        return None
    match = _SCANNED_SQF_RE.match(str(name).strip())
    return int(match.group(1)) if match else None


def _charge_for_row(charge_windows, furnace_number, ts):
    if not ts or not furnace_number:
        return "-"
    for window in charge_windows:
        if window.get("furnace_number") != furnace_number:
            continue
        if window["start"] <= ts <= window["end"]:
            return window.get("charge_no") or "-"
    return "-"


def _parse_filters(payload):
    """Normalize request filters from GET/POST/JSON."""
    if hasattr(payload, "get"):
        data = payload
    else:
        data = {}

    plant_code = resolve_plant_code(
        (data.get("plant") or data.get("plant_code") or "").strip()
    )
    furnace_number = _normalize_furnace_number(data.get("furnace"))
    parameter = (data.get("parameter") or "ALL").strip()
    charge_number = (data.get("charge_number") or "").strip()
    selected_date = _parse_date(data.get("date"))
    period = (data.get("period") or "day").strip().lower()
    hour_value = data.get("hour")

    try:
        page = max(1, int(data.get("page") or 1))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = max(1, min(200, int(data.get("page_size") or DEFAULT_PAGE_SIZE)))
    except (TypeError, ValueError):
        page_size = DEFAULT_PAGE_SIZE

    range_start, range_end = _resolve_period_range(selected_date, period, hour_value)
    charge_start = _parse_timestamp(data.get("charge_start"))
    charge_end = _parse_timestamp(data.get("charge_end"))
    if charge_start and charge_end and charge_end >= charge_start:
        range_start = charge_start.astimezone(IST)
        range_end = charge_end.astimezone(IST) + timedelta(microseconds=1)
        if not furnace_number:
            furnace_number = _normalize_furnace_number(data.get("charge_furnace"))
        charge_number = (data.get("charge_number") or "").strip()
    return {
        "plant_code": plant_code,
        "furnace_number": furnace_number,
        "parameter": parameter,
        "charge_number": charge_number,
        "selected_date": selected_date,
        "period": period,
        "hour": hour_value,
        "range_start": range_start,
        "range_end": range_end,
        "page": page,
        "page_size": page_size,
    }


def _build_fast_query(filters):
    """
    Fast sqf_data query: _id time window + topic (+ optional tag name).
    Avoids slow timestamp field scans that hit MaxTimeMSExpired.
    """
    range_start = filters["range_start"]
    range_end = filters["range_end"]
    clauses = []
    try:
        oid_start = ObjectId.from_datetime(
            range_start.astimezone(timezone.utc).replace(tzinfo=None)
        )
        oid_end = ObjectId.from_datetime(
            range_end.astimezone(timezone.utc).replace(tzinfo=None)
        )
        clauses.append({"_id": {"$gte": oid_start, "$lt": oid_end}})
    except (TypeError, ValueError):
        clauses.append(_timestamp_ist_query(range_start, range_end))

    furnace_number = filters["furnace_number"]
    if furnace_number:
        clauses.append(_machine_topic_query(furnace_number))
    else:
        clauses.append(_all_furnace_topic_query())

    parameter = (filters.get("parameter") or "ALL").strip()
    if parameter.upper() != "ALL":
        clauses.append(
            {
                "$or": [
                    {"message.name": parameter},
                    {"name": parameter},
                ]
            }
        )

    return {"$and": clauses}


def _values_equal(left, right):
    """True when two logger values represent the same reading."""
    if left == right:
        return True
    if left is None or right is None:
        return False
    try:
        return float(left) == float(right)
    except (TypeError, ValueError):
        return str(left) == str(right)


def _variation_key(row):
    """Group key for change-only collapse."""
    return (
        row.get("furnace_number"),
        row.get("parameter"),
        row.get("charge_number"),
    )


def _collapse_to_variations(rows):
    """
    Keep first reading and each value change per furnace/parameter/charge.
    Drops repeated readings (e.g. 115 at 8:00 and 8:10 → one row).
    """
    if not rows:
        return []

    rows.sort(key=lambda item: item.get("timestamp_sort") or "")
    collapsed = []
    last_values = {}

    for row in rows:
        key = _variation_key(row)
        value = row.get("value")
        previous = last_values.get(key)

        if previous is None:
            row = dict(row)
            row["remarks"] = "Initial"
            collapsed.append(row)
            last_values[key] = value
            continue

        if not _values_equal(previous, value):
            row = dict(row)
            row["remarks"] = "Changed"
            collapsed.append(row)
            last_values[key] = value

    return collapsed


def _row_from_doc(  # pylint: disable=too-many-arguments
    doc,
    plant_name,
    plant_code,
    charge_windows,
    charge_filter,
    furnace_filter,
    parameter_filter,
    range_start,
    range_end,
):
    """Map one sqf_data document to a table row, or None if filtered out."""
    ts = _doc_timestamp_ist(doc)
    if not ts or ts < range_start or ts >= range_end:
        return None

    topic = doc.get("topic") or ""
    furnace_number = furnace_filter or _sqf_number_from_topic(topic)
    if not furnace_number or not _topic_matches_furnace(topic, furnace_filter):
        return None

    record = _record_from_doc(doc)
    tag = (record or {}).get("name") or doc.get("name") or "-"

    if parameter_filter and parameter_filter.upper() != "ALL":
        if parameter_filter.lower() != tag.lower():
            return None

    value = _record_value(record or doc)
    charge_no = _charge_for_row(charge_windows, furnace_number, ts)

    if charge_filter and charge_filter.lower() not in (charge_no or "").lower():
        return None

    return {
        "plant": plant_name,
        "plant_code": plant_code,
        "furnace": _furnace_label(furnace_number),
        "furnace_number": furnace_number,
        "charge_number": charge_no or "-",
        "parameter": tag,
        "value": value if value is not None else "-",
        "timestamp": _format_timestamp_display(ts),
        "timestamp_sort": ts.isoformat(),
        "remarks": "",
    }


def _fetch_logger_rows(filters, *, paginate=True, export=False):
    """
    Query sqf_data via fast _id+topic window; map charge_no from heat_treatment.
    Collapses second-level readings to value-change rows only.
    """
    plant_code = filters["plant_code"]
    if not plant_code:
        raise ValueError("Plant is required.")

    db = get_db_connection_machine(plant_code)
    collection = _get_sqf_collection(db)
    charge_windows = _load_charge_windows(
        db, filters["range_start"], filters["range_end"], filters["furnace_number"]
    )

    if filters["charge_number"]:
        charge_windows = [
            w
            for w in charge_windows
            if filters["charge_number"].lower() in (w.get("charge_no") or "").lower()
        ]
        if not charge_windows:
            return [], 0, False

    query = _build_fast_query(filters)
    raw_limit = MAX_RAW_FETCH

    try:
        cursor = (
            collection.find(query, _doc_projection())
            .sort("_id", 1)
            .limit(raw_limit)
            .max_time_ms(QUERY_MAX_TIME_MS)
        )
        docs = list(cursor)
    except Exception as exc:
        raise RuntimeError(f"MongoDB query failed: {exc}") from exc

    plant_name = get_plant_display(plant_code, "")
    charge_filter = filters["charge_number"]
    furnace_filter = filters["furnace_number"]
    matched = []

    for doc in docs:
        row = _row_from_doc(
            doc,
            plant_name,
            plant_code,
            charge_windows,
            charge_filter,
            furnace_filter,
            filters["parameter"],
            filters["range_start"],
            filters["range_end"],
        )
        if row:
            matched.append(row)

    collapsed = _collapse_to_variations(matched)
    truncated = len(docs) >= raw_limit
    total = len(collapsed)

    if paginate and not export:
        start_idx = (filters["page"] - 1) * filters["page_size"]
        page_rows = collapsed[start_idx : start_idx + filters["page_size"]]
    else:
        page_rows = collapsed[:MAX_EXPORT_ROWS]

    for idx, row in enumerate(page_rows, start=1):
        row["row_num"] = (filters["page"] - 1) * filters["page_size"] + idx

    return page_rows, total, truncated


def _request_payload(request):
    if request.method == "POST":
        if request.content_type and "application/json" in request.content_type:
            try:
                return json.loads(request.body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return {}
        return request.POST
    return request.GET


def _plant_options(session_plant_code="", session_plant_name=""):
    """Return only the plant matching the session plant code."""
    options = []
    if session_plant_code in PLANT_NAMES:
        options.append(
            {"code": session_plant_code, "name": PLANT_NAMES[session_plant_code]}
        )
    elif session_plant_code:
        options.append(
            {
                "code": session_plant_code,
                "name": get_plant_display(session_plant_code, session_plant_name),
            }
        )
    return options


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


@mongo_login_required
@require_GET
def data_logger_report_page(request):
    """Render Furnace Data Logger Report page."""
    session_plant = (request.session.get("plant_code") or "").strip()
    session_name = (request.session.get("plant_name") or "").strip()
    default_date = datetime.now(IST).date().isoformat()
    default_hour = datetime.now(IST).hour

    furnace_options = _furnace_options_for_plant(session_plant)
    furnace_numbers = [
        int(opt["value"]) for opt in furnace_options if opt["value"] != "ALL"
    ]

    return render(
        request,
        "Furnace/data_logger_report/report.html",
        {
            "plant_options": _plant_options(session_plant, session_name),
            "default_plant_code": session_plant,
            "default_date": default_date,
            "default_hour": default_hour,
            "furnace_options": furnace_options,
            "parameter_options": ["ALL"] + _parameter_catalog(furnace_numbers),
            "period_choices": PERIOD_CHOICES,
            "hour_options": list(range(24)),
        },
    )


@mongo_login_required
@require_POST
def data_logger_report_query(request):
    """AJAX endpoint — paginated logger rows."""
    payload = _request_payload(request)
    filters = _parse_filters(payload)

    if not filters["plant_code"]:
        filters["plant_code"] = resolve_plant_code(
            (request.session.get("plant_code") or "").strip()
        )

    if not filters["plant_code"]:
        return JsonResponse({"error": "Plant is required."}, status=400)

    try:
        rows, total, truncated = _fetch_logger_rows(filters, paginate=True)
    except Exception as exc:
        log_traceability(f"Data logger query failed: {traceback.format_exc()}")
        return JsonResponse({"error": str(exc)}, status=500)

    try:
        heat_treatment_rows = _fetch_heat_treatment_rows(filters)
    except Exception:
        log_traceability(f"Heat treatment lookup failed: {traceback.format_exc()}")
        heat_treatment_rows = []

    total_pages = max(1, (total + filters["page_size"] - 1) // filters["page_size"])
    return JsonResponse(
        {
            "rows": rows,
            "heat_treatment_rows": heat_treatment_rows,
            "heat_treatment_total": len(heat_treatment_rows),
            "page": filters["page"],
            "page_size": filters["page_size"],
            "total": total,
            "total_pages": total_pages,
            "truncated": truncated,
            "variation_mode": True,
            "range_start": filters["range_start"].isoformat(),
            "range_end": filters["range_end"].isoformat(),
        }
    )


def _export_rows(filters):
    filters = dict(filters)
    filters["page"] = 1
    filters["page_size"] = MAX_EXPORT_ROWS
    return _fetch_logger_rows(filters, paginate=False, export=True)[0]


def _write_excel_sheet(ws, headers, rows, row_mapper):
    """Write headers + rows to an openpyxl worksheet."""
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(color="FFFFFF", bold=True)
    for col, title in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for row_idx, row in enumerate(rows, start=2):
        for col_idx, value in enumerate(row_mapper(row, row_idx), start=1):
            ws.cell(row=row_idx, column=col_idx, value=value)

    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)


@mongo_login_required
@require_GET
def data_logger_report_export_excel(request):
    """Export filtered rows to Excel."""
    filters = _parse_filters(request.GET)
    if not filters["plant_code"]:
        filters["plant_code"] = resolve_plant_code(
            (request.session.get("plant_code") or "").strip()
        )
    if not filters["plant_code"]:
        return JsonResponse({"error": "Plant is required."}, status=400)

    try:
        rows = _export_rows(filters)
        heat_treatment_rows = _fetch_heat_treatment_rows(filters)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)

    wb = Workbook()
    ws = wb.active
    ws.title = "Data Logger"
    logger_headers = [
        "#",
        "Plant",
        "SQF",
        "Charge Number",
        "Parameter",
        "Value",
        "Timestamp",
        "Remarks",
    ]
    _write_excel_sheet(
        ws,
        logger_headers,
        rows,
        lambda row, row_idx: [
            row_idx - 1,
            row.get("plant"),
            row.get("furnace"),
            row.get("charge_number"),
            row.get("parameter"),
            row.get("value"),
            row.get("timestamp"),
            row.get("remarks"),
        ],
    )

    if heat_treatment_rows:
        ht_ws = wb.create_sheet("Heat Treatment")
        ht_headers = [
            "#",
            "Charge No",
            "Batch No",
            "Operator ID",
            "Machine",
            "Process",
            "Start Time",
            "End Time",
            "Duration",
            "Work Orders",
        ]
        _write_excel_sheet(
            ht_ws,
            ht_headers,
            heat_treatment_rows,
            lambda row, row_idx: [
                row_idx - 1,
                row.get("charge_number"),
                row.get("batch_numbers"),
                row.get("operator_id"),
                row.get("machine"),
                row.get("process_name"),
                row.get("start_time"),
                row.get("end_time"),
                row.get("duration"),
                row.get("work_orders"),
            ],
        )

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    filename = f"furnace_data_logger_{filters['plant_code']}.xlsx"
    response = HttpResponse(
        stream.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@mongo_login_required
@require_GET
def data_logger_report_export_pdf(request):
    """Export filtered rows — PDF via reportlab, or JSON fallback for client PDF."""
    filters = _parse_filters(request.GET)
    if not filters["plant_code"]:
        filters["plant_code"] = resolve_plant_code(
            (request.session.get("plant_code") or "").strip()
        )
    if not filters["plant_code"]:
        return JsonResponse({"error": "Plant is required."}, status=400)

    try:
        rows = _export_rows(filters)
        heat_treatment_rows = _fetch_heat_treatment_rows(filters)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)

    if request.GET.get("format") == "json":
        return JsonResponse({"rows": rows, "heat_treatment_rows": heat_treatment_rows})

    if colors is None:
        return JsonResponse(
            {
                "rows": rows,
                "heat_treatment_rows": heat_treatment_rows,
                "fallback": "client",
                "message": "Server PDF library unavailable; use client export.",
            }
        )

    buffer = io.BytesIO()
    page_width, page_height = landscape(letter)
    side_margin = 24
    image_dir = Path(__file__).resolve().parents[2] / "static" / "assets" / "images"
    logo_paths = (
        image_dir / "LGB_Logo.png",
        image_dir / "Rolon Logo.png",
    )
    logos = [
        ImageReader(str(path))
        for path in logo_paths
        if ImageReader is not None and path.exists()
    ]

    def draw_page_header(canvas_obj, doc_obj):
        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica-Bold", 14)
        canvas_obj.setFillColor(colors.HexColor("#27376f"))
        canvas_obj.drawCentredString(
            page_width / 2, page_height - 24, "FURNACE DATA LOGGER REPORT"
        )
        for index, logo in enumerate(logos):
            image_width, image_height = logo.getSize()
            width = image_width * 20 / image_height
            x = side_margin if index == 0 else page_width - side_margin - width
            canvas_obj.drawImage(
                logo,
                x,
                page_height - 37,
                width=width,
                height=20,
                preserveAspectRatio=True,
            )
        canvas_obj.setFont("Helvetica", 7)
        canvas_obj.setFillColor(colors.HexColor("#646464"))
        canvas_obj.drawCentredString(
            page_width / 2,
            page_height - 42,
            "Generated: " + datetime.now(IST).strftime("%d/%m/%Y, %I:%M:%S %p"),
        )
        canvas_obj.setStrokeColor(colors.HexColor("#27376f"))
        canvas_obj.setLineWidth(0.5)
        canvas_obj.line(
            side_margin,
            page_height - 48,
            page_width - side_margin,
            page_height - 48,
        )
        canvas_obj.setFont("Helvetica", 7)
        canvas_obj.drawRightString(
            page_width - side_margin, 12, f"Page {canvas_obj.getPageNumber()}"
        )
        canvas_obj.restoreState()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        title="Furnace Data Logger",
        leftMargin=side_margin,
        rightMargin=side_margin,
        topMargin=60,
        bottomMargin=24,
    )
    styles = getSampleStyleSheet()
    story = [Spacer(1, 6)]

    if heat_treatment_rows:
        story.append(Paragraph("Heat Treatment Charges", styles["Heading2"]))
        story.append(Spacer(1, 6))
        ht_table_data = [
            [
                "#",
                "Charge",
                "Batch",
                "Operator",
                "Machine",
                "Process",
                "Start",
                "End",
                "Duration",
                "Work Orders",
            ]
        ]
        for idx, row in enumerate(heat_treatment_rows, start=1):
            ht_table_data.append(
                [
                    str(idx),
                    row.get("charge_number", ""),
                    row.get("batch_numbers", ""),
                    row.get("operator_id", ""),
                    row.get("machine", ""),
                    row.get("process_name", ""),
                    row.get("start_time", ""),
                    row.get("end_time", ""),
                    row.get("duration", ""),
                    row.get("work_orders", ""),
                ]
            )
        ht_table = Table(ht_table_data, repeatRows=1)
        ht_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#911616")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 6),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#F4F8FC")],
                    ),
                ]
            )
        )
        story.append(ht_table)
        story.append(Spacer(1, 16))
        story.append(Paragraph("Telemetry Variations", styles["Heading2"]))
        story.append(Spacer(1, 6))

    table_data = [
        [
            "#",
            "Plant",
            "SQF",
            "Charge",
            "Parameter",
            "Value",
            "Timestamp",
            "Remarks",
        ]
    ]
    for idx, row in enumerate(rows, start=1):
        table_data.append(
            [
                str(idx),
                row.get("plant", ""),
                row.get("furnace", ""),
                row.get("charge_number", ""),
                row.get("parameter", ""),
                str(row.get("value", "")),
                row.get("timestamp", ""),
                row.get("remarks", ""),
            ]
        )

    table = Table(table_data, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#911616")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F4F8FC")],
                ),
            ]
        )
    )
    story.append(table)
    doc.build(story, onFirstPage=draw_page_header, onLaterPages=draw_page_header)
    buffer.seek(0)

    filename = f"furnace_data_logger_{filters['plant_code']}.pdf"
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
