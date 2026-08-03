"""Furnace dashboard views and telemetry helpers."""

# pylint: disable=too-many-lines

import calendar
import json
import re
import traceback
from datetime import datetime, time, timedelta, timezone

from bson import ObjectId
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability

FURNACE_STATUS_RUNNING = "RUNNING"
FURNACE_STATUS_IDLE = "IDLE"
FURNACE_STATUS_BREAKDOWN = "BREAKDOWN"
DATA_STALE_HOURS = 48
IST = timezone(timedelta(hours=5, minutes=30))
SHIFT_START_HOUR = 8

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
    Return the Mongo collection that holds SQF telemetry for this plant.
    Plant 034 uses sqf_data; plant 004 (factory_db) typically uses mqtt_data/opcua_data.
    """
    names = set(db.list_collection_names())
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

    for name in preferred:
        if name not in names:
            continue
        try:
            if db[name].find_one(probe, {"_id": 1}, maxTimeMS=2500):
                return db[name]
        except Exception:
            log_traceability(
                level=0,
                message=f"Error finding SQF collection: {traceback.format_exc()}",
                plant_code=plant_code,
            )
    for name in sorted(names):
        lower = name.lower()
        if not any(
            token in lower
            for token in ("sqf", "sfq", "opc", "mqtt", "telemetry", "furnace")
        ):
            continue
        try:
            if db[name].find_one(probe, {"_id": 1}, maxTimeMS=2500):
                return db[name]
        except Exception:
            log_traceability(
                level=0,
                message=f"Error finding SQF collection: {traceback.format_exc()}",
                plant_code=plant_code,
            )

    if "sqf_data" in names:
        return db["sqf_data"]
    if "sfq_data" in names:
        return db["sfq_data"]
    if "mqtt_data" in names:
        return db["mqtt_data"]
    if "opcua_data" in names:
        return db["opcua_data"]
    return db["sqf_data"]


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


_DISCOVERY_HT_LOOKBACK_DAYS = 365
_DISCOVERY_OPC_LOOKBACK_DAYS = 90


def _sqf_numbers_from_scanned_names(names):
    numbers = set()
    for name in names or []:
        n = _sqf_number_from_scanned_name(name)
        if n:
            numbers.add(n)
    return numbers


def _discover_sqf_from_heat_treatment(
    db, max_time_ms=8000, lookback_days=None, plant_code=None
):
    """
    Machines seen on heat_treatment charges — best match for physical furnaces.
    """
    collection = _heat_treatment_collection(db)
    if collection is None:
        return set()

    sqf_filter = {"scanned_machine": {"$regex": r"SQF", "$options": "i"}}

    def _distinct_numbers(extra_filter=None):
        query = dict(sqf_filter)
        if extra_filter:
            query.update(extra_filter)
        try:
            scanned = collection.distinct(
                "scanned_machine", query, maxTimeMS=max_time_ms
            )
            return _sqf_numbers_from_scanned_names(scanned)
        except Exception:
            log_traceability(
                level=0,
                message=(
                    "Error discovering SQF machines from heat_treatment: "
                    f"{traceback.format_exc()}"
                ),
                plant_code=plant_code,
            )
            return set()

    days = lookback_days or _DISCOVERY_HT_LOOKBACK_DAYS
    cutoff = datetime.now(IST) - timedelta(days=days)
    cutoff_naive = cutoff.replace(tzinfo=None)
    numbers = _distinct_numbers({"start_time": {"$gte": cutoff_naive}})
    if not numbers:
        numbers = _distinct_numbers()
    return numbers


def _discover_sqf_from_recent_opc(
    db, sqf_col, max_time_ms=8000, lookback_days=None, plant_code=None
):
    """OPC machines with telemetry in the lookback window (not stale topic config)."""
    numbers = set()
    days = lookback_days or _DISCOVERY_OPC_LOOKBACK_DAYS
    oid_cutoff = ObjectId.from_datetime(
        (datetime.now(timezone.utc) - timedelta(days=days)).replace(tzinfo=None)
    )
    try:
        topics = sqf_col.distinct(
            "topic",
            {"topic": {"$regex": r"factory/opcua/SQF", "$options": "i"}},
            maxTimeMS=max_time_ms,
        )
    except Exception:
        log_traceability(
            level=0,
            message=(
                "Error discovering SQF machines from OPC topics: "
                f"{traceback.format_exc()}"
            ),
            plant_code=plant_code,
        )
        return numbers

    candidate_numbers = set()
    for topic in topics:
        n = _sqf_number_from_topic(topic)
        if n:
            candidate_numbers.add(n)

    for n in sorted(candidate_numbers):
        machine_id = f"SQF{n}"
        topic_query = _machine_topic_query(machine_id)
        if not topic_query:
            continue
        try:
            doc = sqf_col.find_one(
                {"$and": [topic_query, {"_id": {"$gte": oid_cutoff}}]},
                {"_id": 1},
                maxTimeMS=max_time_ms,
            )
            if doc:
                numbers.add(n)
        except Exception:
            log_traceability(
                level=0,
                message=(
                    "Error discovering SQF machines from OPC topic query: "
                    f"{traceback.format_exc()}"
                ),
                plant_code=plant_code,
            )
    return numbers


def _discover_sqf_from_opc_tags(sqf_col, max_time_ms=8000, plant_code=None):
    """Discover SQF numbers from OPC topic names and tag prefixes (no date filter)."""
    numbers = set()
    if sqf_col is None:
        return numbers

    try:
        topics = sqf_col.distinct(
            "topic",
            {"topic": {"$regex": r"SQF", "$options": "i"}},
            maxTimeMS=max_time_ms,
        )
        for topic in topics:
            n = _sqf_number_from_topic(topic) or _sqf_number_from_scanned_name(topic)
            if n:
                numbers.add(n)
    except Exception:
        log_traceability(
            level=0,
            message=(
                "Error discovering SQF machines from OPC topics: "
                f"{traceback.format_exc()}"
            ),
            plant_code=plant_code,
        )

    try:
        cursor = (
            sqf_col.find(
                {
                    "$or": [
                        {"message.name": {"$regex": r"^SQF\d", "$options": "i"}},
                        {"name": {"$regex": r"^SQF\d", "$options": "i"}},
                        {"message.name": {"$regex": r"^SQF\d+A", "$options": "i"}},
                        {"name": {"$regex": r"^SQF\d+A", "$options": "i"}},
                    ]
                },
                {"message.name": 1, "name": 1},
            )
            .limit(5000)
            .max_time_ms(max_time_ms)
        )
        for doc in cursor:
            for tag in (
                (doc.get("message") or {}).get("name"),
                doc.get("name"),
            ):
                if not tag:
                    continue
                tag_str = str(tag)
                tag_match = _TAG_SQF_RE.match(tag_str)
                if tag_match:
                    numbers.add(int(tag_match.group(1)))
                    continue
                legacy_match = re.match(r"^SQF(\d+)A", tag_str, re.I)
                if legacy_match:
                    numbers.add(int(legacy_match.group(1)))
    except Exception:
        log_traceability(
            level=0,
            message=(
                "Error discovering SQF machines from OPC tags: "
                f"{traceback.format_exc()}"
            ),
            plant_code=plant_code,
        )

    return numbers


def _discover_sqf_machines(db, max_time_ms=8000, plant_code=None):
    """
    Discover SQF furnace numbers present in this plant's MongoDB.
    """
    sqf_col = _get_sqf_collection(db, plant_code=plant_code)

    numbers = _discover_sqf_from_heat_treatment(
        db,
        max_time_ms=max_time_ms,
        lookback_days=_DISCOVERY_HT_LOOKBACK_DAYS,
        plant_code=plant_code,
    )
    if not numbers:
        numbers = _discover_sqf_from_recent_opc(
            db,
            sqf_col,
            max_time_ms=max_time_ms,
            lookback_days=_DISCOVERY_OPC_LOOKBACK_DAYS,
            plant_code=plant_code,
        )
    if not numbers:
        numbers = _discover_sqf_from_opc_tags(
            sqf_col, max_time_ms=max_time_ms, plant_code=plant_code
        )

    if not numbers:
        return ["SQF1"]
    return [f"SQF{n}" for n in sorted(numbers)]


def get_cached_sqf_machine_ids(plant_code, max_time_ms=8000):
    """Cached plant SQF ids (SQF1, SQF2, …) — shared by all furnace dashboards."""
    if not plant_code:
        return ["SQF1"]
    cache_key = f"sqf_machine_list_v7_{plant_code}"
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


def _doc_chart_ms(doc):
    """Resolve chart x (ms) from message record or document-level timestamps."""
    if not doc:
        return None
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


_SAP_PART_KEYS = ("op_oldmaterial", "OP_OLDMATERIAL")
_WO_NO_PATTERN = re.compile(r"^0?\d?W\d+", re.I)
_HEAT_TREATMENT_COLLECTIONS = ("heat_treatment", "PMS_heattreatment")


def _heat_treatment_collection(db):
    """Return the plant heat-treatment charges collection if present."""
    names = set(db.list_collection_names())
    for name in _HEAT_TREATMENT_COLLECTIONS:
        if name in names:
            return db[name]
    return None


def _extract_work_order_no(entry):
    if isinstance(entry, dict):
        return (
            entry.get("workorder_no")
            or entry.get("work_order")
            or entry.get("workorder")
            or entry.get("AUFNR")
            or ""
        ).strip()
    return str(entry or "").strip()


def _extract_op_oldmaterial(entry):
    """Return only op_oldmaterial; never stringify a full SAP record."""
    if entry is None:
        return ""
    if isinstance(entry, str):
        return entry.strip()
    if isinstance(entry, (int, float)):
        return str(entry).strip()
    if isinstance(entry, list):
        for item in entry:
            part = _extract_op_oldmaterial(item)
            if part:
                return part
        return ""
    if not isinstance(entry, dict):
        return ""

    for key in _SAP_PART_KEYS:
        val = entry.get(key)
        if val not in (None, ""):
            if isinstance(val, dict):
                nested = _extract_op_oldmaterial(val)
                if nested:
                    return nested
            else:
                return str(val).strip()

    nested = entry.get("sap_details")
    if nested is not None:
        part = _extract_op_oldmaterial(nested)
        if part:
            return part
    return ""


def _sap_part_from_entry(entry):
    """Extract op_oldmaterial from a SAP row, list of rows, or WO-keyed value."""
    return _extract_op_oldmaterial(entry)


def _looks_like_work_order_key(key):
    return bool(_WO_NO_PATTERN.match(str(key or "").strip()))


def _sap_details_is_flat_record(sap_details):
    """True when sap_details is one SAP row (field names), not keyed by WO."""
    if not isinstance(sap_details, dict):
        return False
    if any(_looks_like_work_order_key(k) for k in sap_details):
        return False
    return any(k in sap_details for k in _SAP_PART_KEYS)


def _work_order_part_map(doc):
    """Map work order number to op_oldmaterial from heat_treatment sap_details."""
    part_map = {}
    if not doc or not isinstance(doc, dict):
        return part_map

    work_orders = doc.get("work_orders") or []
    sap_details = doc.get("sap_details")

    if isinstance(sap_details, dict):
        if _sap_details_is_flat_record(sap_details):
            part = _extract_op_oldmaterial(sap_details)
            if part:
                for wo_entry in work_orders:
                    wo = _extract_work_order_no(wo_entry)
                    if wo:
                        part_map.setdefault(wo, part)
        else:
            for key, entry in sap_details.items():
                if not _looks_like_work_order_key(key) and not isinstance(
                    entry, (dict, list)
                ):
                    continue
                wo = str(key).strip() if _looks_like_work_order_key(key) else ""
                if isinstance(entry, dict):
                    wo = _extract_work_order_no(entry) or wo
                part = _sap_part_from_entry(entry)
                if wo and part:
                    part_map[wo] = part
    elif isinstance(sap_details, list):
        for idx, entry in enumerate(sap_details):
            wo = _extract_work_order_no(entry) if isinstance(entry, dict) else ""
            part = _sap_part_from_entry(entry)
            if not wo and idx < len(work_orders):
                wo = _extract_work_order_no(work_orders[idx])
            if wo and part:
                part_map[wo] = part

    for wo_entry in work_orders:
        if not isinstance(wo_entry, dict):
            continue
        wo = _extract_work_order_no(wo_entry)
        if not wo:
            continue
        nested = wo_entry.get("sap_details")
        if nested is not None:
            part = _sap_part_from_entry(nested)
            if part:
                part_map.setdefault(wo, part)
        if wo not in part_map and isinstance(sap_details, dict):
            keyed = sap_details.get(wo)
            if keyed is not None:
                part = _sap_part_from_entry(keyed)
                if part:
                    part_map.setdefault(wo, part)

    return part_map


def _format_work_orders_with_parts(doc):
    """Return WO rows with only workorder_no and part_no (op_oldmaterial)."""
    if not doc or not isinstance(doc, dict):
        return []

    part_map = _work_order_part_map(doc)
    formatted = []
    seen = set()
    for wo_entry in doc.get("work_orders") or []:
        wo = _extract_work_order_no(wo_entry)
        if not wo or wo in seen:
            continue
        seen.add(wo)
        formatted.append(
            {
                "workorder_no": wo,
                "part_no": part_map.get(wo, ""),
            }
        )
    return formatted


def _parse_shift_date_param(value):
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _shift_range_from_dates(start_date, end_date):
    """
    IST shift window: start_date 08:00 → end_date 08:00.
    Same start/end = one shift (08:00 that day → 08:00 next day).
    """
    if not start_date or not end_date:
        return None, None
    if start_date > end_date:
        start_date, end_date = end_date, start_date

    range_start = datetime.combine(start_date, time(SHIFT_START_HOUR, 0, 0), tzinfo=IST)
    if start_date == end_date:
        range_end = range_start + timedelta(days=1)
    else:
        range_end = datetime.combine(end_date, time(SHIFT_START_HOUR, 0, 0), tzinfo=IST)

    now_ist = datetime.now(IST)
    range_end = min(range_end, now_ist)
    if range_start >= range_end:
        return None, None
    return range_start, range_end


def _today_shift_range_to_now():
    """Current IST calendar day from 08:00 through now."""
    now_ist = datetime.now(IST)
    range_start = datetime.combine(
        now_ist.date(), time(SHIFT_START_HOUR, 0, 0), tzinfo=IST
    )
    if now_ist < range_start:
        range_start -= timedelta(days=1)
    return range_start, now_ist


def _shift_range_from_request(request):
    if request.GET.get("today_shift") == "1":
        return _today_shift_range_to_now()
    start = _parse_shift_date_param(request.GET.get("start_date"))
    end = _parse_shift_date_param(request.GET.get("end_date"))
    return _shift_range_from_dates(start, end)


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
        return 2500
    hours = max((range_end - range_start).total_seconds() / 3600.0, 1.0)
    return min(100000, max(15000, int(hours * 3500)))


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
    Plant 004 often ingests null-value heartbeats; KPI scan skips those but
    last_update must still reflect the latest message time.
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


def _machine_presence_query(machine_id):
    """
    Strict per-machine filter for utilization-style presence scans.

    Uses exact OPC topic paths plus tag-prefix filters only (no loose topic
    regex) so SQF-02 and SQF-03 cannot pull the same telemetry stream.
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


def _machines_with_recent_telemetry(
    sqf_col, numbers, max_time_ms=8000, lookback_days=None, plant_code=None
):
    """Keep only furnace numbers that have OPC/tag telemetry in the lookback window."""
    if not numbers:
        return set()
    days = lookback_days or _DISCOVERY_OPC_LOOKBACK_DAYS
    oid_cutoff = ObjectId.from_datetime(
        (datetime.now(timezone.utc) - timedelta(days=days)).replace(tzinfo=None)
    )
    validated = set()
    for n in sorted(numbers):
        machine_id = f"SQF{n}"
        presence = _machine_presence_query(machine_id)
        if not presence:
            continue
        try:
            doc = sqf_col.find_one(
                {"$and": [presence, {"_id": {"$gte": oid_cutoff}}]},
                {"_id": 1},
                maxTimeMS=max_time_ms,
            )
            if doc:
                validated.add(n)
        except Exception:
            log_traceability(
                level=0,
                message=f"Error discovering SQF machines from OPC topic query:"
                f"{traceback.format_exc()}",
                plant_code=plant_code,
            )

    return validated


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


def _scan_recent_docs(collection, limit=12000, max_time_ms=25000):
    return list(
        collection.find({}, _doc_projection())
        .sort("_id", -1)
        .limit(limit)
        .max_time_ms(max_time_ms)
    )


def _scan_machine_docs(
    collection, machine_id, limit=2500, max_time_ms=15000, plant_code=None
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
                    message=f"Error discovering SQF machines from queries:"
                    f"{traceback.format_exc()}",
                    plant_code=plant_code,
                )

    if docs:
        docs.sort(key=lambda d: d.get("_id"), reverse=True)
        return docs[:limit]

    return _scan_recent_docs(collection, limit=limit, max_time_ms=max_time_ms)


def _scan_machine_docs_in_range(  # pylint: disable=too-many-arguments
    collection,
    machine_id,
    range_start,
    range_end,
    limit=10000,
    max_time_ms=90000,
    plant_code=None,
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

    def _fetch(query, sort_field):
        return list(
            collection.find(query, projection)
            .sort(sort_field, -1)
            .limit(limit)
            .max_time_ms(max_time_ms)
        )

    # 1. Use _id range query as primary method (extremely fast due to index)
    # This avoids heavy sorts on non-indexed timestamp fields.
    try:
        oid_start = ObjectId.from_datetime(
            range_start.astimezone(timezone.utc).replace(tzinfo=None)
        )
        oid_end = ObjectId.from_datetime(
            range_end.astimezone(timezone.utc).replace(tzinfo=None)
        )

        topic_query = _machine_topic_query(machine_id)

        # Build queries that use the _id range to bound the scan
        id_range_queries = []
        if topic_query:
            id_range_queries.append(
                {
                    "$and": [
                        topic_query,
                        {"_id": {"$gte": oid_start, "$lt": oid_end}},
                        _value_present_clause(),
                    ]
                }
            )

        for tag_query in _machine_tag_queries(machine_id):
            id_range_queries.append(
                {
                    "$and": [
                        tag_query,
                        {"_id": {"$gte": oid_start, "$lt": oid_end}},
                        _value_present_clause(),
                    ]
                }
            )

        for query in id_range_queries:
            try:
                # Sort by _id descending to get most recent docs in range first
                _extend(_fetch(query, "_id"))
                if len(docs) >= limit:
                    break
            except Exception:
                log_traceability(
                    level=0,
                    message=f"Error discovering SQF machines from id range queries:"
                    f"{traceback.format_exc()}",
                    plant_code=plant_code,
                )
    except Exception:
        log_traceability(
            level=0,
            message=f"Error discovering SQF machines from id range queries:"
            f"{traceback.format_exc()}",
            plant_code=plant_code,
        )

    # 2. Fallback to recent docs if _id range didn't yield enough docs
    # This avoids slow $or time-clause scans that cause MaxTimeExpired.
    if len(docs) < limit:
        try:
            for doc in _scan_machine_docs(
                collection, machine_id, limit=limit, max_time_ms=max_time_ms
            ):
                if _doc_in_time_range(doc, range_start, range_end):
                    oid = doc.get("_id")
                    if oid not in seen_ids:
                        seen_ids.add(oid)
                        docs.append(doc)
                        if len(docs) >= limit:
                            break
        except Exception:
            log_traceability(
                level=0,
                message=f"Error discovering SQF machines from recent docs:"
                f"{traceback.format_exc()}",
                plant_code=plant_code,
            )

    # 3. Final fallback: scan recent docs
    if len(docs) < limit:
        fallback_limit = min(limit, 80000)
        try:
            for doc in _scan_machine_docs(
                collection, machine_id, limit=fallback_limit, max_time_ms=max_time_ms
            ):
                if _doc_in_time_range(doc, range_start, range_end):
                    oid = doc.get("_id")
                    if oid not in seen_ids:
                        seen_ids.add(oid)
                        docs.append(doc)
        except Exception:
            log_traceability(
                level=0,
                message=f"Error discovering SQF machines from fallback docs:"
                f"{traceback.format_exc()}",
                plant_code=plant_code,
            )

    docs.sort(key=lambda d: _doc_chart_ms(d) or 0)
    return docs[:limit]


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
            requested = request.GET.get("machine")
            sqf_machines = get_plant_sqf_options(plant_code, selected=requested)
            default_machine = next(
                (m["id"] for m in sqf_machines if m.get("selected")),
                sqf_machines[0]["id"] if sqf_machines else "SQF1",
            )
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

    try:
        db = get_db_connection_machine(plant_code)
        sqf_data = _get_sqf_collection(db)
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

        shift_start, shift_end = _shift_range_from_request(request)
        recent_docs = _scan_machine_docs(sqf_data, machine_id)
        trend_docs = recent_docs
        kpi_docs = recent_docs
        if shift_start and shift_end:
            scan_limit = _scan_limit_for_range(shift_start, shift_end)
            trend_docs = _scan_machine_docs_in_range(
                sqf_data,
                machine_id,
                shift_start,
                shift_end,
                limit=scan_limit,
            )
            kpi_docs = trend_docs or recent_docs
        records = _extract_latest_from_scan(
            kpi_docs,
            canonical_tags,
            machine_id=machine_id,
            topics=machine_topics,
        )

        metrics, matched_metrics = resolve_furnace_tags(records, machine_id)
        latest_values = _metrics_to_canonical_kpis(metrics, machine_id)
        matched_tags = dict(matched_metrics)

        latest_doc_dt = _latest_machine_timestamp(sqf_data, machine_id)
        server_name = "-"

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
            end_time = _format_dt(
                latest_charge_doc.get("end_time") or latest_charge_doc.get("updatedat")
            )
            batch_no = latest_charge_doc.get("batch_no", [])

            if isinstance(batch_no, list) and batch_no:
                batch_details = batch_no[0].get("batch_no", "-")
            else:
                batch_details = latest_charge_doc.get("process_name", "-")
            work_orders = _format_work_orders_with_parts(latest_charge_doc)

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

        trends = {
            "temp": get_trend_data(trend_variants("temp_pv", "FURNACE_TEMP_PV")),
            "temp_sp": get_trend_data(trend_variants("temp_sp", "FURNACE_TEMP_SP")),
            "cp": get_trend_data(trend_variants("cp_pv", "FURNACE_CP_PV")),
            "cp_sp": get_trend_data(trend_variants("cp_sp", "FURNACE_CP_SP")),
            "oil": [
                {
                    "tag": matched_metrics.get("oil_temp_l_pv")
                    or matched_metrics.get("oil_temp_pv")
                    or f"{machine_id}_OIL_TEMP_L_PV",
                    "data": get_trend_data(
                        trend_variants(
                            ["oil_temp_l_pv", "oil_temp_pv"], "OIL_TEMP_L_PV"
                        )
                    ),
                },
                {
                    "tag": matched_metrics.get("oil_temp_r_pv")
                    or f"{machine_id}_OIL_TEMP_R_PV",
                    "data": get_trend_data(
                        trend_variants("oil_temp_r_pv", "OIL_TEMP_R_PV")
                    ),
                },
                {
                    "tag": matched_metrics.get("oil_temp_sp")
                    or f"{machine_id}_OIL_TEMP_SP",
                    "data": get_trend_data(
                        trend_variants("oil_temp_sp", "OIL_TEMP_SP")
                    ),
                },
            ],
            "rpm": get_trend_data(rpm_tags),
        }
        if not (shift_start and shift_end):
            trends = _downsample_trends(trends)

        if lite and request.GET.get("today_shift") == "1":
            payload = {
                "trends": trends,
                "machine_id": machine_id,
                "date_filter": {
                    "window_start": _format_dt(shift_start),
                    "window_end": _format_dt(shift_end),
                },
            }
            return JsonResponse(payload)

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
        }

        if shift_start and shift_end:
            response_payload["date_filter"] = {
                "start_date": request.GET.get("start_date", ""),
                "end_date": request.GET.get("end_date", ""),
                "window_start": _format_dt(shift_start),
                "window_end": _format_dt(shift_end),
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
                "kpi_doc_count": len(kpi_docs),
                "matched_tags": matched_tags,
                "non_zero_kpis": non_zero,
                "latest_doc_dt": _format_dt(latest_doc_dt),
            }

        return JsonResponse(response_payload)

    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


def energy_monitoring(request):
    """Render furnace energy monitoring page."""
    plant_code = get_plant_code(request)
    sqf_machines = []
    try:
        if plant_code:
            sqf_machines = get_plant_sqf_options(plant_code)
    except Exception:
        log_traceability(
            request=request,
            level=0,
            message=f"Error discovering SQF machines: {traceback.format_exc()}",
            plant_code=plant_code,
        )
        sqf_machines = [
            {"id": "SQF1", "label": "SQF-1", "label_padded": "SQF-01", "selected": True}
        ]
    if not sqf_machines:
        sqf_machines = [
            {"id": "SQF1", "label": "SQF-1", "label_padded": "SQF-01", "selected": True}
        ]
    default_label = next(
        (
            m.get("label_padded") or m["label"]
            for m in sqf_machines
            if m.get("selected")
        ),
        sqf_machines[0].get("label_padded") or sqf_machines[0]["label"],
    )
    return render(
        request,
        "Furnace/energy_monitoring.html",
        {
            "plant_code": plant_code,
            "sqf_machines": sqf_machines,
            "default_machine_label": default_label,
        },
    )


def charge_analysis(request):
    """Render furnace charge analysis page."""
    plant_code = get_plant_code(request) or (request.session.get("plant_code") or "")
    default_month = _current_month_key_ist()
    sqf_machines = []
    try:
        if plant_code:
            sqf_machines = get_plant_sqf_options(plant_code)
    except Exception:
        log_traceability(
            request=request,
            level=0,
            message=f"Error discovering SQF machines: {traceback.format_exc()}",
            plant_code=plant_code,
        )
        sqf_machines = [
            {
                "id": "SQF1",
                "label": "SQF-1",
                "label_padded": "SQF-01",
                "selected": True,
            }
        ]
    if not sqf_machines:
        sqf_machines = [
            {
                "id": "SQF1",
                "label": "SQF-1",
                "label_padded": "SQF-01",
                "selected": True,
            }
        ]
    return render(
        request,
        "Furnace/charge_analysis.html",
        {
            "plant_code": plant_code,
            "default_month": default_month,
            "sqf_machines": sqf_machines,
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
    end_dt = _safe_datetime(doc.get("end_time")) or _safe_datetime(doc.get("updatedat"))
    if start_dt and not end_dt:
        end_dt = start_dt + timedelta(minutes=10)
    if start_dt and end_dt and end_dt < start_dt:
        end_dt = start_dt

    result = {
        "charge_no": (doc.get("chargeno") or "").strip(),
        "machine": machine or "-",
        "start": _display_dt(start_dt),
        "end": _display_dt(end_dt),
        "status": "GREEN",
        "violations": 0,
        "violated_kpis": [],
        "why": "No CP breach found in charge window.",
        "work_orders": _format_work_orders_with_parts(doc),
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

        month_key = (payload.get("month") or "").strip()
        if not month_key:
            month_key = _current_month_key_ist()

        machine_filter = _normalize_machine(payload.get("machine") or "ALL")
        status_filter = (payload.get("status") or "ALL").upper()
        config = {
            "cp_threshold": payload.get("cp_threshold", 90),
            "window_minutes": payload.get("window_minutes", 10),
            "default_sp": payload.get("default_cp_sp", 90),
        }

        query = {}
        if machine_filter and machine_filter != "ALL":
            match = re.match(r"^SQF[-_]?(\d+)$", machine_filter, re.I)
            if match:
                n = int(match.group(1))
                query["scanned_machine"] = {
                    "$regex": rf"^\s*SQF[-_]?0*{n}\s*$",
                    "$options": "i",
                }
            else:
                query["scanned_machine"] = machine_filter

        start_dt, end_dt = _month_bounds(month_key)
        if start_dt and end_dt:
            query["start_time"] = {"$gte": start_dt, "$lte": end_dt}

        docs = list(
            collection.find(
                query,
                {
                    "_id": 0,
                    "chargeno": 1,
                    "scanned_machine": 1,
                    "start_time": 1,
                    "end_time": 1,
                    "updatedat": 1,
                    "work_orders": 1,
                    "sap_details": 1,
                },
            )
            .sort("start_time", -1)
            .limit(80)
            .max_time_ms(45000)
        )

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
                    "start": _display_dt(start_dt),
                    "end": _display_dt(end_dt),
                    "status": "GREEN",
                    "violations": 0,
                    "violated_kpis": [],
                    "why": f"Classification error: {exc}",
                    "work_orders": _format_work_orders_with_parts(doc),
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
        }

        return JsonResponse(
            {
                "month": month_key,
                "summary": {
                    "red": red_count,
                    "green": green_count,
                    "red_pct": red_pct,
                },
                "meta": meta,
                "rows": rows,
            }
        )
    except Exception as e:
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
