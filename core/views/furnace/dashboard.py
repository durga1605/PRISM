"""Furnace dashboard views and telemetry helpers."""

# pylint: disable=too-many-lines

import calendar
import io
import json
import re
import traceback
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from bson import ObjectId
from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET
from openpyxl import Workbook
from openpyxl.drawing.image import Image
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability
from core.utility.shift_utils import get_business_day, get_daily_window

FURNACE_STATUS_RUNNING = "RUNNING"
FURNACE_STATUS_IDLE = "IDLE"
FURNACE_STATUS_BREAKDOWN = "BREAKDOWN"
DATA_STALE_HOURS = 48
IST = timezone(timedelta(hours=5, minutes=30))

_TOPIC_SQF_RE = re.compile(r"factory/opcua/SQF[-_]?(\d+)", re.I)
_TAG_SQF_RE = re.compile(r"^SQF(\d+)_", re.I)
_SCANNED_SQF_RE = re.compile(r"^SQF[-_]?(\d+)", re.I)


def get_plant_code(request):
    """Retrieve plant code from session or query string."""
    return (
        request.GET.get("plant_code") or request.session.get("plant_code") or ""
    ).strip()


def _sqf_probe_filter():
    """Detect collections that contain SQF furnace telemetry."""
    return {
        "$or": [
            {"topic": {"$regex": r"SQF", "$options": "i"}},
            {"message.name": {"$regex": r"SQF|FURNACE|Furnace_RPM", "$options": "i"}},
            {"name": {"$regex": r"SQF|FURNACE|Furnace_RPM", "$options": "i"}},
        ]
    }


def _get_sqf_collection(db, plant_code=None):
    """
    Result is cached in Django cache for 30 minutes to avoid repeated probe queries.
    """
    # Fast path: check Django cache first (keyed by db name)
    db_name = getattr(db, "name", str(db))
    _cache_key = f"sqf_collection_name_{db_name}"
    _cached_name = None
    try:
        _cached_name = cache.get(_cache_key)
    except Exception:
        pass
    if _cached_name:
        try:
            return db[_cached_name]
        except Exception:
            pass
    try:
        names = set(db.list_collection_names())
    except Exception:
        log_traceability(
            level=0,
            message=f"Error listing Mongo collections for SQF discovery: {traceback.format_exc()}",
            plant_code=plant_code,
        )
        names = set()

    preferred = [
        "sqf_data",
        "sfq_data",
        "mqtt_data",
        "opcua_data",
        "mqtt_messages",
        "opcua_messages",
        "machine_telemetry",
        "telemetry",
    ]
    probe = _sqf_probe_filter()

    def _collection_matches(name):
        if name not in names:
            return False
        try:
            return bool(db[name].find_one(probe, {"_id": 1}, maxTimeMS=2500))
        except Exception:
            log_traceability(
                level=0,
                message=f"Error finding SQF collection: {traceback.format_exc()}",
                plant_code=plant_code,
            )
            return False

    def _return_col(col_name):
        """Cache the resolved collection name and return the collection."""
        try:
            cache.set(_cache_key, col_name, timeout=1800)
        except Exception:
            pass
        return db[col_name]

    for name in preferred:
        if _collection_matches(name):
            return _return_col(name)

    for name in sorted(names):
        lower = name.lower()
        if not any(
            token in lower
            for token in ("sqf", "sfq", "opc", "mqtt", "telemetry", "furnace")
        ):
            continue
        if _collection_matches(name):
            return _return_col(name)

    # Final fallback: return the first likely SQF/MQTT/OPCUA collection instead of
    # forcing sqf_data and failing silently when the real telemetry lives elsewhere.
    for name in preferred:
        if name in names:
            return _return_col(name)
    for name in sorted(names):
        lower = name.lower()
        if any(
            token in lower
            for token in ("sqf", "sfq", "opc", "mqtt", "telemetry", "furnace")
        ):
            return _return_col(name)
    fallback = (
        "sqf_data"
        if "sqf_data" in names
        else (next(iter(names)) if names else "sqf_data")
    )
    return _return_col(fallback)


def _normalize_machine_id(machine_id):
    machine_id = (machine_id or "SQF1").strip().upper()
    if not machine_id.startswith("SQF"):
        machine_id = f"SQF{machine_id}"
    match = re.match(r"^SQF(\d+)$", machine_id)
    if match:
        return f"SQF{int(match.group(1))}"
    return machine_id


def _machine_to_scanned_name(machine_id):
    match = re.match(r"^SQF(\d+)$", _normalize_machine_id(machine_id))
    if not match:
        return machine_id
    return f"SQF-{int(match.group(1)):02d}"


def _machine_display_label(machine_id):
    match = re.match(r"^SQF(\d+)$", _normalize_machine_id(machine_id))
    if match:
        return f"SQF-{int(match.group(1))}"
    return machine_id


def _sqf_number_from_topic(topic):
    if not topic:
        return None
    match = _TOPIC_SQF_RE.search(str(topic))
    return int(match.group(1)) if match else None


def _sqf_number_from_tag(tag):
    if not tag:
        return None
    match = _TAG_SQF_RE.match(str(tag))
    return int(match.group(1)) if match else None


def _sqf_number_from_scanned_name(name):
    if not name:
        return None
    match = _SCANNED_SQF_RE.match(str(name).strip())
    return int(match.group(1)) if match else None


def _discover_sqf_machines(db, max_time_ms=8000, plant_code=None):
    """
    Discover SQF numbers from available records and include numbering gaps.
    """
    numbers = set()
    topic_numbers = set()
    sqf_col = _get_sqf_collection(db, plant_code=plant_code)

    try:
        topics = sqf_col.distinct(
            "topic",
            {"topic": {"$regex": r"^factory/opcua/SQF"}},
            maxTimeMS=max_time_ms,
        )
        for topic in topics:
            n = _sqf_number_from_topic(topic)
            if n:
                numbers.add(n)
                topic_numbers.add(n)
    except Exception:
        log_traceability(
            level=0,
            message=f"Error discovering SQF machines from topics: {traceback.format_exc()}",
            plant_code=plant_code,
        )

    topic_ids = [f"SQF{number}" for number in sorted(topic_numbers)]
    print(
        f"Plant {plant_code or 'unknown'}: {len(topic_ids)} SQFs in topic keys "
        f"({', '.join(topic_ids) or 'none'})"
    )

    try:
        for doc in _scan_recent_docs(sqf_col, limit=8000, max_time_ms=max_time_ms):
            n = _sqf_number_from_topic(doc.get("topic"))
            if n:
                numbers.add(n)
            record = _record_from_doc(doc)
            if record:
                n = _sqf_number_from_tag(record.get("name"))
                if n:
                    numbers.add(n)
    except Exception:
        log_traceability(
            level=0,
            message=f"Error discovering SQF machines from recent docs: {traceback.format_exc()}",
            plant_code=plant_code,
        )

    try:
        if "heat_treatment" in set(db.list_collection_names()):
            scanned = db["heat_treatment"].distinct(
                "scanned_machine",
                {"scanned_machine": {"$regex": r"^SQF", "$options": "i"}},
                maxTimeMS=max_time_ms,
            )
            for name in scanned:
                n = _sqf_number_from_scanned_name(name)
                if n:
                    numbers.add(n)
    except Exception:
        log_traceability(
            level=0,
            message=f"Error discovering SQF machines from heat_treatment: {traceback.format_exc()}",
            plant_code=plant_code,
        )

    if not numbers:
        return ["SQF1"]
    numbers.update(range(1, max(numbers) + 1))
    return [f"SQF{n}" for n in sorted(numbers)]


def _parse_timestamp(value, source_is_ist=False):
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


def _to_chart_timestamp(value, source_is_ist=False):
    dt = _parse_timestamp(value, source_is_ist=source_is_ist)
    if dt:
        return int(dt.timestamp() * 1000)
    if isinstance(value, (int, float)):
        ts = float(value)
        return int(ts * 1000) if ts < 1e12 else int(ts)
    return None


def _record_chart_ms(record):
    dt = _record_timestamp(record)
    if dt:
        return int(dt.timestamp() * 1000)
    return None


def _doc_chart_ms(doc, record=None):
    """Resolve chart x (ms) from message record or document-level timestamps."""
    if not doc:
        return None
    if record is None:
        record = _record_from_doc(doc)
    if record:
        ts = _record_chart_ms(record)
        if ts is not None:
            return ts
    for key in ("timestamp_ist", "timestamp"):
        ts = _to_chart_timestamp(doc.get(key), source_is_ist=key == "timestamp_ist")
        if ts is not None:
            return ts
    msg = doc.get("message")
    if isinstance(msg, dict):
        for key in ("timestamp_ist", "timestamp"):
            ts = _to_chart_timestamp(msg.get(key), source_is_ist=key == "timestamp_ist")
            if ts is not None:
                return ts
    return None


def _format_dt(value):
    if not value:
        return "-"
    if value.tzinfo is None:
        value = value.replace(tzinfo=IST)
    return value.strftime("%d-%m-%Y %H:%M:%S")


def _looks_like_work_order_key(key):
    key = str(key).strip()
    return bool(re.match(r"^0\dW\d+", key, re.I))


def _sap_details_is_flat_record(sap_details):
    if not isinstance(sap_details, dict) or not sap_details:
        return False
    if any(_looks_like_work_order_key(key) for key in sap_details):
        return False
    return any(
        field in sap_details
        for field in ("OP_OLDMATERIAL", "WOQTY", "MATERIAL", "OP_MATERIAL")
    )


def _parse_qty_value(value):
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _format_qty_display(value):
    if value is None:
        return "-"
    if value == int(value):
        return str(int(value))
    return f"{value:g}"


def _first_sap_record_for_wo(sap_details, workorder_no):
    if not isinstance(sap_details, dict) or not workorder_no:
        return {}
    wo_key = str(workorder_no).strip()
    entry = sap_details.get(wo_key)
    if entry is None:
        for key, val in sap_details.items():
            if str(key).strip() == wo_key:
                entry = val
                break
    if isinstance(entry, list):
        if not entry:
            return {}
        first = entry[0]
        return first if isinstance(first, dict) else {}
    if isinstance(entry, dict):
        return entry
    return {}


def _enrich_batch_work_orders(charge_doc):
    """Build work-order rows and total batch qty from heat_treatment sap_details."""
    if not charge_doc:
        return [], None

    raw_work_orders = charge_doc.get("work_orders", [])
    sap_details = charge_doc.get("sap_details") or {}
    flat_sap = _sap_details_is_flat_record(sap_details)

    enriched = []
    batch_qty_total = 0.0
    has_qty = False

    for wo in raw_work_orders:
        if isinstance(wo, dict):
            wo_no = (wo.get("workorder_no") or wo.get("work_order") or "").strip()
        else:
            wo_no = str(wo).strip()
        if not wo_no:
            continue

        sap_rec = (
            _first_sap_record_for_wo(sap_details, wo_no)
            if not flat_sap
            else sap_details
        )
        if not isinstance(sap_rec, dict):
            sap_rec = {}

        op_oldmaterial = (
            sap_rec.get("OP_OLDMATERIAL")
            or sap_rec.get("op_oldmaterial")
            or (wo.get("op_oldmaterial") if isinstance(wo, dict) else None)
            or "-"
        )
        wo_qty_raw = sap_rec.get("WOQTY") or sap_rec.get("woqty")
        wo_qty_num = _parse_qty_value(wo_qty_raw)
        if wo_qty_num is not None:
            batch_qty_total += wo_qty_num
            has_qty = True

        enriched.append(
            {
                "workorder_no": wo_no,
                "op_oldmaterial": str(op_oldmaterial).strip() or "-",
                "wo_qty": (
                    _format_qty_display(wo_qty_num) if wo_qty_num is not None else "-"
                ),
            }
        )

    batch_qty = _format_qty_display(batch_qty_total) if has_qty else None
    return enriched, batch_qty


def _parse_shift_date_param(value):
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _shift_range_from_dates(start_date, end_date, plant_code=""):
    """
    IST shift window: start_date 08:00 → end_date 08:00.

    Shift 1 start time comes from PMS_shift_config (per plant) when
    available; otherwise falls back to 08:00.
    """
    if not start_date or not end_date:
        return None, None
    if start_date > end_date:
        start_date, end_date = end_date, start_date

    shift_start_hour = 8
    if plant_code:
        try:
            shifts = get_active_shifts(plant_code)
            if shifts:
                shift_start_hour = time.fromisoformat(shifts[0]["start_time"]).hour
        except Exception:
            shift_start_hour = 8

    range_start = datetime.combine(start_date, time(shift_start_hour, 0, 0), tzinfo=IST)
    if start_date == end_date:
        range_end = range_start + timedelta(days=1)
    else:
        range_end = datetime.combine(end_date, time(shift_start_hour, 0, 0), tzinfo=IST)

    now_ist = datetime.now(IST)
    range_end = min(range_end, now_ist)
    if range_start >= range_end:
        return None, None
    return range_start, range_end


def _today_shift_range_to_now():
    """Fallback only — used when PMS_shift_config is empty."""
    now_ist = datetime.now(IST)
    range_start = datetime.combine(now_ist.date(), time(8, 0, 0), tzinfo=IST)
    if now_ist < range_start:
        range_start -= timedelta(days=1)
    return range_start, now_ist


def _business_day_window_to_now(plant_code):
    """
    Active business-day window for the current IST moment.

    Source of truth: PMS_shift_config (per plant). Pulls Shift 1 start time
    (e.g. 08:00) and returns the full 24h cycle that contains `now`:

        [shift1_start on D-1, shift1_start on D) ∩ (-inf, now]

    so the dashboard always shows from the active Shift 1 start up to "now".
    Shift 1 / Shift 2 / Shift 3 timings all come from the same config.
    """
    now_ist = datetime.now(IST)
    try:
        business_day = get_business_day(now_ist, plant_code)
        start, end, _ = get_daily_window(business_day, plant_code)
    except Exception:
        return _today_shift_range_to_now()
    return start, min(end, now_ist)


def _full_shift_range_to_now():
    """Legacy 24h fallback."""
    now_ist = datetime.now(IST)
    range_start = datetime.combine(now_ist.date(), time(8, 0, 0), tzinfo=IST)
    if now_ist < range_start:
        range_start -= timedelta(days=1)
    range_end = range_start + timedelta(days=1)
    return range_start, min(range_end, now_ist)


def _shift_range_from_request(request):
    plant_code = (
        request.GET.get("plant_code") or request.session.get("plant_code") or ""
    ).strip()
    if request.GET.get("today_shift") == "1":
        return _business_day_window_to_now(plant_code)
    start = _parse_shift_date_param(request.GET.get("start_date"))
    end = _parse_shift_date_param(request.GET.get("end_date"))
    return _shift_range_from_dates(start, end, plant_code=plant_code)


def _is_today_window(range_start, range_end):
    """True when the requested window includes today's IST date."""
    if not range_start or not range_end:
        return False
    now_ist = datetime.now(IST)
    return range_start.date() <= now_ist.date() <= range_end.date()


def _has_any_data_today(collection, machine_id, max_time_ms=3000):
    """Fast check: does this machine have any telemetry for today (IST)?"""
    if collection is None or not machine_id:
        return True
    machine_id = _normalize_machine_id(machine_id)
    now_ist = datetime.now(IST)
    today_start = datetime.combine(now_ist.date(), time(0, 0, 0), tzinfo=IST)
    today_end = today_start + timedelta(days=1)
    topics = list(_machine_topics(machine_id))
    query = {"topic": {"$in": topics}} if topics else {}
    try:
        oid_start = ObjectId.from_datetime(
            today_start.astimezone(timezone.utc).replace(tzinfo=None)
        )
        oid_end = ObjectId.from_datetime(
            today_end.astimezone(timezone.utc).replace(tzinfo=None)
        )
        query["_id"] = {"$gte": oid_start, "$lt": oid_end}
        return collection.count_documents(query, maxTimeMS=max_time_ms) > 0
    except Exception:
        return True


def _has_machine_data_in_range(
    collection, machine_id, range_start, range_end, plant_code="", max_time_ms=1200
):
    """Check for one machine record in a time window without scanning its trends."""
    if collection is None or not machine_id:
        return None
    if not range_start or not range_end:
        return False

    try:
        id_start = ObjectId.from_datetime(
            (range_start - timedelta(hours=2))
            .astimezone(timezone.utc)
            .replace(tzinfo=None)
        )
        id_end = ObjectId.from_datetime(
            (range_end + timedelta(hours=2))
            .astimezone(timezone.utc)
            .replace(tzinfo=None)
        )
        time_clauses = [
            {
                "_id": {
                    "$gte": ObjectId.from_datetime(
                        range_start.astimezone(timezone.utc).replace(tzinfo=None)
                    ),
                    "$lt": ObjectId.from_datetime(
                        range_end.astimezone(timezone.utc).replace(tzinfo=None)
                    ),
                }
            }
        ]
        for field in (
            "timestamp",
            "timestamp_ist",
            "message.timestamp",
            "message.timestamp_ist",
        ):
            time_clauses.extend(
                [
                    {field: {"$gte": range_start, "$lt": range_end}},
                    {
                        field: {
                            "$gte": range_start.timestamp(),
                            "$lt": range_end.timestamp(),
                        }
                    },
                    {
                        field: {
                            "$gte": range_start.timestamp() * 1000,
                            "$lt": range_end.timestamp() * 1000,
                        }
                    },
                ]
            )

        machine_clauses = [_machine_topic_query(machine_id)]
        tag_queries = _machine_tag_queries(machine_id)
        machine_clauses.extend(
            tag_queries[index] for index in (0, 2) if index < len(tag_queries)
        )
        query = {
            "$and": [
                {"_id": {"$gte": id_start, "$lt": id_end}},
                {"$or": machine_clauses},
                _value_present_clause(),
                {"$or": time_clauses},
            ]
        }
        cursor = collection.find(query, {"_id": 1}).limit(1).max_time_ms(max_time_ms)
        return next(iter(cursor), None) is not None
    except Exception:
        log_traceability(
            level=0,
            message=f"Error checking SQF data for selected window: {traceback.format_exc()}",
            plant_code=plant_code,
        )
        return None


def _time_range_or_clause(range_start, range_end):
    """Simplified time range clause using most likely indexed fields."""
    return {
        "$or": [
            {"timestamp_ist": {"$gte": range_start, "$lt": range_end}},
            {"timestamp": {"$gte": range_start, "$lt": range_end}},
            {"message.timestamp_ist": {"$gte": range_start, "$lt": range_end}},
            {"message.timestamp": {"$gte": range_start, "$lt": range_end}},
        ]
    }


def _doc_in_time_range(doc, range_start, range_end):
    record = _record_from_doc(doc)
    if record:
        ts = _record_timestamp(record)
        if ts and range_start <= ts < range_end:
            return True
    for key in ("timestamp", "timestamp_ist"):
        ts = _parse_timestamp(doc.get(key), source_is_ist=key == "timestamp_ist")
        if ts and range_start <= ts < range_end:
            return True
    msg = doc.get("message")
    if isinstance(msg, dict):
        for key in ("timestamp", "timestamp_ist"):
            ts = _parse_timestamp(msg.get(key), source_is_ist=key == "timestamp_ist")
            if ts and range_start <= ts < range_end:
                return True
    return False


def _scan_limit_for_range(range_start, range_end):
    if not range_start or not range_end:
        return 1000
    hours = max((range_end - range_start).total_seconds() / 3600.0, 1.0)
    return min(20000, max(3000, int(hours * 30000)))


def _record_from_doc(doc):
    """Normalize nested (message.*) and flat (top-level) Mongo documents."""
    if not doc:
        return None
    msg = doc.get("message")
    if isinstance(msg, dict) and msg.get("name"):
        return msg
    if doc.get("name") is not None:
        return doc
    return None


def _record_timestamp(record):
    if not record:
        return None
    if record.get("timestamp_ist") is not None:
        return _parse_timestamp(record.get("timestamp_ist"), source_is_ist=True)
    return _parse_timestamp(record.get("timestamp"))


def _timestamp_from_doc(doc):
    """Resolve best timestamp from nested or flat Mongo telemetry document."""
    if not doc:
        return None
    record = _record_from_doc(doc)
    if record:
        ts = _record_timestamp(record)
        if ts:
            return ts
    for key in ("timestamp_ist", "timestamp"):
        ts = _parse_timestamp(doc.get(key), source_is_ist=key == "timestamp_ist")
        if ts:
            return ts
    msg = doc.get("message")
    if isinstance(msg, dict):
        for key in ("timestamp_ist", "timestamp"):
            ts = _parse_timestamp(msg.get(key), source_is_ist=key == "timestamp_ist")
            if ts:
                return ts
    return None


def _latest_machine_timestamp(
    collection, machine_id, max_time_ms=10000, plant_code=None
):
    """
    Newest timestamp for one SQF machine.

    """
    topic_query = _machine_topic_query(machine_id)
    if not topic_query:
        return None

    projection = {
        "message": 1,
        "name": 1,
        "timestamp": 1,
        "timestamp_ist": 1,
        "topic": 1,
    }
    sort_candidates = [
        [("message.timestamp_ist", -1)],
        [("message.timestamp", -1)],
        [("timestamp_ist", -1)],
        [("timestamp", -1)],
        [("_id", -1)],
    ]

    for sort_spec in sort_candidates:
        doc = None
        try:
            doc = collection.find_one(
                topic_query,
                projection,
                sort=sort_spec,
                maxTimeMS=max_time_ms,
            )
        except Exception:
            log_traceability(
                level=0,
                message=f"Error finding latest machine timestamp: {traceback.format_exc()}",
                plant_code=plant_code,
            )
            continue
        ts = _timestamp_from_doc(doc)
        if ts:
            return ts

    try:
        recent_docs = _scan_machine_docs(
            collection,
            machine_id,
            limit=500,
            max_time_ms=min(max_time_ms, 8000),
            plant_code=plant_code,
        )
        timestamps = [_timestamp_from_doc(doc) for doc in recent_docs]
        timestamps = [ts for ts in timestamps if ts]
        return max(timestamps) if timestamps else None
    except Exception:
        log_traceability(
            level=0,
            message=f"Error in latest timestamp fallback: {traceback.format_exc()}",
            plant_code=plant_code,
        )
    return None


def _record_numeric_value(record):
    """Return float value from a telemetry record, or None when unusable."""
    if not record:
        return None
    value = record.get("value")
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalize_cp_value(value):
    """Normalize CP value: 45 -> 0.45, 0.45 -> 0.45."""
    if value is None:
        return None
    try:
        val = float(value)
        if val > 1.0:
            return val / 100.0
        return val
    except (TypeError, ValueError):
        return None


def _machine_topic(machine_id):
    match = re.match(r"^SQF(\d+)$", _normalize_machine_id(machine_id))
    if not match:
        return None
    return f"factory/opcua/SQF_{int(match.group(1))}"


def _machine_topics(machine_id):
    """Topic strings used in Mongo for a given SQF machine (plant-specific variants)."""
    match = re.match(r"^SQF(\d+)$", _normalize_machine_id(machine_id))
    if not match:
        return set()
    n = int(match.group(1))
    return {
        f"factory/opcua/SQF{n}",
        f"factory/opcua/SQF_{n}",
        f"factory/opcua/SQF-{n:02d}",
    }


def _topic_matches_machine(doc_topic, machine_id, topic_set):
    """Accept exact topic matches and plant-specific SQF topic spellings."""
    if not doc_topic:
        return True
    if topic_set and doc_topic in topic_set:
        return True
    topic_n = _sqf_number_from_topic(doc_topic)
    match = re.match(r"^SQF(\d+)$", _normalize_machine_id(machine_id))
    return bool(topic_n and match and topic_n == int(match.group(1)))


def _machine_topic_query(machine_id):
    """Mongo filter for documents belonging to one SQF machine topic."""
    topics = list(_machine_topics(machine_id))
    match = re.match(r"^SQF(\d+)$", _normalize_machine_id(machine_id))
    if not match:
        return {"topic": {"$in": topics}} if topics else {}
    n = int(match.group(1))
    return {
        "$or": [
            {"topic": {"$in": topics}},
            {"topic": {"$regex": rf"SQF[-_]?0?{n}(?:[^0-9]|$)", "$options": "i"}},
        ]
    }


def _value_present_clause():
    """Mongo filter excluding null telemetry values (plant 004 ingestion issue)."""
    return {
        "$or": [
            {"message.value": {"$ne": None}},
            {"value": {"$ne": None}},
        ]
    }


def _with_value_filter(query):
    if not query:
        return _value_present_clause()
    return {"$and": [query, _value_present_clause()]}


def _machine_tag_queries(machine_id):
    """Mongo name/message.name filters for one SQF machine."""
    machine_id = _normalize_machine_id(machine_id)
    prefix = f"{machine_id}_"
    queries = [
        {"message.name": {"$regex": f"^{re.escape(prefix)}", "$options": "i"}},
        {"name": {"$regex": f"^{re.escape(prefix)}", "$options": "i"}},
    ]
    legacy = _legacy_tag_prefix(machine_id)
    if legacy:
        queries.extend(
            [
                {"message.name": {"$regex": f"^{re.escape(legacy)}", "$options": "i"}},
                {"name": {"$regex": f"^{re.escape(legacy)}", "$options": "i"}},
            ]
        )

    bare_metric_names = [
        "FURNACE_TEMP_PV",
        "FURNACE_TEMP_SP",
        "FURNACE_CP_PV",
        "FURNACE_CP_SP",
        "OIL_TEMP_L_PV",
        "OIL_TEMP_R_PV",
        "OIL_TEMP_SP",
        "OIL_TEMP_PV",
        "AGIT_SPEED_PV",
        "AGIT_SPEED_SP",
        "IDEAL_AGIT_SPEED",
        "Agt1_RPM",
        "Agt2_RPM",
        "Furnace_RPM",
        "Alarm1",
        "Alarm2",
        "Alarm3",
        "Alarm4",
    ]
    bare_pattern = "|".join(re.escape(tag) for tag in bare_metric_names)
    if bare_pattern:
        queries.extend(
            [
                {"message.name": {"$regex": f"^(?:{bare_pattern})$", "$options": "i"}},
                {"name": {"$regex": f"^(?:{bare_pattern})$", "$options": "i"}},
            ]
        )
    return queries


def _legacy_tag_prefix(machine_id):
    """Legacy OPC prefix used by SQF1/SQF2 (e.g. SQF1A, SQF2A)."""
    match = re.match(r"^SQF(\d+)$", _normalize_machine_id(machine_id))
    if not match:
        return None
    return f"SQF{int(match.group(1))}A"


FURNACE_CANONICAL_SUFFIX = {
    "temp_pv": "FURNACE_TEMP_PV",
    "temp_sp": "FURNACE_TEMP_SP",
    "cp_pv": "FURNACE_CP_PV",
    "cp_sp": "FURNACE_CP_SP",
    "oil_temp_l_pv": "OIL_TEMP_L_PV",
    "oil_temp_r_pv": "OIL_TEMP_R_PV",
    "oil_temp_sp": "OIL_TEMP_SP",
}


def _furnace_metric_tag_variants(machine_id):
    """
    Ordered OPC tag names per standardized metric.
    New-style tags are tried first; legacy SQF{n}A_* tags are fallbacks.
    """
    machine_id = _normalize_machine_id(machine_id)
    match = re.match(r"^SQF(\d+)$", machine_id)
    n = int(match.group(1)) if match else 1
    legacy = _legacy_tag_prefix(machine_id)

    def prefixed(suffix):
        return [suffix, f"{machine_id}_{suffix}"]

    variants = {
        "temp_pv": prefixed("FURNACE_TEMP_PV"),
        "temp_sp": prefixed("FURNACE_TEMP_SP"),
        "cp_pv": prefixed("FURNACE_CP_PV"),
        "cp_sp": prefixed("FURNACE_CP_SP"),
        "oil_temp_l_pv": prefixed("OIL_TEMP_L_PV"),
        "oil_temp_r_pv": prefixed("OIL_TEMP_R_PV"),
        "oil_temp_sp": prefixed("OIL_TEMP_SP"),
        "oil_temp_pv": prefixed("OIL_TEMP_L_PV") + prefixed("OIL_TEMP_PV"),
    }

    if legacy:
        variants["temp_pv"].extend([f"{legacy}_TP_PV"])
        variants["temp_sp"].extend([f"{legacy}_TP_SP", f"{legacy}_SQF{n}_TP_SP"])
        variants["cp_pv"].extend([f"{legacy}_CP_PV"])
        variants["cp_sp"].extend([f"{legacy}_CP_SP", f"{legacy}_SQF{n}_CP_SP"])
        variants["oil_temp_pv"].extend([f"{legacy}_OIL_TEMP_PV"])
        variants["oil_temp_sp"].extend([f"{legacy}_OIL_TEMP_SP"])

    for key in variants:
        seen = set()
        variants[key] = [t for t in variants[key] if not (t in seen or seen.add(t))]

    return variants


def _flatten_tag_variants(variant_map):
    """Unique tag names from a metric variant map, preserving order."""
    seen = set()
    tags = []
    for names in variant_map.values():
        for tag in names:
            if tag not in seen:
                seen.add(tag)
                tags.append(tag)
    return tags


def _pick_tag_value_priority(records, tag_variants, default=0):
    """Return value from the first available tag variant (priority order)."""
    for tag in tag_variants:
        record = records.get(tag)
        if not record:
            continue
        value = _record_numeric_value(record)
        if value is None:
            continue
        return value, tag
    return default, None


def resolve_furnace_tags(records, machine_id, defaults=None):
    """
    Resolve OPC records to standardized metric keys.
    Prefers new tag naming; falls back to legacy SQF{n}A_* equivalents.
    """
    variants = _furnace_metric_tag_variants(machine_id)
    defaults = defaults or {}
    metrics = {}
    matched = {}

    for key in ("temp_pv", "temp_sp", "cp_pv", "cp_sp", "oil_temp_sp"):
        value, tag = _pick_tag_value_priority(records, variants[key], default=None)

        # Normalize CP values
        if key in ("cp_pv", "cp_sp") and value is not None:
            value = _normalize_cp_value(value)

        metrics[key] = value if value is not None else defaults.get(key, 0)
        if tag:
            matched[key] = tag

    oil_l, oil_l_tag = _pick_tag_value_priority(
        records, variants["oil_temp_l_pv"], default=None
    )
    oil_r, oil_r_tag = _pick_tag_value_priority(
        records, variants["oil_temp_r_pv"], default=None
    )
    oil_pv, oil_pv_tag = _pick_tag_value_priority(
        records, variants["oil_temp_pv"], default=None
    )

    if oil_l is None and oil_pv is not None:
        oil_l = oil_pv
        if not oil_l_tag:
            oil_l_tag = oil_pv_tag

    metrics["oil_temp_l_pv"] = oil_l if oil_l is not None else 0
    metrics["oil_temp_r_pv"] = oil_r if oil_r is not None else 0
    metrics["oil_temp_pv"] = (
        oil_pv if oil_pv is not None else defaults.get("oil_temp_pv", 0)
    )

    if oil_l_tag:
        matched["oil_temp_l_pv"] = oil_l_tag
    if oil_r_tag:
        matched["oil_temp_r_pv"] = oil_r_tag
    if oil_pv_tag:
        matched["oil_temp_pv"] = oil_pv_tag

    return metrics, matched


def _metrics_to_canonical_kpis(metrics, machine_id):
    """Map standardized metrics onto legacy dashboard KPI keys for the UI."""
    machine_id = _normalize_machine_id(machine_id)
    kpis = {}
    for metric_key, suffix in FURNACE_CANONICAL_SUFFIX.items():
        kpis[f"{machine_id}_{suffix}"] = metrics.get(metric_key, 0)

    kpis[f"{machine_id}_OIL_TEMP_L_PV"] = (
        metrics.get("oil_temp_l_pv") or metrics.get("oil_temp_pv") or 0
    )
    kpis[f"{machine_id}_OIL_TEMP_R_PV"] = metrics.get("oil_temp_r_pv") or 0

    return kpis


def _bare_tag_suffixes(tag_names, machine_id):
    """Suffixes after machine prefix, plus any unprefixed tag names (e.g. Alarm1)."""
    machine_id = _normalize_machine_id(machine_id)
    prefix = f"{machine_id}_"
    suffixes = set()
    for tag in tag_names:
        if tag.startswith(prefix):
            suffixes.add(tag[len(prefix) :])
        else:
            suffixes.add(tag)
    return suffixes


def _canonical_tag_name(tag, machine_id, tag_set, bare_suffixes):
    """Map Mongo tag name to dashboard canonical key (e.g. SQF1_FURNACE_TEMP_PV)."""
    machine_id = _normalize_machine_id(machine_id)
    prefix = f"{machine_id}_"
    if tag in tag_set:
        return tag
    if tag.startswith(prefix):
        canonical = tag
        return canonical if canonical in tag_set else None
    if tag in bare_suffixes:
        canonical = f"{machine_id}_{tag}"
        return canonical if canonical in tag_set else tag
    return None


def _doc_projection():
    return {
        "message": 1,
        "name": 1,
        "value": 1,
        "timestamp": 1,
        "timestamp_ist": 1,
        "server": 1,
        "topic": 1,
    }


def _scan_recent_docs(collection, limit=2000, max_time_ms=25000):
    return list(
        collection.find({}, _doc_projection())
        .sort("_id", -1)
        .limit(limit)
        .max_time_ms(max_time_ms)
    )


def _scan_machine_docs(
    collection,
    machine_id,
    limit=500,
    max_time_ms=8000,
    plant_code=None,
    fallback_to_recent=True,
):
    """Fetch recent docs for one SQF — topic-filtered when possible (faster)."""
    machine_id = _normalize_machine_id(machine_id)
    projection = _doc_projection()
    seen_ids = set()
    docs = []

    def _extend(batch):
        for doc in batch:
            oid = doc.get("_id")
            if oid in seen_ids:
                continue
            seen_ids.add(oid)
            docs.append(doc)
            if len(docs) >= limit:
                break

    def _fetch(query, sort_field):
        return list(
            collection.find(query, projection)
            .sort(sort_field, -1)
            .limit(limit)
            .max_time_ms(max_time_ms)
        )

    base_queries = []
    topic_query = _machine_topic_query(machine_id)
    if topic_query:
        base_queries.append(topic_query)
    base_queries.extend(_machine_tag_queries(machine_id))
    queries = [_with_value_filter(query) for query in base_queries]

    for query in queries:
        try:
            _extend(_fetch(query, "_id"))
            if len(docs) >= limit:
                break
        except Exception:
            log_traceability(
                level=0,
                message=f"Error discovering SQF machines from queries: {traceback.format_exc()}",
                plant_code=plant_code,
            )

    if not docs:
        for query in base_queries:
            try:
                _extend(_fetch(query, "_id"))
                if len(docs) >= limit:
                    break
            except Exception:
                log_traceability(
                    level=0,
                    message=f"Error discovering SQF machines from queries: {traceback.format_exc()}",
                    plant_code=plant_code,
                )

    if docs:
        docs.sort(key=lambda d: d.get("_id"), reverse=True)
        return docs[:limit]

    if fallback_to_recent:
        return _scan_recent_docs(collection, limit=limit, max_time_ms=max_time_ms)
    return []


def _scan_machine_docs_in_range(  # pylint: disable=too-many-arguments
    collection,
    machine_id,
    range_start,
    range_end,
    limit=10000,
    max_time_ms=90000,
    plant_code=None,
    tag_names=None,
    fallback_to_recent=True,
):
    """Fetch SQF docs whose timestamps fall in [range_start, range_end)."""
    machine_id = _normalize_machine_id(machine_id)
    projection = _doc_projection()
    seen_ids = set()
    docs = []

    def _extend(batch):
        for doc in batch:
            oid = doc.get("_id")
            if oid in seen_ids:
                continue
            if not _doc_in_time_range(doc, range_start, range_end):
                continue
            seen_ids.add(oid)
            docs.append(doc)
            if len(docs) >= limit:
                break

    def _fetch(query, sort_field, sort_dir=-1):
        return list(
            collection.find(query, projection)
            .sort(sort_field, sort_dir)
            .limit(limit)
            .max_time_ms(max_time_ms)
        )

    # 1. _id range + topic filter (fast path, covers most plants).
    #    Sort ASC so oldest doc in window comes first.
    #    Widen ObjectId by 2h each side to absorb ingestion clock skew.
    id_bounds = {}
    try:
        oid_start = ObjectId.from_datetime(
            (range_start - timedelta(hours=2))
            .astimezone(timezone.utc)
            .replace(tzinfo=None)
        )
        oid_end = ObjectId.from_datetime(
            (range_end + timedelta(hours=2))
            .astimezone(timezone.utc)
            .replace(tzinfo=None)
        )
        id_bounds = {"_id": {"$gte": oid_start, "$lt": oid_end}}
        topics = list(_machine_topics(machine_id))

        query_parts = [id_bounds, _value_present_clause()]
        if topics:
            query_parts.append({"topic": {"$in": topics}})
        if tag_names:
            query_parts.append(
                {
                    "$or": [
                        {"message.name": {"$in": tag_names}},
                        {"name": {"$in": tag_names}},
                    ]
                }
            )
        path1_query = {"$and": query_parts}

        _extend(_fetch(path1_query, "_id", 1))
    except Exception:
        log_traceability(
            level=0,
            message=f"Error in topic+_id range query: {traceback.format_exc()}",
            plant_code=plant_code,
        )

    # 2. Legacy tag-prefix fallback — only when path 1 found nothing.
    if not docs:
        for tag_query in _machine_tag_queries(machine_id)[:1]:
            try:
                _extend(
                    _fetch(
                        (
                            {"$and": [tag_query, id_bounds, _value_present_clause()]}
                            if id_bounds
                            else {"$and": [tag_query, _value_present_clause()]}
                        ),
                        "_id",
                        1,
                    )
                )
                if docs:
                    break
            except Exception:
                log_traceability(
                    level=0,
                    message=f"Error in tag-prefix range query: {traceback.format_exc()}",
                    plant_code=plant_code,
                )

    # 3. Merge timestamp-range results only when _id path was incomplete.
    #    If path 1 returned enough docs we trust _id ordering (ingest _id ≈ ts)
    #    and skip the expensive second timestamp-range scan — this is the main
    #    cause of SQF3-style slowdowns.
    if collection is not None and len(docs) < limit:
        try:
            epoch_start = range_start.timestamp()
            epoch_end = range_end.timestamp()
            ts_clauses = [
                {"message.timestamp": {"$gte": epoch_start, "$lt": epoch_end}},
                {"message.timestamp_ist": {"$gte": epoch_start, "$lt": epoch_end}},
                {"timestamp": {"$gte": epoch_start, "$lt": epoch_end}},
                {"message.timestamp_ist": {"$gte": range_start, "$lt": range_end}},
                {"message.timestamp": {"$gte": range_start, "$lt": range_end}},
            ]
            ts_or = {"$or": ts_clauses}
            topics = list(_machine_topics(machine_id))
            base_clauses = [ts_or, _value_present_clause()]
            if topics:
                base_clauses.append({"topic": {"$in": topics}})
            if tag_names:
                base_clauses.append(
                    {
                        "$or": [
                            {"message.name": {"$in": tag_names}},
                            {"name": {"$in": tag_names}},
                        ]
                    }
                )
            ts_query = (
                {"$and": [id_bounds, *base_clauses]}
                if id_bounds
                else {"$and": base_clauses}
            )
            ts_docs = list(
                collection.find(ts_query, projection)
                .sort("_id", 1)
                .limit(limit)
                .max_time_ms(min(max_time_ms, 10000))
            )
            for d in ts_docs:
                if not _doc_in_time_range(d, range_start, range_end):
                    continue
                oid = d.get("_id")
                if oid in seen_ids:
                    continue
                seen_ids.add(oid)
                docs.append(d)
                if len(docs) >= limit:
                    break
        except Exception:
            log_traceability(
                level=0,
                message=f"Error in timestamp-range fallback: {traceback.format_exc()}",
                plant_code=plant_code,
            )

    # 4. Last-resort: large recent scan filtered in Python (no usable
    #    time index). Larger cap (25k) so the chart still covers the
    #    full 24h shift, not just the last few minutes.
    if fallback_to_recent and not docs and collection is not None:
        try:
            for doc in _scan_recent_docs(
                collection,
                limit=min(limit, 25000),
                max_time_ms=min(max_time_ms, 8000),
            ):
                if not _doc_in_time_range(doc, range_start, range_end):
                    continue
                oid = doc.get("_id")
                if oid in seen_ids:
                    continue
                seen_ids.add(oid)
                docs.append(doc)
                if len(docs) >= limit:
                    break
        except Exception:
            log_traceability(
                level=0,
                message=f"Error in recent-docs fallback: {traceback.format_exc()}",
                plant_code=plant_code,
            )

    docs.sort(key=lambda d: _doc_chart_ms(d) or 0)
    return docs[:limit]


def _scan_live_trend_docs(
    collection, machine_id, range_start, range_end, tag_names, latest_docs, plant_code
):
    """Sample live shift across time, then merge newest records for current values."""
    bucket_count = 5
    bucket_limit = 400
    duration = range_end - range_start
    docs_by_id = {}
    docs_without_id = []
    seen_without_id = set()

    def add_docs(batch):
        for doc in batch or []:
            if not _doc_in_time_range(doc, range_start, range_end):
                continue
            doc_id = doc.get("_id")
            if doc_id is None:
                doc_identity = id(doc)
                if doc_identity not in seen_without_id:
                    seen_without_id.add(doc_identity)
                    docs_without_id.append(doc)
            else:
                docs_by_id[doc_id] = doc

    for bucket in range(bucket_count):
        bucket_start = range_start + duration * (bucket / bucket_count)
        bucket_end = range_start + duration * ((bucket + 1) / bucket_count)
        bucket_docs = _scan_machine_docs_in_range(
            collection,
            machine_id,
            bucket_start,
            bucket_end,
            limit=bucket_limit,
            max_time_ms=1000,
            plant_code=plant_code,
            tag_names=tag_names,
            fallback_to_recent=False,
        )
        add_docs(bucket_docs)

    add_docs(latest_docs)
    docs = [*docs_by_id.values(), *docs_without_id]
    docs.sort(key=lambda doc: _doc_chart_ms(doc) or 0)
    return docs


def _extract_latest_from_scan(docs, tag_names, machine_id=None, topics=None):
    tag_set = set(tag_names)
    machine_id = _normalize_machine_id(machine_id)
    bare_suffixes = _bare_tag_suffixes(tag_names, machine_id)
    topic_set = set(topics) if topics else None
    results = {}

    def _store(record, canonical):
        if not record or not canonical:
            return
        if _record_numeric_value(record) is None:
            return
        ts = _record_timestamp(record)
        current = results.get(canonical)
        if not current:
            results[canonical] = record
            return
        if (ts or datetime.min.replace(tzinfo=timezone.utc)) > (
            _record_timestamp(current) or datetime.min.replace(tzinfo=timezone.utc)
        ):
            results[canonical] = record

    for doc in docs:
        record = _record_from_doc(doc)
        if not record:
            continue

        doc_topic = doc.get("topic")
        tag = record.get("name") or ""

        if (
            doc_topic
            and topic_set
            and not _topic_matches_machine(doc_topic, machine_id, topic_set)
        ):
            continue

        canonical = _canonical_tag_name(tag, machine_id, tag_set, bare_suffixes)
        if not canonical:
            continue

        legacy = _legacy_tag_prefix(machine_id)
        if (
            not doc_topic
            and canonical == tag
            and tag in bare_suffixes
            and not tag.startswith(f"{machine_id}_")
            and not (legacy and str(tag).startswith(legacy))
        ):
            continue

        if not record.get("server"):
            msg = doc.get("message")
            if isinstance(msg, dict) and msg.get("server"):
                record = {**record, "server": msg["server"]}

        _store(record, canonical)

    return results


def _build_trends_from_scan(  # pylint: disable=too-many-arguments
    docs,
    tag_variants,
    limit=50,
    machine_id=None,
    topics=None,
    time_start=None,
    time_end=None,
    plant_code=None,
):
    tag_set = set(t for t in tag_variants if t)
    if not tag_set:
        return []

    start_ms = int(time_start.timestamp() * 1000) if time_start else None
    end_ms = int(time_end.timestamp() * 1000) if time_end else None
    filtered = start_ms is not None and end_ms is not None

    machine_id = _normalize_machine_id(machine_id) if machine_id else None
    bare_suffixes = _bare_tag_suffixes(tag_set, machine_id) if machine_id else set()
    topic_set = set(topics) if topics else None

    points = []
    for doc in docs:
        doc_topic = doc.get("topic")
        if (
            doc_topic
            and topic_set
            and not _topic_matches_machine(doc_topic, machine_id, topic_set)
        ):
            continue

        record = _record_from_doc(doc)
        if not record:
            continue

        tag = record.get("name") or ""
        matched = tag in tag_set
        if not matched and machine_id:
            canonical = _canonical_tag_name(tag, machine_id, tag_set, bare_suffixes)
            if not canonical:
                continue
            legacy = _legacy_tag_prefix(machine_id)
            if (
                not doc_topic
                and tag in bare_suffixes
                and not tag.startswith(f"{machine_id}_")
                and not (legacy and str(tag).startswith(legacy))
            ):
                continue
            matched = True

        if not matched:
            continue

        ts = _doc_chart_ms(doc)
        val = _record_numeric_value(record)
        if ts is None or val is None:
            continue
        if filtered and (ts < start_ms or ts >= end_ms):
            continue
        try:
            points.append({"x": ts, "y": val})
        except (TypeError, ValueError):
            log_traceability(
                level=0,
                message=f"Error appending trend point: {traceback.format_exc()}",
                plant_code=plant_code,
            )
        if not filtered and len(points) >= limit:
            break
    return sorted(points, key=lambda x: x["x"])


def _build_trends_single_pass(  # pylint: disable=too-many-arguments
    docs,
    machine_id,
    topics,
    series_defs,
    time_start=None,
    time_end=None,
    max_points=None,
):
    """Build all trend series in one pass over docs.

    Each entry in series_defs is (key, tag_variants). Returns dict keyed by
    `key` with list of {"x": ms, "y": float} points, downsampled to
    `max_points` per series.
    """
    if not docs or not series_defs:
        return {key: [] for key, _ in series_defs}

    if max_points is None:
        max_points = TREND_DOWNSAMPLE_MAX

    machine_id = _normalize_machine_id(machine_id) if machine_id else None
    topic_set = set(topics) if topics else None

    # key -> (set of accepted tag variants, bucket list of (ts, val))
    buckets = {key: (set(tags or []), []) for key, tags in series_defs}
    all_tag_set = set()
    for tag_set, _ in buckets.values():
        all_tag_set |= tag_set

    start_ms = int(time_start.timestamp() * 1000) if time_start else None
    end_ms = int(time_end.timestamp() * 1000) if time_end else None
    filtered = start_ms is not None and end_ms is not None

    bare_suffixes = _bare_tag_suffixes(all_tag_set, machine_id) if machine_id else set()
    legacy_prefix = _legacy_tag_prefix(machine_id) if machine_id else None
    machine_prefix = f"{machine_id}_" if machine_id else ""

    for doc in docs:
        doc_topic = doc.get("topic")
        if (
            doc_topic
            and topic_set
            and not _topic_matches_machine(doc_topic, machine_id, topic_set)
        ):
            continue

        record = _record_from_doc(doc)
        if not record:
            continue

        tag = record.get("name") or ""
        if not tag:
            continue

        # Resolve to canonical and check if it matches any series.
        matched_key = None
        for key, (tag_set, _) in buckets.items():
            if tag in tag_set:
                matched_key = key
                break
        if matched_key is None and machine_id:
            canonical = _canonical_tag_name(tag, machine_id, all_tag_set, bare_suffixes)
            if not canonical:
                continue
            # Drop bare names that don't belong to this machine when no topic.
            if (
                not doc_topic
                and tag in bare_suffixes
                and not tag.startswith(machine_prefix)
                and not (legacy_prefix and str(tag).startswith(legacy_prefix))
            ):
                continue
            for key, (tag_set, _) in buckets.items():
                if canonical in tag_set or tag in tag_set:
                    matched_key = key
                    break
        if matched_key is None:
            continue

        ts = _doc_chart_ms(doc)
        val = _record_numeric_value(record)
        if ts is None or val is None:
            continue
        if matched_key in ("cp", "cp_sp"):
            val = _normalize_cp_value(val)
            if val is None:
                continue
        if filtered and (ts < start_ms or ts >= end_ms):
            continue

        buckets[matched_key][1].append((ts, val))

    out = {}
    for key, (_, points) in buckets.items():
        points.sort(key=lambda p: p[0])
        if max_points and len(points) > max_points:
            step = max(1, len(points) // max_points)
            sampled = points[::step]
            if sampled[-1] != points[-1]:
                sampled.append(points[-1])
            points = sampled
        out[key] = [{"x": ts, "y": val} for ts, val in points]
    return out


TREND_LIVE_LIMIT = 80
TREND_DOWNSAMPLE_MAX = 400


def _downsample_points(points, max_points=TREND_DOWNSAMPLE_MAX):
    if not points or len(points) <= max_points:
        return points
    step = max(1, len(points) // max_points)
    sampled = points[::step]
    if sampled[-1] is not points[-1]:
        sampled = sampled + [points[-1]]
    return sampled


def _downsample_trends(trends):
    if not isinstance(trends, dict):
        return trends
    out = dict(trends)
    for key in ("temp", "temp_sp", "cp", "cp_sp", "rpm"):
        if isinstance(out.get(key), list):
            out[key] = _downsample_points(out[key])
    if isinstance(out.get("oil"), list):
        out["oil"] = [
            {**item, "data": _downsample_points(item.get("data") or [])}
            for item in out["oil"]
        ]
    return out


def _find_latest_records(collection, tag_names, machine_id=None, max_time_ms=25000):
    """Load latest tag values using one indexed _id scan."""
    tag_names = [t for t in dict.fromkeys(tag_names) if t]
    if not tag_names:
        return {}

    try:
        docs = _scan_recent_docs(collection, max_time_ms=max_time_ms)
        topics = _machine_topics(machine_id) if machine_id else None
        return _extract_latest_from_scan(
            docs, tag_names, machine_id=machine_id, topics=topics
        )
    except Exception:
        return {}


def _machine_tag_variants(machine_id, suffixes):
    """Return tag names to try, including known alias spellings."""
    variants = []
    for suffix in suffixes:
        if isinstance(suffix, (list, tuple)):
            for item in suffix:
                variants.append(f"{machine_id}_{item}")
        else:
            variants.append(f"{machine_id}_{suffix}")
    return variants


def _pick_tag_value(records, tag_variants, default=0):
    best_record = None
    best_ts = None
    matched_tag = None
    for tag in tag_variants:
        record = records.get(tag)
        if not record or _record_numeric_value(record) is None:
            continue
        ts = _record_timestamp(record)
        if best_record is None or (ts and (best_ts is None or ts > best_ts)):
            best_record = record
            best_ts = ts
            matched_tag = tag
    if best_record is None:
        return default, matched_tag
    value = _record_numeric_value(best_record)
    if value is None:
        return default, matched_tag
    return value, matched_tag


def furnace_dashboard(request):
    """Main view for the SQF Furnace Monitoring Dashboard."""
    plant_code = get_plant_code(request)
    sqf_machines = []
    default_machine = "SQF1"

    if plant_code:
        try:
            machine_ids = get_cached_sqf_machine_ids(plant_code)

            requested = _normalize_machine_id(request.GET.get("machine"))
            default_machine = (
                requested
                if requested in machine_ids
                else (machine_ids[0] if machine_ids else "SQF1")
            )

            sqf_machines = [
                {
                    "id": machine_id,
                    "label": _machine_display_label(machine_id),
                    "selected": machine_id == default_machine,
                }
                for machine_id in machine_ids
            ]

        except Exception:
            log_traceability(
                request=request,
                level=0,
                message=f"Error discovering SQF machines: {traceback.format_exc()}",
                plant_code=plant_code,
            )
            sqf_machines = [{"id": "SQF1", "label": "SQF-1", "selected": True}]
            default_machine = "SQF1"
    else:
        sqf_machines = [{"id": "SQF1", "label": "SQF-1", "selected": True}]

    return render(
        request,
        "Furnace/dashboard.html",
        {
            "plant_code": plant_code,
            "sqf_machines": sqf_machines,
            "sqf_count": len(sqf_machines),
            "default_machine": default_machine,
        },
    )


@require_GET
def furnace_dashboard_data(request):  # pylint: disable=too-many-statements
    """
    AJAX endpoint to fetch latest furnace data and historical trends.
    Returns JSON data for updating the dashboard.
    Supports multiple machines (SQF1, SQF2, SQF3, SQF4, SQF5) via 'machine' parameter.
    """
    plant_code = get_plant_code(request)
    debug_mode = request.GET.get("debug") == "1"
    if not plant_code:
        return JsonResponse({"error": "Invalid plant code"}, status=400)

    machine_id = _normalize_machine_id(request.GET.get("machine", "SQF1"))
    lite = request.GET.get("lite") == "1" or request.GET.get("today_shift") == "1"
    live_snapshot = request.GET.get("today_shift") == "1"
    shift_start, shift_end = _shift_range_from_request(request)

    _cache_key = (
        f"furnace_dashboard_data_v5:"
        f"{plant_code}:{machine_id}:{lite}:{live_snapshot}:{request.GET.get('today_shift','')}"
        f":{request.GET.get('start_date','')}:{request.GET.get('end_date','')}"
    )
    try:
        _cached = cache.get(_cache_key)
    except Exception:
        _cached = None
    if _cached is not None:
        return JsonResponse(_cached)

    try:
        db = get_db_connection_machine(plant_code)
        sqf_data = _get_sqf_collection(db)
        if not live_snapshot:
            has_window_data = _has_machine_data_in_range(
                sqf_data,
                machine_id,
                shift_start,
                shift_end,
                plant_code=plant_code,
            )
            if has_window_data is None:
                return JsonResponse(
                    {
                        "error": (
                            "Unable to check SQF data for the selected date/time. "
                            "Please try again."
                        )
                    },
                    status=503,
                )
            if has_window_data is False:
                date_filter = None
                if shift_start and shift_end:
                    date_filter = {
                        "start_date": request.GET.get("start_date", ""),
                        "end_date": request.GET.get("end_date", ""),
                        "window_start": _format_dt(shift_start),
                        "window_end": _format_dt(shift_end),
                        "window_start_ms": int(shift_start.timestamp() * 1000),
                        "window_end_ms": int(shift_end.timestamp() * 1000),
                    }
                return JsonResponse(
                    {
                        "no_data": True,
                        "message": (
                            f"No data is available in DB for "
                            f"{_machine_display_label(machine_id)} for this date/time."
                        ),
                        "machine_id": machine_id,
                        "date_filter": date_filter,
                    }
                )

        heat_treatment = db["heat_treatment"]
        machine_id = _normalize_machine_id(machine_id)
        machine_topics = _machine_topics(machine_id)
        metric_variants = _furnace_metric_tag_variants(machine_id)

        auxiliary_tag_suffixes = {
            "AGIT_SPEED_PV": ["AGIT_SPEED_PV"],
            "AGIT_SPEED_SP": ["AGIT_SPEED_SP"],
            "Furnace_RPM": ["FURNACE_RPM", "Furnace_RPM"],
            "Agt1_RPM": ["Agt1_RPM"],
            "Agt2_RPM": ["Agt2_RPM"],
            "IDEAL_AGIT_SPEED": ["IDEAL_AGIT_SPEED"],
            "CHARGE_NUMBER": ["CHARGE_NUMBER", "CHARGE_NUMBER_1"],
        }

        alarm_tags = ["Alarm1", "Alarm2", "Alarm3", "Alarm4"]

        canonical_tags = _flatten_tag_variants(metric_variants)
        tag_lookup = {}
        for metric_key, variants in metric_variants.items():
            suffix = FURNACE_CANONICAL_SUFFIX.get(metric_key)
            if suffix:
                tag_lookup[f"{machine_id}_{suffix}"] = variants
            elif metric_key == "oil_temp_pv":
                tag_lookup[f"{machine_id}_OIL_TEMP_L_PV"] = variants

        for suffix, variants in auxiliary_tag_suffixes.items():
            names = _machine_tag_variants(machine_id, variants)
            tag_lookup[f"{machine_id}_{suffix}"] = names
            canonical_tags.extend(names)

        for a_tag in alarm_tags:
            canonical = f"{machine_id}_{a_tag}"
            tag_lookup[canonical] = [canonical, a_tag]
            canonical_tags.extend([canonical, a_tag])

        is_today_window = _is_today_window(shift_start, shift_end)
        # Live dashboard uses bounded recent data; date reports scan full range.
        skip_range_scan = live_snapshot
        recent_docs = _scan_machine_docs(
            sqf_data,
            machine_id,
            limit=2000 if live_snapshot else 200,
            max_time_ms=5000 if live_snapshot else 3000,
            fallback_to_recent=not live_snapshot,
        )
        trend_docs = recent_docs
        kpi_docs = recent_docs
        range_docs = []
        had_range_docs = False
        if live_snapshot and shift_start and shift_end:
            range_docs = _scan_live_trend_docs(
                sqf_data,
                machine_id,
                shift_start,
                shift_end,
                canonical_tags,
                recent_docs,
                plant_code,
            )
            had_range_docs = bool(range_docs)
        if shift_start and shift_end and not skip_range_scan:
            scan_limit = _scan_limit_for_range(shift_start, shift_end)
            range_docs = _scan_machine_docs_in_range(
                sqf_data,
                machine_id,
                shift_start,
                shift_end,
                limit=scan_limit,
                max_time_ms=30000 if is_today_window else 30000,
                tag_names=canonical_tags,
            )
        had_range_docs = bool(range_docs)
        if is_today_window and shift_start and shift_end and not live_snapshot:
            # The trend builder re-applies the shift window itself via _doc_chart_ms,
            # so we can safely feed it an unfiltered recent batch. But only do that
            # extra scan when the indexed range scan under-covers the window — that
            # happens for SQF3 (tz/epoch/tag-format quirks make _doc_in_time_range
            # / _id-range lookups over-filter, shrinking trends to ~30 min).
            _win_ms = int((shift_end - shift_start).total_seconds() * 1000)
            _coverage_ok = False
            if range_docs and _win_ms > 0:
                _ts_min = _ts_max = None
                for _d in range_docs:
                    _t = _doc_chart_ms(_d)
                    if _t is None:
                        continue
                    if _ts_min is None or _t < _ts_min:
                        _ts_min = _t
                    if _ts_max is None or _t > _ts_max:
                        _ts_max = _t
                if _ts_min and _ts_max and (_ts_max - _ts_min) >= 0.8 * _win_ms:
                    _coverage_ok = True
            if not _coverage_ok:
                try:
                    big_recent = _scan_machine_docs(
                        sqf_data,
                        machine_id,
                        limit=min(scan_limit, 8000),
                        max_time_ms=30000,
                    )
                    known_ids = {doc.get("_id") for doc in range_docs}
                    range_docs.extend(
                        doc
                        for doc in big_recent
                        if doc.get("_id") not in known_ids
                        and _doc_in_time_range(doc, shift_start, shift_end)
                    )
                    range_docs.sort(key=lambda doc: _doc_chart_ms(doc) or 0)
                    had_range_docs = bool(range_docs)
                except Exception:
                    log_traceability(
                        level=0,
                        message=(
                            "Error supplementing furnace trend range: "
                            f"{traceback.format_exc()}"
                        ),
                        plant_code=plant_code,
                    )
        trend_docs = range_docs or recent_docs
        kpi_docs = recent_docs if recent_docs else trend_docs

        records = _extract_latest_from_scan(
            kpi_docs,
            canonical_tags,
            machine_id=machine_id,
            topics=machine_topics,
        )

        use_recent_fallback = bool(
            live_snapshot and shift_start and shift_end and trend_docs
        ) or bool(is_today_window and shift_start and shift_end and not had_range_docs)

        metrics, matched_metrics = resolve_furnace_tags(records, machine_id)
        latest_values = _metrics_to_canonical_kpis(metrics, machine_id)
        matched_tags = dict(matched_metrics)

        # Derive latest timestamp from already-scanned docs — avoids a separate
        # DB waterfall call to _latest_machine_timestamp.
        latest_doc_dt = None
        for _doc in (*kpi_docs, *(() if trend_docs is kpi_docs else trend_docs)):
            ts = _timestamp_from_doc(_doc)
            if ts and (latest_doc_dt is None or ts > latest_doc_dt):
                latest_doc_dt = ts
        server_name = "-"

        for doc in trend_docs:
            doc_dt = _timestamp_from_doc(doc)
            if doc_dt and (latest_doc_dt is None or doc_dt > latest_doc_dt):
                latest_doc_dt = doc_dt
            record = _record_from_doc(doc) or {}
            doc_server = record.get("server") or doc.get("server")
            if doc_server and server_name == "-":
                server_name = str(doc_server)

        for tag in matched_tags.values():
            record = records.get(tag)
            if record:
                if server_name == "-":
                    server_name = record.get("server") or server_name
                msg_dt = _record_timestamp(record)
                if msg_dt and (latest_doc_dt is None or msg_dt > latest_doc_dt):
                    latest_doc_dt = msg_dt

        for canonical, variants in tag_lookup.items():
            if canonical in latest_values:
                continue
            value, matched = _pick_tag_value(records, variants, default=0)
            latest_values[canonical] = value
            if matched:
                matched_tags[canonical] = matched
                record = records.get(matched)
                if record:
                    if server_name == "-":
                        server_name = record.get("server") or server_name
                    msg_dt = _record_timestamp(record)
                    if msg_dt and (latest_doc_dt is None or msg_dt > latest_doc_dt):
                        latest_doc_dt = msg_dt

        if server_name == "-":
            try:
                for doc in _scan_machine_docs(
                    sqf_data,
                    machine_id,
                    limit=200,
                    max_time_ms=2500,
                    plant_code=plant_code,
                ):
                    record = _record_from_doc(doc) or {}
                    server = record.get("server") or doc.get("server")
                    if server:
                        server_name = str(server)
                        break
            except Exception:
                log_traceability(
                    level=0,
                    message=f"Error finding server fallback: {traceback.format_exc()}",
                    plant_code=plant_code,
                )

        charge_from_tag, charge_tag = _pick_tag_value(
            records,
            _machine_tag_variants(machine_id, auxiliary_tag_suffixes["CHARGE_NUMBER"]),
            default=None,
        )
        if charge_from_tag is not None and charge_from_tag > 0:
            matched_tags["CHARGE_NUMBER"] = charge_tag

        scanned_name = _machine_to_scanned_name(machine_id)
        latest_charge_doc = None
        charge_number = "N/A"
        work_orders = []
        batch_qty = "-"
        batch_details = "-"
        furnace_name = scanned_name
        start_time = "-"
        end_time = "-"

        latest_charge_doc = heat_treatment.find_one(
            {"scanned_machine": scanned_name},
            sort=[("start_time", -1)],
        )
        if not latest_charge_doc:
            latest_charge_doc = heat_treatment.find_one(
                {
                    "scanned_machine": {
                        "$regex": re.escape(scanned_name),
                        "$options": "i",
                    }
                },
                sort=[("start_time", -1)],
            )

        if latest_charge_doc:
            charge_number = latest_charge_doc.get("chargeno") or "N/A"
            furnace_name = latest_charge_doc.get("scanned_machine") or scanned_name
            start_time = _format_dt(latest_charge_doc.get("start_time"))
            end_time = _format_dt(latest_charge_doc.get("end_time"))
            batch_no = latest_charge_doc.get("batch_no", [])

            if isinstance(batch_no, list) and batch_no:
                batch_details = batch_no[0].get("batch_no", "-")
            else:
                batch_details = latest_charge_doc.get("process_name", "-")
            work_orders, batch_qty_value = _enrich_batch_work_orders(latest_charge_doc)
            if batch_qty_value is not None:
                batch_qty = batch_qty_value

        if charge_from_tag is not None and charge_from_tag > 0:
            charge_number = str(int(charge_from_tag))

        active_alarms = {}
        any_alarm_active = False
        for a_tag in alarm_tags:
            val = latest_values.get(f"{machine_id}_{a_tag}")
            if val is None:
                val = latest_values.get(a_tag)
            val = float(val or 0)
            active_alarms[a_tag] = val
            if val > 0:
                any_alarm_active = True

        alarm_status = "ACTIVE" if any_alarm_active else "NORMAL"

        if latest_doc_dt is None:
            furnace_status = FURNACE_STATUS_BREAKDOWN
        elif datetime.now(timezone.utc) - latest_doc_dt > timedelta(
            hours=DATA_STALE_HOURS
        ):
            furnace_status = FURNACE_STATUS_BREAKDOWN
        elif latest_charge_doc and not latest_charge_doc.get("end_time"):
            furnace_status = FURNACE_STATUS_RUNNING
        else:
            furnace_status = FURNACE_STATUS_IDLE

        trend_limit = TREND_LIVE_LIMIT if not (shift_start and shift_end) else None

        def get_trend_data(tag_variants, limit=trend_limit):
            effective_limit = (
                1_000_000 if shift_start and shift_end else (limit or TREND_LIVE_LIMIT)
            )
            return _build_trends_from_scan(
                trend_docs,
                tag_variants,
                limit=effective_limit,
                machine_id=machine_id,
                topics=machine_topics,
                time_start=shift_start,
                time_end=shift_end,
            )

        def trend_variants(metric_keys, canonical_suffix):
            if isinstance(metric_keys, str):
                metric_keys = [metric_keys]
            seen = set()
            ordered = []

            def add_tags(tags):
                for tag in tags or []:
                    if tag and tag not in seen:
                        seen.add(tag)
                        ordered.append(tag)

            for key in metric_keys:
                matched = matched_metrics.get(key)
                if matched:
                    add_tags([matched])
                add_tags(metric_variants.get(key))
            if not ordered:
                add_tags(tag_lookup.get(f"{machine_id}_{canonical_suffix}", []))
            return ordered

        rpm_tags = tag_lookup.get(f"{machine_id}_Furnace_RPM", [])

        # Build all trend series in a single pass over trend_docs (instead of
        # 7 × N iterations + per-series sorts). The 10s scan was previously
        # dominated by these repeated scans.
        trends = _build_trends_single_pass(
            trend_docs,
            machine_id=machine_id,
            topics=machine_topics,
            series_defs=[
                ("temp", trend_variants("temp_pv", "FURNACE_TEMP_PV")),
                ("temp_sp", trend_variants("temp_sp", "FURNACE_TEMP_SP")),
                ("cp", trend_variants("cp_pv", "FURNACE_CP_PV")),
                ("cp_sp", trend_variants("cp_sp", "FURNACE_CP_SP")),
                (
                    "oil_l",
                    trend_variants(["oil_temp_l_pv", "oil_temp_pv"], "OIL_TEMP_L_PV"),
                ),
                ("oil_r", trend_variants("oil_temp_r_pv", "OIL_TEMP_R_PV")),
                ("oil_sp", trend_variants("oil_temp_sp", "OIL_TEMP_SP")),
                ("rpm", rpm_tags),
            ],
            time_start=shift_start,
            time_end=shift_end,
            max_points=(
                TREND_DOWNSAMPLE_MAX
                if not (shift_start and shift_end)
                else TREND_DOWNSAMPLE_MAX
            ),
        )

        oil_l_tag = (
            matched_metrics.get("oil_temp_l_pv")
            or matched_metrics.get("oil_temp_pv")
            or f"{machine_id}_OIL_TEMP_L_PV"
        )
        oil_r_tag = (
            matched_metrics.get("oil_temp_r_pv") or f"{machine_id}_OIL_TEMP_R_PV"
        )
        oil_sp_tag = matched_metrics.get("oil_temp_sp") or f"{machine_id}_OIL_TEMP_SP"
        trends["oil"] = [
            {"tag": oil_l_tag, "data": trends.pop("oil_l", [])},
            {"tag": oil_r_tag, "data": trends.pop("oil_r", [])},
            {"tag": oil_sp_tag, "data": trends.pop("oil_sp", [])},
        ]
        if not (shift_start and shift_end):
            trends = _downsample_trends(trends)

        agitator_details = [
            {
                "description": "Overall",
                "sp": latest_values.get(f"{machine_id}_AGIT_SPEED_SP", 0),
                "pv": latest_values.get(f"{machine_id}_AGIT_SPEED_PV", 0),
            },
            {
                "description": "Agitator 1",
                "sp": latest_values.get(f"{machine_id}_AGIT_SPEED_SP", 0),
                "pv": latest_values.get(f"{machine_id}_Agt1_RPM", 0),
            },
            {
                "description": "Agitator 2",
                "sp": latest_values.get(f"{machine_id}_AGIT_SPEED_SP", 0),
                "pv": latest_values.get(f"{machine_id}_Agt2_RPM", 0),
            },
            {
                "description": "Ideal",
                "sp": latest_values.get(f"{machine_id}_IDEAL_AGIT_SPEED", 0),
                "pv": latest_values.get(f"{machine_id}_IDEAL_AGIT_SPEED", 0),
            },
        ]

        response_payload = {
            "metrics": metrics,
            "kpis": latest_values,
            "charge_number": charge_number,
            "batch": {
                "charge_number": charge_number,
                "work_orders": work_orders,
                "batch_qty": batch_qty,
                "batch_details": batch_details,
                "furnace_name": furnace_name,
                "start_time": start_time,
                "end_time": end_time,
            },
            "alarm_status": alarm_status,
            "alarms": active_alarms,
            "trends": trends,
            "machine_id": machine_id,
            "furnace_status": furnace_status,
            "last_update": _format_dt(latest_doc_dt),
            "server": server_name,
            "agitator_details": agitator_details,
            "fallback": use_recent_fallback,
        }
        if use_recent_fallback:
            response_payload["fallback_message"] = (
                "No data for selected window — showing latest available telemetry."
            )

        if shift_start and shift_end:
            response_payload["date_filter"] = {
                "start_date": request.GET.get("start_date", ""),
                "end_date": request.GET.get("end_date", ""),
                "window_start": _format_dt(shift_start),
                "window_end": _format_dt(shift_end),
                "window_start_ms": int(shift_start.timestamp() * 1000),
                "window_end_ms": int(shift_end.timestamp() * 1000),
            }
            # Legacy single-report payload key.
            response_payload["window"] = {
                "start": _format_dt(shift_start),
                "end": _format_dt(shift_end),
                "start_ms": int(shift_start.timestamp() * 1000),
                "end_ms": int(shift_end.timestamp() * 1000),
            }

        if debug_mode:
            non_zero = {
                k: v for k, v in latest_values.items() if v not in (0, 0.0, None)
            }
            response_payload["debug"] = {
                "plant_code": plant_code,
                "database": db.name,
                "collection": sqf_data.name,
                "machine_topics": sorted(machine_topics),
                "records_found": len(records),
                "recent_doc_count": len(recent_docs),
                "trend_doc_count": len(trend_docs),
                "trend_first_ts": (
                    _format_dt(_timestamp_from_doc(trend_docs[0]))
                    if trend_docs
                    else None
                ),
                "trend_last_ts": (
                    _format_dt(_timestamp_from_doc(trend_docs[-1]))
                    if trend_docs
                    else None
                ),
                "kpi_doc_count": len(kpi_docs),
                "shift_start": _format_dt(shift_start),
                "shift_end": _format_dt(shift_end),
                "matched_tags": matched_tags,
                "non_zero_kpis": non_zero,
                "latest_doc_dt": _format_dt(latest_doc_dt),
            }

        try:
            cache.set(_cache_key, response_payload, timeout=20)
        except Exception:
            pass
        return JsonResponse(response_payload)

    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def energy_monitoring(request):
    """Render furnace energy monitoring page."""
    plant_code = get_plant_code(request)
    return render(request, "Furnace/energy_monitoring.html", {"plant_code": plant_code})


def charge_analysis(request):
    """Render furnace charge analysis page."""
    plant_code = get_plant_code(request) or (request.session.get("plant_code") or "")
    now_ist = datetime.now(IST)
    default_start = now_ist.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    default_end = now_ist
    sqf_machines = (
        get_plant_sqf_options(plant_code)
        if plant_code
        else [{"id": "SQF1", "label": "SQF-1", "selected": True}]
    )
    return render(
        request,
        "Furnace/charge_analysis.html",
        {
            "plant_code": plant_code,
            "sqf_machines": sqf_machines,
            "default_start": default_start.strftime("%Y-%m-%d"),
            "default_end": default_end.strftime("%Y-%m-%d"),
        },
    )


def cycle_time_analysis(request):
    """Render furnace cycle time analysis page."""
    plant_code = get_plant_code(request)
    return render(
        request, "Furnace/cycle_time_analysis.html", {"plant_code": plant_code}
    )


def _to_epoch_seconds(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, datetime):
        dt = value
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _safe_datetime(value):
    if isinstance(value, datetime):
        return value
    return None


def _display_dt(value):
    dt = _safe_datetime(value)
    if not dt:
        return "-"
    return dt.strftime("%d/%m/%Y, %H:%M:%S")


def _normalize_machine(machine_name):
    return (machine_name or "").strip().upper()


def _current_month_key_ist():
    now = datetime.now(IST)
    return f"{now.year:04d}-{now.month:02d}"


def _month_bounds(month_key):
    if not month_key:
        month_key = _current_month_key_ist()
    try:
        year, month = month_key.split("-")
        year = int(year)
        month = int(month)
        start = datetime(year, month, 1, 0, 0, 0)
        _, last_day = calendar.monthrange(year, month)
        end = datetime(year, month, last_day, 23, 59, 59, 999999)
        return start, end
    except Exception:
        return None, None


def _find_opc_collection(db):
    """Return OPC/MQTT telemetry collection (same resolver as dashboard)."""
    return _get_sqf_collection(db)


def _charge_cp_context(scanned_machine):
    """Map heat_treatment scanned_machine to sqf_data topic + CP tag names."""
    machine = _normalize_machine(scanned_machine)
    number = _sqf_number_from_scanned_name(machine)
    if not number:
        return None

    machine_id = f"SQF{number}"
    variants = _furnace_metric_tag_variants(machine_id)
    pv_tags = variants.get("cp_pv") or []
    sp_tags = variants.get("cp_sp") or []
    if not pv_tags:
        return None

    return {
        "topics": list(_machine_topics(machine_id)),
        "pv_tags": set(pv_tags),
        "sp_tags": set(sp_tags),
        "primary_pv": pv_tags[0],
    }


def _fetch_charge_cp_points(
    opc_collection, ctx, start_dt, end_dt, max_time_ms=12000, plant_code=None
):
    """Fast sqf_data fetch: _id window + topic/tags, filter epoch in Python."""
    start_epoch = _to_epoch_seconds(start_dt)
    end_epoch = _to_epoch_seconds(end_dt)
    if start_epoch is None or end_epoch is None:
        return []

    tag_names = list(ctx["pv_tags"] | ctx["sp_tags"])
    query = {
        "topic": {"$in": ctx["topics"]},
        "message.name": {"$in": tag_names},
    }

    try:
        range_start = (
            start_dt.replace(tzinfo=timezone.utc)
            if start_dt.tzinfo is None
            else start_dt.astimezone(timezone.utc)
        )
        range_end = (
            end_dt.replace(tzinfo=timezone.utc)
            if end_dt.tzinfo is None
            else end_dt.astimezone(timezone.utc)
        )
        oid_start = ObjectId.from_datetime(range_start.replace(tzinfo=None))
        oid_end = ObjectId.from_datetime(
            (range_end + timedelta(minutes=1)).replace(tzinfo=None)
        )
        query["_id"] = {"$gte": oid_start, "$lte": oid_end}
    except Exception:
        log_traceability(
            level=0,
            message=f"Error fetching charge CP points: {traceback.format_exc()}",
            plant_code=plant_code,
        )

    docs = list(
        opc_collection.find(query, {"_id": 0, "message": 1})
        .sort("_id", 1)
        .limit(8000)
        .max_time_ms(max_time_ms)
    )

    points = []
    for row in docs:
        message = row.get("message", {}) if isinstance(row, dict) else {}
        tag = message.get("name")
        if tag not in ctx["pv_tags"] and tag not in ctx["sp_tags"]:
            continue
        ts = message.get("timestamp")
        value = message.get("value")
        if ts is None:
            continue
        try:
            ts = float(ts)
            value = float(value)
        except Exception:
            log_traceability(
                level=0,
                message=f"Error converting timestamp or value: {traceback.format_exc()}",
                plant_code=plant_code,
            )
        if ts < start_epoch or ts > end_epoch:
            continue
        points.append((ts, tag, value))

    points.sort(key=lambda item: item[0])
    return points


def _classify_charge_doc(doc, opc_collection, config):
    machine = _normalize_machine(doc.get("scanned_machine"))
    start_dt = _safe_datetime(doc.get("start_time"))
    end_dt = _safe_datetime(doc.get("end_time"))
    has_end_time = end_dt is not None
    if start_dt and end_dt and end_dt < start_dt:
        end_dt = start_dt

    result = {
        "charge_no": (doc.get("chargeno") or "").strip(),
        "machine": machine or "-",
        "machine_id": (
            f"SQF{_sqf_number_from_scanned_name(machine)}"
            if _sqf_number_from_scanned_name(machine)
            else (machine or "-")
        ),
        "start": _display_dt(start_dt),
        "end": _display_dt(end_dt) if has_end_time else "Not Completed",
        "start_date": start_dt.strftime("%Y-%m-%d") if start_dt else "",
        "start_time": start_dt.strftime("%H:%M:%S") if start_dt else "",
        "end_date": end_dt.strftime("%Y-%m-%d") if has_end_time and end_dt else "",
        "end_time": end_dt.strftime("%H:%M:%S") if has_end_time and end_dt else "",
        "has_end_time": has_end_time,
        "status": "GREEN",
        "violations": 0,
        "violated_kpis": [],
        "why": "No CP breach found in charge window.",
        "work_orders": [
            wo.get("workorder_no", "")
            for wo in doc.get("work_orders", [])
            if isinstance(wo, dict)
        ],
    }

    ctx = _charge_cp_context(machine)
    if not ctx or not start_dt or not end_dt or opc_collection is None:
        result["why"] = "Insufficient machine/window/opc mapping."
        return result

    points = _fetch_charge_cp_points(opc_collection, ctx, start_dt, end_dt)
    if not points:
        result["why"] = "No CP telemetry found in charge window."
        return result

    cp_threshold = float(config.get("cp_threshold", 90.0))
    breach_window_sec = int(config.get("window_minutes", 10)) * 60
    default_sp = float(config.get("default_sp", 90.0))

    current_sp = default_sp
    breach_start = None
    max_pv = None
    samples = 0
    primary_pv = ctx["primary_pv"]

    for ts, tag, value in points:
        samples += 1
        if tag in ctx["sp_tags"]:
            current_sp = value
            continue
        if tag not in ctx["pv_tags"]:
            continue

        max_pv = value if max_pv is None else max(max_pv, value)
        threshold = max(current_sp, cp_threshold)
        if value > threshold:
            if breach_start is None:
                breach_start = ts
            if ts - breach_start >= breach_window_sec:
                result["status"] = "RED"
                result["violations"] = 1
                result["violated_kpis"] = [tag or primary_pv]
                result["why"] = (
                    f"{tag or primary_pv} exceeded threshold {threshold:.2f} for >= "
                    f"{int(config.get('window_minutes', 10))} minutes "
                    f"(PV {value:.2f}, SP {current_sp:.2f})."
                )
                return result
        else:
            breach_start = None

    result["why"] = (
        f"No {int(config.get('window_minutes', 10))} minute continuous breach. "
        f"Samples={samples}, peak PV={max_pv if max_pv is not None else '-'}."
    )
    return result


@require_GET
def furnace_energy_data(request):
    """Return furnace energy monitoring JSON data."""
    plant_code = get_plant_code(request)
    try:
        db = get_db_connection_machine(plant_code)
        collection = db["furnace_energy"]
        data = list(collection.find({}, {"_id": 0}))
        return JsonResponse({"data": data})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def _ist(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def _as_ist_wall(dt):
    """Reinterpret a datetime's wall-clock as IST without shifting the instant."""
    if dt is None:
        return None
    return dt.replace(tzinfo=IST)


def _build_30sec_timeline(start_dt, end_dt):
    start_dt = _ist(start_dt)
    end_dt = _ist(end_dt)
    if not start_dt or not end_dt or end_dt < start_dt:
        return []
    step = timedelta(seconds=30)
    point_count = int((end_dt - start_dt) // step) + 1
    return [start_dt + step * index for index in range(point_count)]


def _carry_forward_points(series, timeline):
    """Last value at or before each timeline instant (step / carry-forward)."""
    out = []
    idx = 0
    latest = None
    for tl_ts in timeline:
        while idx < len(series) and series[idx][0] <= tl_ts:
            latest = series[idx][1]
            idx += 1
        out.append(latest)
    return out


def _resample_telemetry(docs, params, timeline):
    """Map raw telemetry docs onto a 30-second grid (last value carried forward)."""
    param_points = {p: [] for p in params}
    for doc in docs:
        record = _record_from_doc(doc)
        if not record:
            continue
        tag = record.get("name") or ""
        if tag not in param_points:
            continue
        ts = _ist(_timestamp_from_doc(doc))
        if ts is None:
            continue
        try:
            value = float(record.get("value"))
        except (TypeError, ValueError):
            continue
        param_points[tag].append((ts, value))

    for tag in param_points:
        param_points[tag].sort(key=lambda x: x[0])

    values_by_param = {
        p: _carry_forward_points(param_points[p], timeline) for p in params
    }
    result = []
    for i, tl_ts in enumerate(timeline):
        row = {"timestamp": tl_ts}
        for param in params:
            row[param] = values_by_param[param][i]
        result.append(row)
    return result


def _charge_excel_params(docs):
    """Return raw telemetry tag names, excluding alarms and numeric SP slots."""
    excluded = re.compile(r"(?:^|_)(?:Alarm\d*|SP\d+)$", re.IGNORECASE)
    return sorted(
        {
            record["name"]
            for doc in docs
            if (record := _record_from_doc(doc))
            and isinstance(record.get("name"), str)
            and record["name"]
            and not excluded.search(record["name"])
        }
    )


def _charge_excel_scan_limit(window_minutes):
    """Allow enough raw tag docs for 30-second sampling across charge window."""
    return min(250000, max(5000, int(window_minutes * 120)))


def _charge_excel_boundary(request, boundary, fallback):
    date_value = (request.GET.get(f"{boundary}_date") or "").strip()
    time_keys = (
        ("time_from", "start_time") if boundary == "start" else ("time_to", "end_time")
    )
    time_value = next(
        (request.GET.get(key, "").strip() for key in time_keys if request.GET.get(key)),
        "",
    )
    if not date_value and not time_value:
        return _as_ist_wall(fallback)
    if not date_value or not time_value:
        raise ValueError(f"Both {boundary} date and time are required.")
    try:
        return datetime.strptime(
            f"{date_value} {time_value}", "%Y-%m-%d %H:%M:%S"
        ).replace(tzinfo=IST)
    except ValueError as exc:
        raise ValueError(f"Invalid charge {boundary} date or time.") from exc


def _charge_excel_window(request, charge_doc):
    start_dt = _charge_excel_boundary(
        request, "start", _safe_datetime(charge_doc.get("start_time"))
    )
    end_dt = _charge_excel_boundary(
        request, "end", _safe_datetime(charge_doc.get("end_time"))
    )
    if start_dt and end_dt and end_dt < start_dt:
        raise ValueError("Charge end must be after charge start.")
    return start_dt, end_dt


def _add_charge_report_logos(sheet):
    logo_dir = Path(settings.BASE_DIR) / "core" / "static" / "assets" / "images"
    logos = (
        ("LGB_Logo.png", "A1"),
        ("Rolon Logo.png", "G1"),
    )
    sheet.row_dimensions[1].height = 48
    for filename, anchor in logos:
        logo_path = logo_dir / filename
        if not logo_path.is_file():
            raise FileNotFoundError(f"Report logo is missing: {filename}")
        image = Image(str(logo_path))
        image.height = 180 * image.height / image.width
        image.width = 180
        sheet.add_image(image, anchor)


def _write_excel_sheet(ws, headers, rows, row_mapper, freeze=True):
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(color="FFFFFF", bold=True)
    header_align = Alignment(horizontal="center", vertical="center")
    thin_border = Border(
        left=Side(style="thin", color="CCCCCC"),
        right=Side(style="thin", color="CCCCCC"),
        top=Side(style="thin", color="CCCCCC"),
        bottom=Side(style="thin", color="CCCCCC"),
    )

    for col, title in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = header_align
        cell.border = thin_border

    for row_idx, row in enumerate(rows, start=2):
        mapped = row_mapper(row, row_idx)
        for col_idx, value in enumerate(mapped, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.border = thin_border
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cell.number_format = "0.00"

    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)

    if freeze:
        ws.freeze_panes = "A2"
    ws.print_title_rows = "1:1"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


@require_GET
def furnace_charge_report_excel(request):
    plant_code = get_plant_code(request) or (request.session.get("plant_code") or "")
    if not plant_code:
        return JsonResponse({"error": "Plant code required."}, status=400)

    try:
        machine = (request.GET.get("machine") or "").strip()
        charge_no = (request.GET.get("charge_no") or "").strip()
        if not machine or not charge_no:
            return JsonResponse(
                {"error": "machine and charge_no required."}, status=400
            )

        db = get_db_connection_machine(plant_code)
        opc_collection = _get_sqf_collection(db, plant_code=plant_code)

        scanned_machine = _normalize_machine(machine)
        num = _sqf_number_from_scanned_name(machine)

        doc = None
        for field in ("chargeno", "charge_no", "chargeNumber"):
            doc = db["heat_treatment"].find_one(
                {field: charge_no},
                {"_id": 0},
            )
            if doc:
                break

        if doc:
            doc_machine = doc.get("scanned_machine", "")
            doc_num = _sqf_number_from_scanned_name(doc_machine)
            if num is not None and doc_num is not None and doc_num != num:
                doc = None

        if not doc:
            return JsonResponse({"error": "Charge not found."}, status=404)

        machine_id = (
            f"SQF{num}" if num is not None else _normalize_machine(scanned_machine)
        )
        try:
            start_dt, end_dt = _charge_excel_window(request, doc)
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        if not end_dt and start_dt:
            end_dt = datetime.now(IST)
        # heat_treatment start/end are an IST wall-clock returned tz-aware UTC by the
        # tz_aware Mongo client; telemetry timestamp_ist is real IST. The modal
        # chart stays aligned by interpreting this wall-clock as IST — mirror that
        # here so the scan window matches the telemetry IST timestamps (otherwise
        # the IST/UTC offset drops every doc and the telemetry columns come back
        # empty while the chart still renders).
        start_dt = _as_ist_wall(start_dt)
        end_dt = _as_ist_wall(end_dt)

        classification = _classify_charge_doc(
            doc,
            opc_collection,
            {"cp_threshold": 90, "window_minutes": 10, "default_sp": 90},
        )
        work_orders, _ = _enrich_batch_work_orders(doc)

        trend_docs = []
        telemetry_rows = []
        if start_dt and end_dt and opc_collection is not None:
            window_minutes = max(1, (end_dt - start_dt).total_seconds() / 60.0)
            window_hours = window_minutes / 60.0
            # Scale scan limit and timeout with window size so long charge
            # windows (overnight, multi-shift) return data for the full range.
            scan_limit = _charge_excel_scan_limit(window_minutes)
            if window_hours > 12:
                scan_timeout = 45000
            elif window_hours > 6:
                scan_timeout = 30000
            else:
                scan_timeout = 15000
            try:
                # Fast path: _id bounds + exact topic only. Skip wide fallbacks.
                oid_start = ObjectId.from_datetime(
                    start_dt.astimezone(timezone.utc).replace(tzinfo=None)
                )
                oid_end = ObjectId.from_datetime(
                    end_dt.astimezone(timezone.utc).replace(tzinfo=None)
                )
                id_bounds = {"_id": {"$gte": oid_start, "$lt": oid_end}}
                topics = list(_machine_topics(machine_id))
                val_clause = _value_present_clause()
                query = (
                    {"$and": [{"topic": {"$in": topics}}, id_bounds, val_clause]}
                    if topics
                    else {"$and": [id_bounds, val_clause]}
                )
                trend_docs = list(
                    opc_collection.find(query, _doc_projection())
                    .sort("_id", 1)
                    .limit(scan_limit)
                    .max_time_ms(scan_timeout)
                )
                # If topic scan empty, try tag-name regex once.
                if not trend_docs:
                    for tag_q in _machine_tag_queries(machine_id)[:1]:
                        trend_docs = list(
                            opc_collection.find(
                                {"$and": [tag_q, id_bounds, val_clause]},
                                _doc_projection(),
                            )
                            .sort("_id", 1)
                            .limit(scan_limit)
                            .max_time_ms(scan_timeout)
                        )
                        if trend_docs:
                            break
            except Exception:
                trend_docs = []
            machine_topics = set(_machine_topics(machine_id))
            # _id bounds already restrict to window — skip costly _doc_in_time_range re-filter
            # (tz interpretation mismatch can falsely drop docs that are in range).
            if trend_docs and machine_topics:
                trend_docs = [
                    d
                    for d in trend_docs
                    if not d.get("topic")
                    or _topic_matches_machine(
                        d.get("topic"), machine_id, machine_topics
                    )
                ]

        params = _charge_excel_params(trend_docs)

        wb = Workbook()
        ws_details = wb.active
        ws_details.title = "Charge Details"
        ws_wo = wb.create_sheet("Work Order Details")

        # Sheet 1: Charge Details
        start_d = start_dt.strftime("%d/%m/%Y") if start_dt else "-"
        start_t = start_dt.strftime("%H:%M:%S") if start_dt else "-"
        end_d = end_dt.strftime("%d/%m/%Y") if end_dt else "-"
        end_t = end_dt.strftime("%H:%M:%S") if end_dt else "-"
        status = classification.get("status", "-")
        violations = classification.get("violations", 0)
        violated = ", ".join(classification.get("violated_kpis") or []) or "-"

        details_data = [
            ["CHARGE REPORT"],
            [],
            ["Charge No", doc.get("chargeno", "-")],
            ["Machine", _machine_display_label(machine_id)],
            ["Start Date", start_d],
            ["Start Time", start_t],
            ["End Date", end_d],
            ["End Time", end_t],
            ["Status", status],
            ["Violations", violations],
            ["Violated KPI", violated],
        ]
        for r_idx, row in enumerate(details_data, start=1):
            for c_idx, val in enumerate(row, start=1):
                cell = ws_details.cell(row=r_idx, column=c_idx, value=val)
                if r_idx == 1:
                    cell.font = Font(bold=True, size=14)
                elif r_idx > 2 and c_idx == 1:
                    cell.font = Font(bold=True)

        ws_details.column_dimensions["A"].width = 18
        ws_details.column_dimensions["B"].width = 30
        ws_details.insert_rows(1, 4)
        ws_details.merge_cells("A5:H5")
        title_cell = ws_details["A5"]
        title_cell.fill = PatternFill("solid", fgColor="1F4E79")
        title_cell.font = Font(bold=True, color="FFFFFF", size=14)
        title_cell.alignment = Alignment(vertical="center")
        ws_details.row_dimensions[5].height = 26
        for column in "CDEFG":
            ws_details.column_dimensions[column].width = 14
        ws_details.column_dimensions["H"].width = 22
        _add_charge_report_logos(ws_details)

        # Sheet 2: Work Order Details
        wo_headers = ["Work Order", "Material", "WO Quantity"]
        _write_excel_sheet(
            ws_wo,
            wo_headers,
            work_orders,
            lambda row, row_idx: [
                row.get("workorder_no", "-"),
                row.get("op_oldmaterial", "-"),
                row.get("wo_qty", "-"),
            ],
            freeze=False,
        )

        # Sheet 3: 30-second telemetry
        if params and start_dt and end_dt:
            timeline = _build_30sec_timeline(start_dt, end_dt)
            if timeline:
                telemetry_rows = _resample_telemetry(trend_docs, params, timeline)
                tel_headers = ["Timestamp", "Date", "Time"] + params
                ws_telemetry = wb.create_sheet("30 Sec Telemetry")
                _write_excel_sheet(
                    ws_telemetry,
                    tel_headers,
                    telemetry_rows,
                    lambda row, row_idx: [
                        row["timestamp"].strftime("%d/%m/%Y %H:%M:%S"),
                        row["timestamp"].strftime("%d/%m/%Y"),
                        row["timestamp"].strftime("%H:%M:%S"),
                        *[row.get(p, "") for p in params],
                    ],
                )

        stream = io.BytesIO()
        wb.save(stream)
        stream.seek(0)
        filename = f"Charge_{charge_no}_{_machine_display_label(machine_id)}.xlsx"
        response = HttpResponse(
            stream.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response
    except Exception as exc:
        log_traceability(
            request=request,
            message=f"furnace_charge_report_excel failed: {traceback.format_exc()}",
            level=0,
            plant_code=plant_code,
        )
        return JsonResponse({"error": "Failed to generate Excel report."}, status=500)


def furnace_charge_data(request):
    """Return furnace charge analysis JSON data."""
    plant_code = get_plant_code(request) or (request.session.get("plant_code") or "")
    if not plant_code:
        return JsonResponse({"error": "Invalid plant code"}, status=400)

    try:
        db = get_db_connection_machine(plant_code)
        collection = db["heat_treatment"]
        opc_collection = _find_opc_collection(db)

        payload = {}
        if request.method == "POST":
            try:
                payload = json.loads(request.body.decode("utf-8") or "{}")
            except Exception:
                payload = {}
        else:
            payload = request.GET.dict()

        start_date_str = (payload.get("start_date") or "").strip()
        end_date_str = (payload.get("end_date") or "").strip()

        if not start_date_str:
            start_date_str = _current_month_key_ist() + "-01"
        if not end_date_str:
            end_date_str = (
                _current_month_key_ist() + "-" + str(datetime.now(IST).day).zfill(2)
            )

        machine_filter = _normalize_machine(payload.get("machine") or "ALL")
        status_filter = (payload.get("status") or "ALL").upper()
        config = {
            "cp_threshold": payload.get("cp_threshold", 90),
            "window_minutes": payload.get("window_minutes", 10),
            "default_sp": payload.get("default_cp_sp", 90),
        }

        import hashlib as _hashlib

        _cache_key = (
            "charge_data_"
            + _hashlib.md5(
                f"{plant_code}|{start_date_str}|{end_date_str}|{machine_filter}|{status_filter}|"
                f"{config['cp_threshold']}|{config['window_minutes']}|{config['default_sp']}".encode()
            ).hexdigest()
        )
        _cached = None
        try:
            _cached = cache.get(_cache_key)
        except Exception:
            pass
        if _cached is not None:
            return JsonResponse(_cached)

        query = {}
        if machine_filter != "ALL":
            query["scanned_machine"] = machine_filter

        try:
            start_dt = datetime.strptime(start_date_str, "%Y-%m-%d").replace(
                hour=0, minute=0, second=0, microsecond=0, tzinfo=IST
            )
            end_dt = datetime.strptime(end_date_str, "%Y-%m-%d").replace(
                hour=0, minute=0, second=0, microsecond=0, tzinfo=IST
            ) + timedelta(days=1)
        except Exception:
            start_dt, end_dt = _month_bounds(_current_month_key_ist())

        if start_dt and end_dt:
            query["start_time"] = {"$gte": start_dt, "$lt": end_dt}

        now_ist = datetime.now(IST)
        is_today_range = (
            start_dt is not None
            and end_dt is not None
            and start_dt.date() <= now_ist.date() <= (end_dt - timedelta(days=1)).date()
        )

        skip_today_query = False
        if is_today_range:
            try:
                existence_query = {}
                if machine_filter != "ALL":
                    existence_query["scanned_machine"] = machine_filter
                today_start = datetime.combine(
                    now_ist.date(), time(0, 0, 0), tzinfo=IST
                )
                today_end = today_start + timedelta(days=1)
                existence_query["start_time"] = {"$gte": today_start, "$lt": today_end}
                if not collection.count_documents(existence_query, maxTimeMS=3000):
                    skip_today_query = True
            except Exception:
                pass

        docs = list(
            collection.find(
                {} if skip_today_query else query,
                {
                    "_id": 0,
                    "chargeno": 1,
                    "scanned_machine": 1,
                    "start_time": 1,
                    "end_time": 1,
                    # "updatedat": 1,
                    "work_orders": 1,
                },
            )
            .sort("start_time", -1)
            .limit(80)
            .max_time_ms(15000 if is_today_range else 45000)
        )

        fallback = False
        if skip_today_query and docs:
            fallback = True
        elif not docs and is_today_range and not skip_today_query:
            docs = list(
                collection.find(
                    {},
                    {
                        "_id": 0,
                        "chargeno": 1,
                        "scanned_machine": 1,
                        "start_time": 1,
                        "end_time": 1,
                        "work_orders": 1,
                    },
                )
                .sort("start_time", -1)
                .limit(80)
                .max_time_ms(15000)
            )
            fallback = bool(docs)

        rows = []
        red_count = 0
        green_count = 0
        failed = 0

        for doc in docs:
            try:
                row = _classify_charge_doc(doc, opc_collection, config)
            except Exception as exc:
                failed += 1
                machine = _normalize_machine(doc.get("scanned_machine"))
                start_dt = _safe_datetime(doc.get("start_time"))
                end_dt = _safe_datetime(doc.get("end_time")) or _safe_datetime(
                    doc.get("updatedat")
                )
                row = {
                    "charge_no": (doc.get("chargeno") or "").strip(),
                    "machine": machine or "-",
                    "machine_id": (
                        f"SQF{_sqf_number_from_scanned_name(machine)}"
                        if _sqf_number_from_scanned_name(machine)
                        else (machine or "-")
                    ),
                    "start": _display_dt(start_dt),
                    "end": _display_dt(end_dt),
                    "start_date": start_dt.strftime("%Y-%m-%d") if start_dt else "",
                    "start_time": start_dt.strftime("%H:%M:%S") if start_dt else "",
                    "end_date": end_dt.strftime("%Y-%m-%d") if end_dt else "",
                    "end_time": end_dt.strftime("%H:%M:%S") if end_dt else "",
                    "status": "GREEN",
                    "violations": 0,
                    "violated_kpis": [],
                    "why": f"Classification error: {exc}",
                    "work_orders": [
                        wo.get("workorder_no", "")
                        for wo in doc.get("work_orders", [])
                        if isinstance(wo, dict)
                    ],
                }

            if status_filter in {"RED", "GREEN"} and row["status"] != status_filter:
                continue
            if row["status"] == "RED":
                red_count += 1
            else:
                green_count += 1
            rows.append(row)

        total = len(docs)
        red_pct = round((red_count / total) * 100, 2) if total else 0.0
        meta = {
            "processed": len(docs),
            "written": len(rows),
            "skipped_invalid": max(len(docs) - len(rows), 0),
            "failed": failed,
            "opc_collection": opc_collection.name if opc_collection is not None else "",
            "fallback": fallback,
        }

        response_data = {
            "date_range": {
                "start": start_dt.strftime("%Y-%m-%d") if start_dt else "",
                "end": (
                    (end_dt - timedelta(days=1)).strftime("%Y-%m-%d") if end_dt else ""
                ),
            },
            "summary": {
                "red": red_count,
                "green": green_count,
                "red_pct": red_pct,
            },
            "meta": meta,
            "rows": rows,
            "fallback": fallback,
        }
        if fallback:
            response_data["fallback_message"] = (
                "No data for selected window — showing latest available charges."
            )
        # Cache for 5 minutes — charge classification is expensive (80 × DB queries)
        try:
            cache.set(_cache_key, response_data, timeout=300)
        except Exception:
            pass
        return JsonResponse(response_data)
    except Exception as e:
        log_traceability(
            request=request,
            message=f"furnace_charge_data failed: {traceback.format_exc()}",
            level=0,
            plant_code=plant_code,
        )
        return JsonResponse({"error": str(e)}, status=500)


@require_GET
def furnace_cycle_data(request):
    """Return furnace cycle time JSON data."""
    plant_code = get_plant_code(request)
    try:
        db = get_db_connection_machine(plant_code)
        collection = db["furnace_cycle"]
        data = list(collection.find({}, {"_id": 0}))
        return JsonResponse({"data": data})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def get_cached_sqf_machine_ids(plant_code, max_time_ms=30000):
    """Cached plant SQF ids (SQF1, SQF2, …) — shared by all furnace dashboards."""
    if not plant_code:
        return ["SQF1"]
    cache_key = f"sqf_machine_list_v8_{plant_code}"
    machine_ids = cache.get(cache_key)
    if machine_ids is None:
        db = get_db_connection_machine(plant_code)
        machine_ids = _discover_sqf_machines(
            db, max_time_ms=max_time_ms, plant_code=plant_code
        ) or ["SQF1"]
        cache.set(cache_key, machine_ids, timeout=3600)
    return list(machine_ids)


def get_plant_sqf_labels(plant_code, max_time_ms=8000):
    """Plant SQF labels in SQF-01 form for filters / utilization UI."""
    # Local import avoids circular import with utilization_calculator consumers
    from .utilization_calculator import machine_id_to_label

    return [
        machine_id_to_label(mid)
        for mid in get_cached_sqf_machine_ids(plant_code, max_time_ms=max_time_ms)
    ]


def _machine_presence_query(machine_id):
    """
    Strict per-machine filter for utilization-style presence scans.
    """
    machine_id = _normalize_machine_id(machine_id)
    clauses = []
    topics = list(_machine_topics(machine_id))
    if topics:
        clauses.append({"topic": {"$in": topics}})
    clauses.extend(_machine_tag_queries(machine_id))
    if not clauses:
        return {}
    if len(clauses) == 1:
        return clauses[0]
    return {"$or": clauses}


def get_plant_sqf_options(plant_code, selected=None, max_time_ms=8000):
    """Dropdown/tab options: [{id, label, selected}, ...]."""
    machine_ids = get_cached_sqf_machine_ids(plant_code, max_time_ms=max_time_ms)
    selected_id = _normalize_machine_id(selected) if selected else None
    if not selected_id or selected_id not in machine_ids:
        selected_id = machine_ids[0] if machine_ids else "SQF1"
    return [
        {
            "id": mid,
            "label": _machine_display_label(mid),
            "label_padded": f"SQF-{int(mid[3:]):02d}" if mid[3:].isdigit() else mid,
            "selected": mid == selected_id,
        }
        for mid in machine_ids
    ]
