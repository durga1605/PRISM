"""Hourly machine part count report — category-routed, no external API."""

import logging
import math
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from bson import ObjectId
from django.contrib import messages
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.utility.shift_utils import (
    ShiftConfigurationError,
    get_shift_windows_for_report_date,
)
from core.views.mainviews import mongo_login_required
from Linemonitoring.views.line_monitoring import (
    PLANT_TIMEZONE,
    _configured_working_shifts,
    _get_production_data,
    _parse_source_datetime,
    _safe_int,
    _shift_window_bounds,
    _timestamp_convention,
    _timestamp_sort_value,
    _trace_collection_name,
)

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)

_CAT_FANUC = "fanuc"
_CAT_MBD = "mbd"
_CAT_FANUC_FOCAS = "fanuc_focas"


def _norm_category(raw):
    category = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    if category in ("fanuc_focus", "fanuc_focas"):
        return _CAT_FANUC_FOCAS
    return category


def _hourly_chart_buckets(start_local, end_local, production_date, now_local):
    """Return Line Monitoring-style hourly labels, capped at the current hour.

    Note: This function replicates the exact hour calculation logic from
    line_monitoring.py to ensure consistency between production metrics and
    hourly chart data. The hour labels use the same format as production metrics.
    """
    # Use the same timezone-aware hour calculation as line_monitoring.py
    # Convert all parameters to IST timezone for consistency
    ist_tz = ZoneInfo("Asia/Kolkata")

    # Convert input parameters to IST for hour-based calculations
    # (Same as in line_monitoring.py: _shift_window_bounds logic)

    # Calculate bucket start at IST midnight (consistent with production metrics)
    # Production metrics use: start_ist.replace(minute=0, second=0, microsecond=0)
    ist_bucket_start = start_local.replace(minute=0, second=0, microsecond=0)

    # For hourly chart labels, use IST hour format (same as production metrics)
    # This ensures the hour labels match the production metrics exactly

    # Determine the actual end based on current time (same as production metrics)
    actual_end = end_local
    label_end = end_local

    # Production metrics check: if production_date == now_local.date() or
    # start_local <= now_local < end_local, cap at current hour
    if production_date == now_local.date() or start_local <= now_local < end_local:
        actual_end = min(end_local, now_local)
        # Calculate current hour end (same as production metrics)
        # Production metrics: current_hour_end = now_local.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        current_hour_end = now_local.replace(
            minute=0, second=0, microsecond=0
        ) + timedelta(hours=1)
        label_end = min(end_local, current_hour_end)

    if actual_end < start_local or label_end <= start_local:
        return [], actual_end

    bucket_start = start_local.replace(minute=0, second=0, microsecond=0)
    bucket_count = int(math.ceil((label_end - bucket_start).total_seconds() / 3600.0))

    # Use the same hour format as production metrics
    # Production metrics show hour range like "08–09", "09–10", etc.
    # This ensures the hourly chart labels match production metric presentation
    labels = [
        f"{(bucket_start + timedelta(hours=index)).hour:02d}–"
        f"{(bucket_start + timedelta(hours=index + 1)).hour:02d}"
        for index in range(bucket_count)
    ]
    return labels, actual_end


def _as_ist_wall(value, ist):
    """
    Treat naive stored timestamps as IST; convert timezone-aware values to IST.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value).strip()
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if dt.tzinfo is not None:
        return dt.astimezone(ist)
    return dt.replace(tzinfo=ist)


def _norm_machine_key(name):
    return (name or "").strip().upper()


def _normalize_machine_code(value):
    text = str(value or "").strip().upper()
    return "".join(ch for ch in text if ch.isalnum())


def _hour_spine(start_utc, end_utc, ist):
    """
    Hour keys from start → end (IST), clipped to now.
    At 09:30 IST → include 08:00 and 09:00 only (no future hours).
    """
    now_ist = datetime.now(ist)
    start_ist = start_utc.astimezone(ist).replace(minute=0, second=0, microsecond=0)
    end_ist = end_utc.astimezone(ist)
    cutoff = min(end_ist, now_ist)
    last_included = cutoff.replace(minute=0, second=0, microsecond=0)

    hours = []
    cur = start_ist
    for _ in range(48):
        if cur > last_included:
            break
        if cur >= end_ist:
            break
        hours.append(cur.strftime("%Y-%m-%d %H:00"))
        cur += timedelta(hours=1)
    return hours


def _build_machine_metadata(db, machines):
    """Load machine aliases and categories in one projected master-data query."""
    alias = {}
    for m in machines:
        alias[m] = m
        alias[_norm_machine_key(m)] = m
        alias[_normalize_machine_code(m)] = m
    categories = {}
    try:
        for doc in db["PMS_machine_info"].find(
            {"machine_name": {"$in": list(machines)}},
            {
                "machine_name": 1,
                "category": 1,
                "machine_id": 1,
                "serial_number": 1,
                "cell_id": 1,
            },
        ):
            canon = doc.get("machine_name")
            if not canon:
                continue
            categories[canon] = _norm_category(doc.get("category"))
            for field in (
                "machine_name",
                "machine_id",
                "serial_number",
                "cell_id",
            ):
                val = doc.get(field)
                if not val:
                    continue
                alias[str(val)] = canon
                alias[_norm_machine_key(val)] = canon
                alias[_normalize_machine_code(val)] = canon
    except Exception:
        logger.exception("Machine metadata query failed")
        raise
    return alias, categories


def _trace_part_and_machine_options(
    db,
    plant_code,
    machines,
    requested_part,
    start_local,
    end_local,
    shifts,
):
    """Load part and machine choices from trace rows in one production day."""
    if start_local >= end_local:
        return [], "", sorted(machines)

    collection_name = _trace_collection_name(plant_code)
    convention = _timestamp_convention(db, collection_name, plant_code, shifts)
    if convention == "local":
        start_bound = start_local
        end_bound = end_local
    else:
        start_bound = start_local.replace(tzinfo=PLANT_TIMEZONE).astimezone(
            timezone.utc
        )
        end_bound = end_local.replace(tzinfo=PLANT_TIMEZONE).astimezone(timezone.utc)

    trace_collection = db[collection_name]
    try:
        part_numbers = sorted(
            {
                str(part_number).strip()
                for part_number in trace_collection.distinct(
                    "part_name",
                    {
                        "timestamp": {
                            "$gte": start_bound,
                            "$lt": end_bound,
                        },
                        "flag": {"$in": [0, 1, None, "0", "1"]},
                    },
                )
                if str(part_number or "").strip()
            },
            key=str.casefold,
        )
        all_machines = _get_machines(db)
        machine_alias, machine_categories = _build_machine_metadata(
            db,
            all_machines or machines,
        )
        supported_categories = {
            _CAT_FANUC,
            _CAT_FANUC_FOCAS,
            _CAT_MBD,
        }
        supported_machines = {
            machine
            for machine, category in machine_categories.items()
            if category in supported_categories
        }
        selected_part = requested_part if requested_part in part_numbers else ""
        if not selected_part and part_numbers:
            selected_part = part_numbers[0]

        machine_options = set(machines).intersection(supported_machines)
        if selected_part:
            machine_options.clear()
            part_machine_rows = trace_collection.find(
                {
                    "timestamp": {
                        "$gte": start_bound,
                        "$lt": end_bound,
                    },
                    "flag": {"$in": [0, 1, None, "0", "1"]},
                    "part_name": selected_part,
                },
                {"_id": 0, "machine_id": 1, "machine_name": 1},
            )
            part_machines = set()
            for doc in part_machine_rows:
                for field in ("machine_name", "machine_id"):
                    raw_machine = str(doc.get(field) or "").strip()
                    canonical = (
                        _canon_machine(machine_alias, raw_machine) or raw_machine
                    )
                    if canonical in supported_machines:
                        part_machines.add(canonical)
            machine_options.update(part_machines)
    except Exception:
        logger.exception(
            "Failed to load hourly chart filter options from %s",
            collection_name,
        )
        raise

    return part_numbers, selected_part, sorted(machine_options)


def _source_names_for_query(alias, machines):
    names = set(machines)
    for key, canon in alias.items():
        if canon in machines and key:
            names.add(key)
    return list(names)


def _canon_machine(alias, raw):
    if not raw:
        return None
    if raw in alias:
        return alias[raw]
    return alias.get(_norm_machine_key(raw)) or alias.get(_normalize_machine_code(raw))


def _cycle_time_query(start_ist, end_ist):
    """
    Match docs whose timestamp, cycle_start, or cycle_stop falls within the window.
    Handles IST-aware datetime, IST-naive datetime, and IST string in both
    space-separated ("YYYY-MM-DD HH:MM:SS") and T-separated ("YYYY-MM-DDTHH:MM:SS") formats.
    """
    start_naive = start_ist.replace(tzinfo=None)
    end_naive = end_ist.replace(tzinfo=None)
    start_str_space = start_naive.strftime(
        "%Y-%m-%d %H:%M:%S"
    )  # DB format: "2026-08-21 09:49:31"
    end_str_space = end_naive.strftime("%Y-%m-%d %H:%M:%S")
    start_str_iso = start_naive.strftime(
        "%Y-%m-%dT%H:%M:%S"
    )  # ISO format: "2026-08-21T09:49:31"
    end_str_iso = end_naive.strftime("%Y-%m-%dT%H:%M:%S")
    bounds = []
    for field in ("timestamp", "cycle_start", "cycle_stop"):
        bounds.extend(
            [
                {field: {"$gte": start_ist, "$lt": end_ist}},  # IST-aware datetime
                {field: {"$gte": start_naive, "$lt": end_naive}},  # IST-naive datetime
                {
                    field: {"$gte": start_str_space, "$lt": end_str_space}
                },  # "YYYY-MM-DD HH:MM:SS"
                {
                    field: {"$gte": start_str_iso, "$lt": end_str_iso}
                },  # "YYYY-MM-DDTHH:MM:SS"
            ]
        )
    return {"$or": bounds}


def _get_hourly_from_mbd(machines, start_utc, end_utc, ist, db, alias):
    """Bucket MBD total-part-counter deltas using the Line Monitoring rules."""
    start_ist = start_utc.astimezone(ist)
    end_ist = end_utc.astimezone(ist)
    result = {m: {} for m in machines}
    values_by_machine = {m: [] for m in machines}
    names = _source_names_for_query(alias, machines)
    query_start = start_ist - timedelta(days=1)
    utc_query_start = query_start.astimezone(timezone.utc)
    utc_query_end = end_ist.astimezone(timezone.utc)
    timestamp_bounds = [
        {"$gte": utc_query_start, "$lt": utc_query_end},
        {
            "$gte": query_start.replace(tzinfo=None),
            "$lt": end_ist.replace(tzinfo=None),
        },
        {"$gte": query_start.isoformat(), "$lt": end_ist.isoformat()},
        {
            "$gte": query_start.strftime("%Y-%m-%d %H:%M:%S"),
            "$lt": end_ist.strftime("%Y-%m-%d %H:%M:%S"),
        },
    ]

    try:
        for doc in (
            db["Mbd"]
            .find(
                {
                    "source": {"$in": names},
                    "tag": "TOTAL PART COUNT",
                    "$or": [{"timestamp": bounds} for bounds in timestamp_bounds],
                },
                {"source": 1, "value": 1, "timestamp": 1},
            )
            .sort("timestamp", 1)
            .limit(200000)
            .max_time_ms(15000)
        ):
            m = _canon_machine(alias, doc.get("source"))
            if not m or m not in values_by_machine:
                continue
            dt = _parse_source_datetime(doc.get("timestamp"))
            if dt is None or dt < query_start or dt >= end_ist:
                continue
            try:
                value = float(doc.get("value"))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value) or value < 0:
                continue
            values_by_machine[m].append((dt, value))
    except Exception:
        logger.exception("MBD hourly query failed")
        raise

    for m in machines:
        entries = sorted(values_by_machine[m], key=lambda item: item[0])
        before = [row for row in entries if row[0] < start_ist]
        inside = [row for row in entries if start_ist <= row[0] < end_ist]
        if not before or not inside:
            continue
        previous = before[-1][1]
        for timestamp, value in inside:
            delta = value - previous if value >= previous else value
            hour_key = timestamp.strftime("%Y-%m-%d %H:00")
            result[m][hour_key] = result[m].get(hour_key, 0) + max(0, int(delta))
            previous = value
    return result


def _get_hourly_from_machine_data(machines, start_utc, end_utc, ist, db, alias):
    """Bucket distinct FOCAS cycles; use counter deltas if cycles are absent."""
    start_ist = start_utc.astimezone(ist)
    end_ist = end_utc.astimezone(ist)
    result = {m: {} for m in machines}
    rows_by_machine = {m: [] for m in machines}
    names = _source_names_for_query(alias, machines)
    query_start = start_ist - timedelta(days=1)
    cycle_q = _cycle_time_query(query_start, end_ist)

    try:
        for doc in (
            db["machine_data"]
            .find(
                {
                    "$and": [
                        cycle_q,
                        {"machine_name": {"$in": names}},
                    ]
                },
                {
                    "machine_name": 1,
                    "timestamp": 1,
                    "cycle_start": 1,
                    "cycle_stop": 1,
                    "total_part_count": 1,
                },
            )
            .limit(200000)
            .max_time_ms(15000)
        ):
            m = _canon_machine(alias, doc.get("machine_name"))
            if not m or m not in rows_by_machine:
                continue
            dt = _parse_source_datetime(doc.get("cycle_start") or doc.get("timestamp"))
            if dt is None or dt < query_start or dt >= end_ist:
                continue
            rows_by_machine[m].append((dt, doc))
    except Exception:
        logger.exception("machine_data hourly cycle query failed")
        raise

    for m in machines:
        rows = sorted(rows_by_machine[m], key=lambda row: row[0])
        before = [row for row in rows if row[0] < start_ist]
        inside = [row for row in rows if start_ist <= row[0] < end_ist]
        cycles = set()
        for _, doc in inside:
            cycle_start = _parse_source_datetime(doc.get("cycle_start"))
            cycle_stop = _parse_source_datetime(doc.get("cycle_stop"))
            if (
                not cycle_start
                or not cycle_stop
                or not start_ist <= cycle_start < end_ist
                or cycle_stop <= cycle_start
            ):
                continue
            duration = (cycle_stop - cycle_start).total_seconds()
            if 1 <= duration <= 3600:
                cycles.add((cycle_start, cycle_stop))
        if cycles:
            for cycle_start, _cycle_stop in cycles:
                hour_key = cycle_start.strftime("%Y-%m-%d %H:00")
                result[m][hour_key] = result[m].get(hour_key, 0) + 1
            continue

        baseline = None
        if before:
            try:
                baseline = float(before[-1][1].get("total_part_count"))
            except (TypeError, ValueError):
                pass
        if baseline is None:
            continue
        previous = baseline
        for timestamp, doc in inside:
            try:
                value = float(doc.get("total_part_count"))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(value) or value < 0:
                continue
            delta = value - previous if value >= previous else value
            hour_key = timestamp.strftime("%Y-%m-%d %H:00")
            result[m][hour_key] = result[m].get(hour_key, 0) + max(0, int(delta))
            previous = value
    return result


def _get_hourly_from_mtlink_data(machines, start_utc, end_utc, ist, db, alias):
    """Bucket deduplicated completed FANUC events using Line Monitoring rules."""
    result = {m: {} for m in machines}
    start_ist = start_utc.astimezone(ist)
    end_ist = end_utc.astimezone(ist)
    names = _source_names_for_query(alias, machines)
    utc_start = start_utc.astimezone(timezone.utc)
    utc_end = end_utc.astimezone(timezone.utc)
    start_bounds = [
        {"$gte": start_ist.isoformat(), "$lt": end_ist.isoformat()},
        {
            "$gte": utc_start.isoformat().replace("+00:00", "Z"),
            "$lt": utc_end.isoformat().replace("+00:00", "Z"),
        },
        {
            "$gte": start_ist.replace(tzinfo=None),
            "$lt": end_ist.replace(tzinfo=None),
        },
        {"$gte": start_ist, "$lt": end_ist},
        {"$gte": utc_start, "$lt": utc_end},
    ]
    deduped = {machine: {} for machine in machines}
    counter_rows = {machine: [] for machine in machines}
    counter_start = start_ist - timedelta(days=1)
    counter_start_utc = counter_start.astimezone(timezone.utc)
    counter_bounds = [
        {
            "$gte": counter_start_utc.isoformat().replace("+00:00", "Z"),
            "$lt": utc_end.isoformat().replace("+00:00", "Z"),
        },
        {
            "$gte": counter_start.isoformat(),
            "$lt": end_ist.isoformat(),
        },
        {
            "$gte": counter_start.replace(tzinfo=None),
            "$lt": end_ist.replace(tzinfo=None),
        },
        {
            "$gte": counter_start.strftime("%Y-%m-%d %H:%M:%S"),
            "$lt": end_ist.strftime("%Y-%m-%d %H:%M:%S"),
        },
    ]

    try:
        cursor = (
            db["mtlink_data"]
            .find(
                {
                    "machine": {"$in": names},
                    "$or": [{"start": bounds} for bounds in start_bounds],
                },
                {
                    "machine": 1,
                    "source": 1,
                    "count": 1,
                    "status": 1,
                    "event_key": 1,
                    "start": 1,
                    "end": 1,
                    "updated_at": 1,
                },
            )
            .sort("start", 1)
            .limit(200000)
            .max_time_ms(15000)
        )
        for doc in cursor:
            if str(doc.get("status") or "").strip().lower() != "completed":
                continue
            machine = _canon_machine(alias, doc.get("machine"))
            timestamp = _parse_source_datetime(doc.get("start"))
            if (
                not machine
                or machine not in deduped
                or timestamp is None
                or timestamp < start_ist
                or timestamp >= end_ist
            ):
                continue
            source = doc.get("source")
            if source not in ("PartCounter", "PartsNum_path1"):
                continue
            event_key = (
                doc.get("event_key")
                or doc.get("_id")
                or (
                    source,
                    timestamp.isoformat(),
                )
            )
            previous = deduped[machine].get(source, {}).get(event_key)
            current_sort_key = str(
                doc.get("updated_at") or doc.get("end") or doc.get("start")
            )
            previous_sort_key = (
                str(
                    previous.get("updated_at")
                    or previous.get("end")
                    or previous.get("start")
                )
                if previous
                else ""
            )
            if previous is None or current_sort_key >= previous_sort_key:
                deduped[machine].setdefault(source, {})[event_key] = doc

        for doc in db["mtlink_data"].find(
            {
                "machine_name": {"$in": names},
                "$or": [{"timestamp": bounds} for bounds in counter_bounds],
            },
            {
                "machine_name": 1,
                "timestamp": 1,
                "total_part_count": 1,
                "updated_at": 1,
            },
        ):
            machine = _canon_machine(alias, doc.get("machine_name"))
            timestamp = _parse_source_datetime(doc.get("timestamp"))
            if (
                not machine
                or machine not in counter_rows
                or timestamp is None
                or timestamp < counter_start
                or timestamp >= end_ist
            ):
                continue
            try:
                value = float(doc.get("total_part_count"))
            except (TypeError, ValueError):
                continue
            if math.isfinite(value) and value >= 0:
                counter_rows[machine].append((timestamp, value, doc.get("updated_at")))
    except Exception:
        logger.exception("mtlink_data hourly query failed")
        raise

    for machine, source_rows in deduped.items():
        records = (
            source_rows.get("PartCounter") or source_rows.get("PartsNum_path1") or {}
        )
        if not records:
            samples_by_time = {}
            for timestamp, value, updated_at in counter_rows[machine]:
                latest = samples_by_time.get(timestamp)
                if latest is None or _timestamp_sort_value(
                    updated_at
                ) >= _timestamp_sort_value(latest[1]):
                    samples_by_time[timestamp] = (value, updated_at)
            samples = sorted(samples_by_time.items())
            before = [row for row in samples if row[0] < start_ist]
            inside = [row for row in samples if start_ist <= row[0] < end_ist]
            if not before or not inside:
                continue
            previous = before[-1][1][0]
            for timestamp, (value, _updated_at) in inside:
                delta = value - previous if value >= previous else value
                hour_key = timestamp.strftime("%Y-%m-%d %H:00")
                result[machine][hour_key] = result[machine].get(hour_key, 0) + max(
                    0, int(delta)
                )
                previous = value
            continue
        for doc in sorted(
            records.values(),
            key=lambda row: _parse_source_datetime(row.get("start")) or start_ist,
        ):
            timestamp = _parse_source_datetime(doc.get("start"))
            try:
                count = float(doc.get("count"))
            except (TypeError, ValueError):
                continue
            if (
                timestamp is None
                or not math.isfinite(count)
                or count < 0
                or timestamp < start_ist
                or timestamp >= end_ist
            ):
                continue
            hour_key = timestamp.strftime("%Y-%m-%d %H:00")
            result[machine][hour_key] = result[machine].get(hour_key, 0) + int(count)
    return result


def _get_hourly_data(machines, start_utc, end_utc, db, ist, machine_metadata=None):
    """
    Route each machine to its collection based on PMS_machine_info.category:
      fanuc       → mtlink_data  (start datetime)
      mbd         → mbd          (timestamp counter snapshots)
      fanuc_focas → machine_data (cycle_start / cycle_stop)
    No external API calls.
    """
    now_utc = datetime.now(timezone.utc)
    if end_utc > now_utc:
        end_utc = now_utc
    if start_utc >= end_utc:
        return [], [], list(machines)

    pms_machines = list(machines)
    cache_key = (
        f"hourly:v13:{','.join(sorted(pms_machines))}:"
        f"{start_utc.isoformat()}:{end_utc.isoformat()}"
    )
    try:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
    except Exception:
        pass

    alias, cats = machine_metadata or _build_machine_metadata(db, pms_machines)

    fanuc_machines = [m for m in pms_machines if cats.get(m) == _CAT_FANUC]
    mbd_machines = [m for m in pms_machines if cats.get(m) == _CAT_MBD]
    focas_machines = [m for m in pms_machines if cats.get(m) == _CAT_FANUC_FOCAS]
    known = set(fanuc_machines) | set(mbd_machines) | set(focas_machines)
    for machine in pms_machines:
        if machine not in known:
            logger.warning(
                "Hourly report has no production collection mapping for %s",
                machine,
            )

    fanuc_result = (
        _get_hourly_from_mtlink_data(fanuc_machines, start_utc, end_utc, ist, db, alias)
        if fanuc_machines
        else {}
    )
    mbd_result = (
        _get_hourly_from_mbd(mbd_machines, start_utc, end_utc, ist, db, alias)
        if mbd_machines
        else {}
    )
    focas_result = (
        _get_hourly_from_machine_data(
            focas_machines, start_utc, end_utc, ist, db, alias
        )
        if focas_machines
        else {}
    )

    machine_hour_map = {}
    for m in pms_machines:
        if m in fanuc_result:
            machine_hour_map[m] = fanuc_result[m]
        elif m in focas_result:
            machine_hour_map[m] = focas_result[m]
        else:
            machine_hour_map[m] = mbd_result.get(m, {})

    all_hours = _hour_spine(start_utc, end_utc, ist)
    rows = []
    for hour in all_hours:
        row = {"hour": hour}
        for machine in pms_machines:
            row[machine] = machine_hour_map.get(machine, {}).get(hour, 0)
        rows.append(row)

    result = (rows, all_hours, pms_machines)
    try:
        ttl = 30 if abs((end_utc - now_utc).total_seconds()) < 120 else 90
        cache.set(cache_key, result, timeout=ttl)
    except Exception:
        pass
    return result


def _get_machines(db):
    """Machine columns come only from PMS_machine_info."""
    try:
        names = [
            m
            for m in db["PMS_machine_info"].distinct("machine_name")
            if m and str(m).strip()
        ]
        return sorted(names)
    except Exception:
        logger.exception("Failed to load machine list")
        return []


def _extract_project_name(cell_id):
    """Derive project label from cell_id.

    e.g. BMWCELL-1 -> BMW, BOSCH -> BOSCH.
    Mirrors the same derivation used by core.views.machinedashboard.
    """
    if not cell_id:
        return ""
    cell = str(cell_id).strip().upper()
    head = cell.split("-", 1)[0]
    head = re.sub(r"CELL.*$", "", head)
    head = re.sub(r"\d+$", "", head)
    return head or cell


def _cells_for_project(db, project_filter):
    """Return cell_ids whose derived project name matches project_filter."""
    if not project_filter:
        return []
    target = project_filter.strip().upper()
    matched = []
    try:
        for cell in db["PMS_machine_info"].distinct("cell_id"):
            if not cell:
                continue
            if _extract_project_name(cell).upper() == target:
                matched.append(cell)
    except Exception:
        logger.debug("project cell resolution failed", exc_info=True)
    return matched


def _machines_by_cell_ids(db, cell_ids):
    """Return machine names whose cell_id is in cell_ids."""
    if not cell_ids:
        return []
    try:
        names = [
            m
            for m in db["PMS_machine_info"].distinct(
                "machine_name", {"cell_id": {"$in": cell_ids}}
            )
            if m and str(m).strip()
        ]
        return sorted(names)
    except Exception:
        logger.exception("Failed to load scoped machine list")
        return []


def _machines_by_cell_name_match(db, cell_name):
    """Return machine names whose stored cell_name matches the customer/line name."""
    if not cell_name:
        return []
    try:
        names = [
            m
            for m in db["PMS_machine_info"].distinct(
                "machine_name", {"cell_name": cell_name}
            )
            if m and str(m).strip()
        ]
        return sorted(names)
    except Exception:
        logger.debug("cell_name match query failed", exc_info=True)
        return []


def _session_scope(request):
    """Customer/project line selected in session.

    Prefers `selected_project` (set by machine dashboard), falls back to
    `selected_customer_name` (set by core/views/project.py).
    """
    if request is None:
        return ""
    return (request.session.get("selected_project") or "").strip() or (
        request.session.get("selected_customer_name") or ""
    ).strip()


def _scoped_machines(db, request=None):
    """Machines scoped to the session-selected customer/project line.

    Falls back to all machines when no scope is active or no match found.
    """
    scope = _session_scope(request)
    if not scope:
        return _get_machines(db)

    cells = _cells_for_project(db, scope)
    if cells:
        by_cell = _machines_by_cell_ids(db, cells)
        if by_cell:
            return by_cell

    # Fallback: customer name may be stored directly as cell_name on the machine.
    by_name = _machines_by_cell_name_match(db, scope)
    if by_name:
        return by_name

    return _get_machines(db)


def _resolve_machines(db, machine_param, request=None):
    """Return machine list — one machine if filtered, else all session-scoped."""
    all_machines = _scoped_machines(db, request)
    selected = (machine_param or "").strip()
    if not selected or selected.upper() in ("ALL", "*"):
        return all_machines
    if selected in all_machines:
        return [selected]
    lower_map = {m.lower(): m for m in all_machines}
    matched = lower_map.get(selected.lower())
    if matched:
        return [matched]
    return [selected]


def _cycle_time_seconds(value):
    """Read PMS_oee_cell cycle time as seconds (MM:SS or HH:MM:SS)."""
    text = str(value or "").strip()
    if not text:
        return 0
    if ":" not in text:
        try:
            return max(0, int(float(text)))
        except (TypeError, ValueError):
            return 0

    try:
        parts = [int(part) for part in text.split(":")]
    except ValueError:
        return 0
    if len(parts) == 2:
        minutes, seconds = parts
        if minutes < 0 or not 0 <= seconds < 60:
            return 0
        return minutes * 60 + seconds
    if len(parts) == 3:
        hours, minutes, seconds = parts
        if hours < 0 or not 0 <= minutes < 60 or not 0 <= seconds < 60:
            return 0
        return hours * 3600 + minutes * 60 + seconds
    return 0


def _machine_plan_metadata(db, machines):
    """Return latest configured part/process/cycle time for each machine."""
    result = {}
    machine_keys = {_norm_machine_key(machine): machine for machine in machines}
    try:
        docs = db["PMS_oee_cell"].find(
            {"processes.process.machines.machineName": {"$in": list(machines)}},
            {
                "partno_id": 1,
                "part_name": 1,
                "processes.cell_name": 1,
                "processes.process.processno": 1,
                "processes.process.description": 1,
                "processes.process.machines": 1,
            },
        )
        for doc in docs:
            for cell in doc.get("processes", []):
                for process in cell.get("process", []):
                    for machine_data in process.get("machines", []):
                        name = str(machine_data.get("machineName") or "").strip()
                        machine = machine_keys.get(_norm_machine_key(name))
                        if not machine or not name:
                            continue
                        status = str(machine_data.get("processStatus") or "").strip()
                        if status and status.lower() != "active":
                            continue

                        created_at = machine_data.get("createdAt")
                        created_key = (
                            created_at.isoformat()
                            if isinstance(created_at, datetime)
                            else str(created_at or "")
                        )
                        candidate = {
                            "partno_id": str(doc.get("partno_id") or ""),
                            "part_name": str(doc.get("part_name") or ""),
                            "cell_name": str(cell.get("cell_name") or ""),
                            "processno": str(process.get("processno") or ""),
                            "description": str(process.get("description") or ""),
                            "cycle_seconds": _cycle_time_seconds(
                                machine_data.get("cycleTime")
                            ),
                            "_created_key": created_key,
                        }
                        current = result.get(machine)
                        if (
                            not current
                            or candidate["_created_key"] > current["_created_key"]
                        ):
                            result[machine] = candidate
    except Exception:
        logger.exception("Failed to load machine plan data from PMS_oee_cell")
        raise

    part_ids = set()
    for metadata in result.values():
        part_id = metadata["partno_id"]
        if ObjectId.is_valid(part_id):
            part_ids.add(ObjectId(part_id))
    part_numbers = {}
    if part_ids:
        try:
            for part in db["PMS_partno"].find(
                {"_id": {"$in": list(part_ids)}},
                {"part_number": 1},
            ):
                part_numbers[str(part["_id"])] = str(part.get("part_number") or "")
        except Exception:
            logger.exception("Failed to load part numbers from PMS_partno")
            raise

    for metadata in result.values():
        metadata["part_number"] = part_numbers.get(metadata["partno_id"], "")
        metadata.pop("_created_key", None)
    return result


def _shift_report_rows(db, plant_code, machines, start_ist, end_ist):
    """Build one readable report row per machine and configured shift."""
    hour_starts = []
    hour_cursor = start_ist.replace(minute=0, second=0, microsecond=0)
    while hour_cursor < end_ist:
        hour_starts.append(hour_cursor)
        hour_cursor += timedelta(hours=1)

    metadata = _machine_plan_metadata(db, machines)
    hourly_machine_metadata = _build_machine_metadata(db, machines)
    day_groups = []
    report_date = start_ist.date() - timedelta(days=1)
    while report_date <= end_ist.date():
        windows = get_shift_windows_for_report_date(report_date, plant_code, db=db)
        if windows:
            day_groups.append((report_date, windows))
        report_date += timedelta(days=1)

    rows = []
    for _, windows in day_groups:
        first_start, last_end = windows[0][1], windows[-1][2]
        schedule_seconds = max(0, (last_end - first_start).total_seconds())
        if schedule_seconds <= 0:
            continue
        working_ratio = max(0, schedule_seconds - 90 * 60) / schedule_seconds

        shift_counts_by_window = {}
        for _, shift_start, shift_end in windows:
            query_start = max(shift_start, start_ist)
            query_end = min(shift_end, end_ist)
            if query_start >= query_end:
                continue
            shift_hourly_rows, _, _ = _get_hourly_data(
                machines,
                query_start.astimezone(timezone.utc),
                query_end.astimezone(timezone.utc),
                db,
                IST,
                hourly_machine_metadata,
            )
            counts_by_machine = {machine: {} for machine in machines}
            for hourly_row in shift_hourly_rows:
                hour = hourly_row.get("hour")
                if not hour:
                    continue
                for machine in machines:
                    counts_by_machine[machine][hour] = int(hourly_row.get(machine) or 0)
            shift_counts_by_window[(shift_start, shift_end)] = counts_by_machine

        for machine in machines:
            machine_meta = metadata.get(machine, {})
            cycle_seconds = machine_meta.get("cycle_seconds", 0)
            hourly_target = int(3600 // cycle_seconds) if cycle_seconds else 0

            shift_rows = []
            for shift_name, shift_start, shift_end in windows:
                clipped_start = max(shift_start, start_ist)
                clipped_end = min(shift_end, end_ist)
                if clipped_start >= clipped_end:
                    continue

                effective_seconds = (
                    clipped_end - clipped_start
                ).total_seconds() * working_ratio
                shift_rows.append(
                    {
                        "shift": shift_name,
                        "start": shift_start,
                        "end": shift_end,
                        "effective_seconds": effective_seconds,
                        "planned_qty": 0,
                    }
                )

            if cycle_seconds and shift_rows:
                raw_plans = [
                    item["effective_seconds"] / cycle_seconds for item in shift_rows
                ]
                planned_total = int(
                    sum(item["effective_seconds"] for item in shift_rows)
                    // cycle_seconds
                )
                base_plans = [int(value) for value in raw_plans]
                remainder = max(0, planned_total - sum(base_plans))
                order = sorted(
                    range(len(shift_rows)),
                    key=lambda idx: (-(raw_plans[idx] - base_plans[idx]), idx),
                )
                for idx, qty in enumerate(base_plans):
                    shift_rows[idx]["planned_qty"] = qty
                for idx in order[:remainder]:
                    shift_rows[idx]["planned_qty"] += 1

            for shift_row in shift_rows:
                shift_start = shift_row["start"]
                shift_end = shift_row["end"]
                query_start = max(shift_start, start_ist)
                query_end = min(shift_end, end_ist)
                hourly_counts = shift_counts_by_window.get(
                    (shift_start, shift_end), {}
                ).get(machine, {})

                actual_by_hour = {}
                for hour_start in hour_starts:
                    hour_end = hour_start + timedelta(hours=1)
                    if max(hour_start, query_start) < min(hour_end, query_end):
                        hour_key = hour_start.strftime("%Y-%m-%d %H:00")
                        actual_by_hour[hour_key] = hourly_counts.get(hour_key, 0)

                planned_qty = shift_row["planned_qty"]
                actual_qty = sum(actual_by_hour.values())
                rows.append(
                    {
                        "machine": machine,
                        "shift": shift_row["shift"],
                        "date": shift_start.strftime("%d-%m-%Y"),
                        "part_name": machine_meta.get("part_name", ""),
                        "part_number": machine_meta.get("part_number", ""),
                        "op_no": machine_meta.get("processno", ""),
                        "operator_name": "—",
                        "hourly_target": hourly_target,
                        **{
                            f"hour_{idx + 1}": actual_by_hour.get(
                                hour_start.strftime("%Y-%m-%d %H:00"), ""
                            )
                            for idx, hour_start in enumerate(hour_starts)
                        },
                        "planned_qty": planned_qty,
                        "actual_qty": actual_qty,
                        "gap_pct": (
                            round((planned_qty - actual_qty) * 100 / planned_qty)
                            if planned_qty
                            else None
                        ),
                    }
                )

    columns = [
        {"title": "Machine name", "field": "machine", "width": 150},
        {"title": "Shift", "field": "shift", "width": 95},
        # {"title": "Date", "field": "date", "width": 105},
        # {"title": "Part name", "field": "part_name", "width": 140},
        {"title": "Part number", "field": "part_number", "width": 110},
        # {"title": "Op. no.", "field": "op_no", "width": 80},
        # {"title": "Operator name", "field": "operator_name", "width": 120},
        {"title": "Hourly target", "field": "hourly_target", "width": 105},
    ]
    columns.extend(
        {
            "title": (
                f"{hour_start.strftime('%H:%M')} – "
                f"{(hour_start + timedelta(hours=1)).strftime('%H:%M')}"
            ),
            "field": f"hour_{idx}",
            "width": 150,
            "headerWordWrap": True,
            "cssClass": "hourly-time-column",
        }
        for idx, hour_start in enumerate(hour_starts, start=1)
    )
    columns.extend(
        [
            {"title": "Planned qty.", "field": "planned_qty", "width": 105},
            {"title": "Actual qty.", "field": "actual_qty", "width": 100},
            {"title": "Gap %", "field": "gap_pct", "width": 80},
        ]
    )
    for column in columns:
        column["headerWordWrap"] = True
    return rows, columns


@mongo_login_required
def hourly_report_page(request):
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    machines = _scoped_machines(db, request)
    all_machines = _get_machines(db)
    # Default: All machines
    default_machine = ""

    now_ist = datetime.now(IST)
    start_ist = now_ist.replace(hour=8, minute=0, second=0, microsecond=0)
    if now_ist < start_ist:
        start_ist -= timedelta(days=1)
    # Default To = now (not next-day 08:00) so UI matches existing hours
    end_ist = now_ist.replace(second=0, microsecond=0)

    default_start = start_ist.strftime("%Y-%m-%dT%H:%M")
    default_end = end_ist.strftime("%Y-%m-%dT%H:%M")

    return render(
        request,
        "Machinedashboard/hourlyreport.html",
        {
            "machines": machines,
            "all_machines": all_machines,
            "default_machine": default_machine,
            "default_start": default_start,
            "default_end": default_end,
            "chart_machine": machines[0] if machines else "",
            "chart_date": datetime.now(PLANT_TIMEZONE).date().isoformat(),
        },
    )


@mongo_login_required
def hourly_report_api(request):
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    from_str = (request.GET.get("from") or "").strip()
    to_str = (request.GET.get("to") or "").strip()
    machine_param = (request.GET.get("machine") or "").strip()

    if not from_str or not to_str:
        return JsonResponse({"error": "Missing from/to parameters"}, status=400)

    try:
        from_dt = datetime.fromisoformat(from_str)
        to_dt = datetime.fromisoformat(to_str)
    except ValueError:
        return JsonResponse(
            {"error": "Invalid datetime format. Use ISO format."}, status=400
        )

    if from_dt.tzinfo is None:
        from_dt = from_dt.replace(tzinfo=IST)
    if to_dt.tzinfo is None:
        to_dt = to_dt.replace(tzinfo=IST)

    from_dt_ist = from_dt.astimezone(IST)
    to_dt_ist = to_dt.astimezone(IST)
    now_ist = datetime.now(IST)
    # Clip To to now — never query / show future hours
    if to_dt_ist > now_ist:
        to_dt_ist = now_ist

    if from_dt_ist >= to_dt_ist:
        return JsonResponse(
            {"error": "From datetime must be before To datetime."}, status=400
        )

    span_hours = (to_dt_ist - from_dt_ist).total_seconds() / 3600.0
    if not machine_param and span_hours > 48:
        return JsonResponse(
            {
                "error": "All machines: keep range ≤ 48 hours, or pick one machine.",
            },
            status=400,
        )

    from_utc = from_dt_ist.astimezone(timezone.utc)
    to_utc = to_dt_ist.astimezone(timezone.utc)

    try:
        db = get_db_connection_machine(plant_code)
        machines = _resolve_machines(db, machine_param, request)

        if not machines:
            return JsonResponse({"rows": [], "columns": [], "machines": []})

        rows, columns = _shift_report_rows(
            db,
            plant_code,
            machines,
            from_dt_ist,
            to_dt_ist,
        )

        return JsonResponse(
            {
                "rows": rows,
                "columns": columns,
                "machines": machines,
                "from": from_dt_ist.isoformat(),
                "to": to_dt_ist.isoformat(),
            }
        )
    except Exception as exc:
        logger.exception("Hourly report API failed")
        return JsonResponse({"error": f"Server error: {str(exc)}"}, status=500)


@mongo_login_required
@require_GET
def hourly_chart_data_api(request):
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    requested_machines = [
        str(machine).strip()
        for machine in request.GET.getlist("machine")
        if str(machine).strip()
    ]
    if not requested_machines:
        single_machine = (request.GET.get("machine") or "").strip()
        if single_machine:
            requested_machines = [single_machine]
    requested_part = (request.GET.get("part_number") or "").strip()
    report_date = (request.GET.get("date") or "").strip()
    shift_value = (request.GET.get("shift") or "fullday").strip()
    changed_filter = (request.GET.get("changed_filter") or "").strip()
    if not report_date:
        return JsonResponse({"error": "Date is required."}, status=400)

    try:
        selected_date = datetime.strptime(report_date, "%Y-%m-%d").date()
    except ValueError:
        return JsonResponse({"error": "Invalid date. Use YYYY-MM-DD."}, status=400)
    now_local = datetime.now(PLANT_TIMEZONE).replace(tzinfo=None)
    if selected_date > now_local.date():
        return JsonResponse(
            {"error": "Future production dates are not available."}, status=400
        )

    try:
        db = get_db_connection_machine(plant_code)
        scoped_machines = _scoped_machines(db, request)
        shifts = _configured_working_shifts(db, plant_code)
        load_filter_options = changed_filter in ("", "date", "part", "filter")
        if load_filter_options:
            production_start, production_end = _shift_window_bounds(
                "fullday", report_date, shifts
            )
            if selected_date == now_local.date():
                production_end = min(production_end, now_local)
            part_numbers, selected_part, machine_options = (
                _trace_part_and_machine_options(
                    db,
                    plant_code,
                    scoped_machines,
                    requested_part,
                    production_start,
                    production_end,
                    shifts,
                )
            )
        else:
            part_numbers = None
            selected_part = requested_part
            machine_options = scoped_machines
        machine_lookup = {
            str(name).strip().casefold(): str(name).strip()
            for name in machine_options
            if str(name).strip()
        }
        invalid_machines = [
            machine
            for machine in requested_machines
            if machine.casefold() not in machine_lookup
        ]
        if invalid_machines and changed_filter == "filter":
            return JsonResponse(
                {
                    "error": (
                        "Selected machine(s) are not available for the current "
                        f"part and production date: {', '.join(invalid_machines)}."
                    )
                },
                status=400,
            )
        selected_machines = list(
            dict.fromkeys(
                machine_lookup[machine.casefold()]
                for machine in requested_machines
                if machine.casefold() in machine_lookup
            )
        )
        if not selected_machines and machine_options:
            selected_machines = list(machine_options)

        shift_options = [
            {
                "value": str(shift.get("display_order", index)),
                "text": (
                    f"{shift['name']} " f"({shift['start_time']}-{shift['end_time']})"
                ),
            }
            for index, shift in enumerate(shifts, start=1)
        ]
        shift_options.insert(0, {"value": "fullday", "text": "Full Day"})
        response_filters = {
            "date": report_date,
            "shift_options": shift_options,
            "part_number": selected_part,
        }
        if load_filter_options:
            response_filters.update(
                {
                    "part_numbers": part_numbers,
                    "part_filter_message": (
                        "Part Number filters the machine list. Hourly quantities "
                        "are read from the selected machine's category production "
                        "collection."
                    ),
                    "machine_options": machine_options,
                }
            )
        if not selected_machines:
            return JsonResponse(
                {
                    **response_filters,
                    "machines": [],
                    "machine_categories": {},
                    "source_collections": {},
                    "categories": [],
                    "values": [],
                    "time_intervals": [],
                    "machine_values": {},
                    "operators": [],
                    "operator_data_available": False,
                    "total_count": 0,
                }
            )

        machine_metadata = _build_machine_metadata(db, selected_machines)
        _, machine_categories = machine_metadata

        collection_by_category = {
            _CAT_FANUC: "mtlink_data",
            _CAT_FANUC_FOCAS: "machine_data",
            _CAT_MBD: "Mbd",
        }
        source_collections = {
            machine: collection_by_category.get(machine_categories.get(machine))
            for machine in selected_machines
        }
        unsupported_machines = [
            machine
            for machine, collection in source_collections.items()
            if not collection
        ]
        if unsupported_machines:
            return JsonResponse(
                {
                    "error": (
                        "Selected machine(s) have no supported production "
                        f"category mapping: {', '.join(unsupported_machines)}."
                    )
                },
                status=400,
            )

        start_local, configured_end = _shift_window_bounds(
            shift_value.casefold(), report_date, shifts
        )
        interval_categories, actual_end = _hourly_chart_buckets(
            start_local, configured_end, selected_date, now_local
        )
        hourly_values = {}
        machine_hourly_values = {machine: {} for machine in selected_machines}
        if actual_end > start_local:
            rows, _, _ = _get_hourly_data(
                selected_machines,
                start_local.replace(tzinfo=PLANT_TIMEZONE).astimezone(timezone.utc),
                actual_end.replace(tzinfo=PLANT_TIMEZONE).astimezone(timezone.utc),
                db,
                PLANT_TIMEZONE,
                machine_metadata,
            )
            for row in rows:
                hour = row.get("hour")
                if not hour:
                    continue
                hourly_values[hour] = sum(
                    _safe_int(row.get(machine)) for machine in selected_machines
                )
                for machine in selected_machines:
                    machine_hourly_values[machine][hour] = _safe_int(row.get(machine))

        bucket_start = start_local.replace(minute=0, second=0, microsecond=0)
        values = [
            hourly_values.get(
                (bucket_start + timedelta(hours=index)).strftime("%Y-%m-%d %H:00"),
                0,
            )
            for index in range(len(interval_categories))
        ]
        machine_values = {
            machine: [
                machine_hourly_values[machine].get(
                    (bucket_start + timedelta(hours=index)).strftime("%Y-%m-%d %H:00"),
                    0,
                )
                for index in range(len(interval_categories))
            ]
            for machine in selected_machines
        }
        categories = interval_categories
        if not any(values):
            categories = []
            values = []

        total_count = sum(values)
        selected_categories = {
            machine: machine_categories[machine] for machine in selected_machines
        }
        single_machine = len(selected_machines) == 1
        return JsonResponse(
            {
                "machines": selected_machines,
                "machine_categories": selected_categories,
                "source_collections": source_collections,
                "machine": selected_machines[0] if single_machine else "",
                "machine_category": (
                    selected_categories[selected_machines[0]]
                    if single_machine
                    else "multiple"
                ),
                "source_collection": (
                    source_collections[selected_machines[0]]
                    if single_machine
                    else "multiple"
                ),
                **response_filters,
                "categories": categories,
                "time_intervals": interval_categories,
                "machine_values": machine_values,
                "values": values,
                "operators": [],
                "operator_data_available": False,
                "total_count": total_count,
            }
        )
    except ShiftConfigurationError as exc:
        logger.error("Hourly chart shift configuration error: %s", exc)
        return JsonResponse({"error": str(exc)}, status=400)
    except Exception:
        logger.exception("Hourly chart data API failed")
        return JsonResponse({"error": "Unable to load hourly chart data."}, status=500)
