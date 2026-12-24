"""Views for machine dashboard and OEE metrics calculations."""

import hashlib
import json
import math
import re
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET
from requests.auth import HTTPBasicAuth

from core.mbd_cycle_utils import (
    finalize_mbd_cycle_time,
    mbd_aggregate_cycle_time_seconds,
    mbd_station_index_from_tag,
    mbd_value_to_seconds,
    parse_hhmmss_to_seconds,
    shift_scoped_machine_runtime_seconds,
    structured_doc_cycle_seconds,
)
from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability
from core.utility.machine_plan import get_cycle_setup_plan_qty_map
from core.utility.shift_utils import get_shift_windows_for_business_day
from core.views.mainviews import mongo_login_required


def _parse_api_datetime(value):
    if value is None:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _parse_part_value(raw):
    if raw is None:
        return None
    try:
        if isinstance(raw, (int, float)):
            return int(raw)
        s = str(raw).strip()
        if s == "":
            return None
        return int(float(s)) if "." in s else int(s)
    except (ValueError, TypeError):
        return None


def _event_datetime_for_log(log):
    return _parse_api_datetime(
        log.get("end") or log.get("timestamp") or log.get("start")
    )


def _log_overlaps_local_window(log, local_start, local_end, local_tz):
    if local_tz is None or local_start is None or local_end is None:
        return True

    start_dt = _parse_api_datetime(log.get("start"))
    end_dt = _parse_api_datetime(log.get("end"))
    timestamp_dt = _parse_api_datetime(log.get("timestamp"))

    if start_dt is not None and end_dt is not None:
        start_local = start_dt.astimezone(local_tz)
        end_local = end_dt.astimezone(local_tz)
        return start_local < local_end and end_local >= local_start

    if timestamp_dt is not None:
        ts_local = timestamp_dt.astimezone(local_tz)
        return local_start <= ts_local < local_end

    if start_dt is not None:
        start_local = start_dt.astimezone(local_tz)
        return start_local < local_end

    return False


def _count_counter_values(values):
    if not values:
        return 0

    segments = []
    cur = [values[0]]
    for i in range(1, len(values)):
        if values[i] < values[i - 1]:
            segments.append(cur)
            cur = [values[i]]
        else:
            cur.append(values[i])
    segments.append(cur)

    total_count = 0
    for seg in segments:
        if len(seg) == 1:
            total_count += 1
        else:
            total_count += seg[-1] - seg[0] + 1
    return max(0, total_count)


def calculate_daily_part_count(
    logs,
    start_date_obj=None,
    end_date_obj=None,
    local_start=None,
    local_end=None,
    local_tz=None,
):
    """
    Calculate daily part count from API logs with reset handling.

    Now:
    - Parses log timestamps, converts them to local_tz (if provided) and
      filters logs to the local_start..local_end window before counting.
    - Keeps previous reset-handling logic for numeric value parsing.
    """
    if not logs:
        return 0

    processed = []
    for log in logs:
        ts_dt = _event_datetime_for_log(log)
        if not ts_dt:
            continue

        if not _log_overlaps_local_window(log, local_start, local_end, local_tz):
            continue

        value = _parse_part_value(log.get("value"))
        if value is None:
            continue

        processed.append({"timestamp": ts_dt.isoformat(), "value": value})

    if not processed:
        return 0

    sorted_logs = sorted(processed, key=lambda x: x.get("timestamp", ""))
    values = [log["value"] for log in sorted_logs]

    return _count_counter_values(values)


def calculate_mtlink_shift_part_count(logs, local_start, local_end, local_tz):
    """
    MT-Link part count for production shift 08:00–08:00 IST (= 02:30–02:30 UTC same calendar span).

    - Each log is kept if its UTC interval overlaps [local_start, local_end)
      after conversion to local_tz. Open-ended intervals use their start time.
    - Rows with value 0 are omitted entirely.
    - Values are sorted by time; on a strict decrease (counter reset) a new segment starts.
    - For each monotonic non-decreasing segment [v0..vn]: parts += (vn - v0 + 1).
      A single retained value is treated as an absolute part count.
      Example: 167,168,169,170 → 170-167+1 = 4; then reset then 1 → +1 → total 5.
    """
    if not logs or local_tz is None or local_start is None or local_end is None:
        return 0

    rows = []
    for log in logs:
        if not _log_overlaps_local_window(log, local_start, local_end, local_tz):
            continue

        ts_dt = _event_datetime_for_log(log)
        if not ts_dt:
            continue

        v = _parse_part_value(log.get("value"))
        if v is None or v == 0:
            continue

        rows.append((ts_dt.isoformat(), v))

    if not rows:
        return 0

    rows.sort(key=lambda x: x[0])
    values = [v for _, v in rows]

    return _count_counter_values(values)


def get_stroke_count_for_window(
    db, machines, start_utc, end_utc, trace_collection="PCB_Trace"
):
    """Stroke counts for an explicit UTC window (used by daywise segments)."""

    stroke_count_map = {machine: 0 for machine in machines}
    alias_map = build_machine_alias_map(db, machines)

    if trace_collection == "work_order_entry":
        pipeline = [
            {
                "$match": {
                    "timestamp": {"$gte": start_utc, "$lt": end_utc},
                    "$or": [
                        {"machine_id": {"$in": machines}},
                        {"machine_name": {"$in": machines}},
                    ],
                }
            },
            {
                "$group": {
                    "_id": {
                        "$ifNull": [
                            {
                                "$cond": [
                                    {"$in": ["$machine_name", machines]},
                                    "$machine_name",
                                    None,
                                ]
                            },
                            "$machine_id",
                        ]
                    },
                    "total_stroke": {"$sum": "$stroke_count"},
                }
            },
        ]
        for doc in db[trace_collection].aggregate(pipeline):
            canonical = _resolve_canonical_machine(alias_map, doc.get("_id"), machines)
            if canonical:
                stroke_count_map[canonical] = stroke_count_map.get(canonical, 0) + (
                    doc.get("total_stroke") or 0
                )
    else:
        pipeline = [
            {
                "$match": {
                    "machine_name": {"$in": machines},
                    "created_at": {"$gte": start_utc, "$lt": end_utc},
                }
            },
            {
                "$group": {
                    "_id": "$machine_name",
                    "total_stroke": {"$sum": "$stroke_count"},
                }
            },
        ]
        for doc in db["machine_status"].aggregate(pipeline):
            stroke_count_map[doc["_id"]] = doc["total_stroke"]

    return stroke_count_map


def get_stroke_count_8am_to_8am(db, machines, trace_collection="PCB_Trace"):
    """
    Get stroke count per machine for production shift:
    Today 8:00 AM IST → Tomorrow 8:00 AM IST
    """
    IST = timezone(timedelta(hours=5, minutes=30))
    now_ist = datetime.now(IST)

    today_8am_ist = now_ist.replace(hour=8, minute=0, second=0, microsecond=0)
    if now_ist.hour < 8:
        today_8am_ist -= timedelta(days=1)

    tomorrow_8am_ist = today_8am_ist + timedelta(days=1)

    start_utc = today_8am_ist.astimezone(timezone.utc)
    end_utc = tomorrow_8am_ist.astimezone(timezone.utc)
    return get_stroke_count_for_window(
        db, machines, start_utc, end_utc, trace_collection
    )


def get_mbd_part_and_cycle_map(db, machines, shift_start, shift_end, plant_code=None):
    """Build MBD part and cycle-time map for machines in a shift window."""
    pipeline = [
        {
            "$match": {
                "timestamp": {"$gte": shift_start, "$lt": shift_end},
                "source": {"$in": machines},
                "$or": [
                    {"tag": "TOTAL PART COUNT"},
                    {"tag": "MACHINE CYCLE TIME"},
                    {"tag": "MACHINE CYCLE TIME STATION 1"},
                    {"tag": "MACHINE CYCLE TIME STATION 2"},
                    {"tag": "MACHINE CYCLE TIME STATION 3"},
                ],
            }
        },
        {"$sort": {"timestamp": -1}},
        {
            "$group": {
                "_id": {"source": "$source", "tag": "$tag"},
                "value": {"$first": "$value"},
                "timestamp": {"$first": "$timestamp"},
            }
        },
    ]

    mbd_map = {}

    for d in db["Mbd"].aggregate(pipeline):
        source = d["_id"]["source"]
        tag = d["_id"]["tag"]
        value = d.get("value")

        if source not in mbd_map:
            mbd_map[source] = {"station_cycle_seconds": {}}

        if tag == "TOTAL PART COUNT":
            try:
                mbd_map[source]["part_count"] = int(value) if value else 0
            except Exception:
                mbd_map[source]["part_count"] = 0

        elif tag == "MACHINE CYCLE TIME":
            mbd_map[source]["cycle_time"] = mbd_aggregate_cycle_time_seconds(
                value, plant_code=plant_code
            )

        elif tag.startswith("MACHINE CYCLE TIME STATION"):
            station_idx = mbd_station_index_from_tag(tag)
            if station_idx:
                mbd_map[source]["station_cycle_seconds"][station_idx] = (
                    mbd_value_to_seconds(value)
                )

    for source, data in mbd_map.items():
        finalize_mbd_cycle_time(source, data)

    return mbd_map


def _hhmmss_to_seconds(value):
    """Parse 'HH:MM:SS' (or H:MM:SS) duration string to integer seconds."""
    return parse_hhmmss_to_seconds(value)


def _coerce_datetime(value):
    """Accept datetime, ISO string, or epoch → datetime (or None)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        return _parse_api_datetime(value)
    if isinstance(value, (int, float)):
        try:
            raw = float(value)
            if raw > 1e12:
                raw /= 1000.0
            return datetime.fromtimestamp(raw, tz=timezone.utc)
        except (TypeError, ValueError, OSError):
            return None
    return None


def _as_comparable_utc(dt):
    """Normalize datetime to timezone-aware UTC for safe comparisons."""
    dt = _coerce_datetime(dt)
    if dt is None:
        return None
    if dt.tzinfo is None:
        # Plant feeds often store naive UTC or naive IST; try UTC first.
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_machine_data_map(db, machines, shift_start, shift_end, plant_code=None):
    """
    Latest in-shift machine_data doc per machine.

    Walks recent docs (newest first) so an out-of-window "latest" does not hide
    an older in-window snapshot. Time compare is tz-tolerant (aware UTC + naive
    UTC/IST walls) because Mongo feeds mix types.
    """
    if not machines:
        return {}

    machine_list = list(machines)
    machines_set = set(machine_list)
    # Map alternate spellings back to the PMS machine_name key
    alias_to_canon = {}
    for m in machine_list:
        alias_to_canon[m] = m
        alias_to_canon[str(m).strip().upper()] = m
        alias_to_canon[_normalize_machine_code(m)] = m

    shift_start_utc = _as_comparable_utc(shift_start)
    shift_end_utc = _as_comparable_utc(shift_end)
    start_naive_utc = shift_start_utc.replace(tzinfo=None) if shift_start_utc else None
    end_naive_utc = shift_end_utc.replace(tzinfo=None) if shift_end_utc else None
    start_naive_ist = (
        shift_start_utc.astimezone(IST).replace(tzinfo=None)
        if shift_start_utc
        else None
    )
    end_naive_ist = (
        shift_end_utc.astimezone(IST).replace(tzinfo=None) if shift_end_utc else None
    )

    def _in_shift_window(ts):
        if ts is None or shift_start_utc is None or shift_end_utc is None:
            return False
        # Mongo timestamps may be datetime OR ISO string — coerce first.
        ts = _coerce_datetime(ts)
        if ts is None:
            return False
        aware = _as_comparable_utc(ts)
        if aware and shift_start_utc <= aware < shift_end_utc:
            return True
        if ts.tzinfo is None:
            if start_naive_utc is not None and start_naive_utc <= ts < end_naive_utc:
                return True
            if start_naive_ist is not None and start_naive_ist <= ts < end_naive_ist:
                return True
        return False

    def _canon_name(raw):
        if raw in machines_set:
            return raw
        key = str(raw or "").strip()
        return (
            alias_to_canon.get(key)
            or alias_to_canon.get(key.upper())
            or alias_to_canon.get(_normalize_machine_code(key))
        )

    # Structured snapshots live in Mbd and/or machine_data (e.g. K-Palayam uses machine_data).
    try:
        limit = max(300, len(machine_list) * 100)
        docs = []
        collection_names = set(db.list_collection_names())
        for coll_name in ("Mbd", "machine_data"):
            if coll_name not in collection_names:
                continue
            batch = list(
                db[coll_name]
                .find({"machine_name": {"$in": machine_list}})
                .sort("timestamp", -1)
                .limit(limit)
            )
            docs.extend(batch)

        docs.sort(
            key=lambda d: _as_comparable_utc(d.get("timestamp"))
            or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )
    except Exception:
        return {}

    result = {}
    for doc in docs:
        machine = _canon_name(doc.get("machine_name"))
        if not machine or machine in result:
            continue
        if not _in_shift_window(doc.get("timestamp")):
            # Keep scanning older docs for this machine (do not mark resolved yet)
            continue

        try:
            part_count = int(doc.get("total_part_count") or 0)
        except (TypeError, ValueError):
            part_count = 0

        try:
            rejected = int(doc.get("not_ok_part_count") or 0)
        except (TypeError, ValueError):
            rejected = 0

        try:
            ok_count = int(doc.get("ok_part_count") or 0)
        except (TypeError, ValueError):
            ok_count = max(0, part_count - rejected)

        cycle_seconds = structured_doc_cycle_seconds(doc, plant_code=plant_code)

        if part_count <= 0 and cycle_seconds <= 0:
            continue

        result[machine] = {
            "part_count": part_count,
            "rejected_count": rejected,
            "ok_count": ok_count,
            "cycle_time": cycle_seconds,
            "run_time_seconds": _hhmmss_to_seconds(doc.get("overall_run_time")),
            "down_time_seconds": _hhmmss_to_seconds(doc.get("machine_down_time")),
            "target_count": doc.get("target_count") or 0,
            "alarm": doc.get("alarm") or 0,
            "timestamp": doc.get("timestamp"),
        }

    return result


def get_trace_count_map(
    db, machines, start_date_obj, end_date_obj, collection_name="PCB_Trace"
):
    """Return per-machine production counts from trace collection."""
    trace_data = {machine: 0 for machine in machines}
    alias_map = build_machine_alias_map(db, machines)

    pipeline = [
        {
            "$match": {
                "timestamp": {"$gte": start_date_obj, "$lt": end_date_obj},
                "flag": {"$in": [0, 1]},
                "$or": [
                    {"machine_id": {"$in": machines}},
                    {"machine_name": {"$in": machines}},
                ],
            }
        },
        {
            "$group": {
                "_id": {
                    "$ifNull": [
                        {
                            "$cond": [
                                {"$in": ["$machine_name", machines]},
                                "$machine_name",
                                None,
                            ]
                        },
                        "$machine_id",
                    ]
                },
                "total": {"$sum": {"$ifNull": ["$stroke_count", "$work_order_count"]}},
            }
        },
    ]

    for d in db[collection_name].aggregate(pipeline):
        canonical = _resolve_canonical_machine(alias_map, d.get("_id"), machines)
        if canonical:
            trace_data[canonical] = trace_data.get(canonical, 0) + (d.get("total") or 0)

    return trace_data


def get_rejected_count_map(
    db, machines, start_date_obj, end_date_obj, collection_name="PCB_Trace"
):
    """Return per-machine rejected counts from trace collection."""
    rejected_data = {machine: 0 for machine in machines}

    pipeline = [
        {
            "$match": {
                "timestamp": {"$gte": start_date_obj, "$lt": end_date_obj},
                "$or": [
                    {"machine_id": {"$in": machines}},
                    {"machine_name": {"$in": machines}},
                ],
            }
        },
        {
            "$group": {
                "_id": {
                    "$ifNull": [
                        {
                            "$cond": [
                                {"$in": ["$machine_name", machines]},
                                "$machine_name",
                                None,
                            ]
                        },
                        "$machine_id",
                    ]
                },
                "total_rejected": {"$sum": "$rejected_count"},
            }
        },
    ]

    for d in db[collection_name].aggregate(pipeline):
        if d["_id"] in rejected_data:
            rejected_data[d["_id"]] = d["total_rejected"]

    return rejected_data


def get_unplanned_downtime_map(db, machines, shift_start, shift_end):
    """Return per-machine unplanned downtime minutes for a window."""
    # Initialize with zero for all machines
    unplanned_total = {machine: 0 for machine in machines}

    unplanned_pipeline = [
        {
            "$match": {
                "$and": [
                    {
                        "$or": [
                            {"process_name": {"$in": machines}},
                            {"process": {"$in": machines}},
                            {"machine": {"$in": machines}},
                        ]
                    },
                    {
                        "$or": [
                            {"createdAt": {"$gte": shift_start, "$lt": shift_end}},
                            {"created_at": {"$gte": shift_start, "$lt": shift_end}},
                            {"createdat": {"$gte": shift_start, "$lt": shift_end}},
                        ]
                    },
                ]
            }
        },
        {"$unwind": "$unplanned_downtime"},
        {
            "$group": {
                "_id": {
                    "process": {
                        "$ifNull": [
                            "$process_name",
                            {"$ifNull": ["$process", "$machine"]},
                        ]
                    }
                },
                "total": {"$sum": {"$toInt": "$unplanned_downtime.minutes"}},
            }
        },
    ]

    for d in db["PMS_unplanneddowntime"].aggregate(unplanned_pipeline):
        process = d["_id"]["process"]
        if process in unplanned_total:
            unplanned_total[process] += d["total"]
        else:
            # case-insensitive fallback
            for m in machines:
                if process and str(process).lower() == m.lower():
                    unplanned_total[m] += d["total"]
                    break

    return unplanned_total


def build_process_cycle_time_map(cell_docs):
    """
    First cycle time per processName from PMS_oee_cell (same order as legacy nested loops).
    Used once per bulk OEE run instead of scanning all cell_docs per machine.
    """
    out = {}
    if not cell_docs:
        return out
    for doc in cell_docs:
        for cell in doc.get("processes", []):
            for p in cell.get("process", []):
                pname = p.get("processName")
                ct = p.get("cycleTime")
                if not pname or not ct or pname in out:
                    continue
                try:
                    parts = str(ct).split(":")
                    m = int(parts[0])
                    s = int(parts[1]) if len(parts) > 1 else 0
                    out[pname] = m * 60 + s
                except (ValueError, IndexError, TypeError):
                    continue
    return out


def get_api_part_and_cycle_time(
    machine,
    start_date_obj,
    IST,
    local_now,
    settings,
):
    """
    Returns:
        total_part_count (int)
        ct_seconds (int)
        api_used (bool)
    """

    total_part_count = 0
    ct_seconds = 0
    api_used = False

    # Shift 08:00–08:00 IST based on the selected start_date_obj
    start_ist = datetime.combine(start_date_obj, time(8, 0)).replace(tzinfo=IST)
    end_ist = start_ist + timedelta(days=1)

    shift_start_utc = start_ist.astimezone(timezone.utc)
    shift_end_utc = end_ist.astimezone(timezone.utc)

    # Short cache: same machine/shift hit many times when switching project/cell filters.
    day_key = start_ist.strftime("%Y-%m-%d")
    api_cache_key = f"md_mtlink_api:{machine}:{day_key}"
    cached_api = cache.get(api_cache_key)
    if cached_api is not None:
        return cached_api

    api_url = f"{settings.MTLINK_API_BASE_URL}/{machine}/monitorings/PartsNum_path1_{machine}/logs"
    api_url2 = f"{settings.MTLINK_API_BASE_URL}/{machine}/monitorings/PartCounter_{machine}/logs"

    params = {
        "start": shift_start_utc.isoformat().replace("+00:00", "Z"),
        "end": shift_end_utc.isoformat().replace("+00:00", "Z"),
    }

    logs_all = []
    total_part_count = 0
    for url in (api_url, api_url2):
        try:
            response = requests.get(
                url,
                auth=HTTPBasicAuth(
                    settings.MTLINK_API_USERNAME,
                    settings.MTLINK_API_PASSWORD,
                ),
                params=params,
                timeout=settings.MTLINK_API_TIMEOUT,
            )
            response.raise_for_status()
            logs_json = response.json()
            logs = logs_json if isinstance(logs_json, list) else []
            if not logs:
                continue
            total_part_count += calculate_mtlink_shift_part_count(
                logs, start_ist, end_ist, IST
            )
            logs_all.extend(logs)
        except Exception:
            log_traceability(
                f"API Error for {machine} at {url}: {traceback.format_exc()}"
            )

    if not logs_all:
        z = (0, 0, False)
        cache.set(api_cache_key, z, 5)
        return z

    # -----------------------------
    # Cycle time calculation
    # -----------------------------
    valid_logs = []

    for log in logs_all:
        if not _log_overlaps_local_window(log, start_ist, end_ist, IST):
            continue
        valid_logs.append(log)

    def _cycle_sort_key(x):
        return (
            _parse_api_datetime(x.get("start"))
            or _event_datetime_for_log(x)
            or datetime.min.replace(tzinfo=timezone.utc)
        )

    valid_logs_sorted = sorted(valid_logs, key=_cycle_sort_key)

    cycle_times = []

    for log in valid_logs_sorted:
        start_ts = log.get("start")
        end_ts = log.get("end")
        if not start_ts or not end_ts:
            continue

        try:
            start_dt = datetime.fromisoformat(start_ts.replace("Z", "+00:00"))
            end_dt = datetime.fromisoformat(end_ts.replace("Z", "+00:00"))
            cycle_time_sec = (end_dt - start_dt).total_seconds()

            if 1 <= cycle_time_sec <= 3600:
                cycle_times.append(cycle_time_sec)

        except Exception:
            log_traceability(f"Error getting cycle time: {traceback.format_exc()}")

    if cycle_times:
        ct_seconds = int(sum(cycle_times) / len(cycle_times))

    api_used = len(logs_all) > 0

    result = (total_part_count, ct_seconds, api_used)

    cache.set(api_cache_key, result, 15)
    return result


def _fanuc_machine_names_from_db(db, machines):
    """Return FANUC-category machines from PMS_machine_info using real DB aliases."""
    import logging as _logging

    _log = _logging.getLogger(__name__)

    cleaned = sorted({str(m).strip() for m in (machines or []) if str(m).strip()})
    if not cleaned:
        return set()

    docs = list(
        db["PMS_machine_info"].find(
            {
                "$or": [
                    {"machine_name": {"$in": cleaned}},
                    {"machine_id": {"$in": cleaned}},
                    {"cell_id": {"$in": cleaned}},
                ]
            },
            {"machine_name": 1, "machine_id": 1, "cell_id": 1, "category": 1, "_id": 0},
        )
    )

    fanuc = set()
    for doc in docs:
        name = str(doc.get("machine_name") or doc.get("machine_id") or "").strip()
        if not name:
            continue
        category = str(doc.get("category") or "").strip().lower()
        if "fanuc" in category.replace("-", "_").replace(" ", "_"):
            fanuc.add(name)

    missing = [m for m in cleaned if m not in fanuc]
    if missing:
        try:
            found_in_mtlink = set(
                db["mtlink_data"].distinct("machine", {"machine": {"$in": missing}})
            )
            fanuc.update(found_in_mtlink)
            if found_in_mtlink:
                _log.info(
                    "MTLINK FANUC DETECT | bulk fallback added %d machines: %s",
                    len(found_in_mtlink),
                    sorted(found_in_mtlink),
                )
        except Exception as _exc:
            _log.warning("MTLINK FANUC DETECT | bulk fallback failed: %s", _exc)

    _log.info(
        "MTLINK FANUC DETECT | from %d candidates, %d classified as FANUC/mtlink: %s",
        len(cleaned),
        len(fanuc),
        sorted(fanuc),
    )
    return fanuc


def _count_mtlink_docs(logs, local_start, local_end, local_tz):
    """
    Count parts from mtlink_data docs.
    """
    if not logs or local_tz is None or local_start is None or local_end is None:
        return 0

    total = 0
    for log in logs:
        if not _log_overlaps_local_window(log, local_start, local_end, local_tz):
            continue
        # value=0 = idle/no-production event, skip
        v = _parse_part_value(log.get("value"))
        if v is None or v == 0:
            continue
        # Each valid doc = 1 part (count field is always 1)
        total += 1

    return total


def get_mtlink_data_count_map(db, machines, shift_start, shift_end, plant_code=None):
    """Bulk mtlink_data part count for FANUC/mtlink machines only."""
    import logging as _logging

    _log = _logging.getLogger(__name__)

    if not machines:
        return {}, {}

    machine_list = sorted({str(m).strip() for m in machines if str(m).strip()})
    if not machine_list:
        return {}, {}

    fanuc_machines = _fanuc_machine_names_from_db(db, machine_list)
    if not fanuc_machines:
        _log.warning(
            "MTLINK DB COUNT | no FANUC/mtlink machines from %d candidates",
            len(machine_list),
        )
        return {}, {}

    machine_list = sorted(fanuc_machines)
    _log.info(
        "MTLINK DB COUNT | querying %d machines: %s", len(machine_list), machine_list
    )

    mtlink_coll = db["mtlink_data"]
    try:
        mtlink_coll.create_index(
            [("machine", 1), ("start", 1), ("end", 1)],
            name="idx_mtlink_machine_start_end",
        )
    except Exception:
        pass

    # Window in IST (collector stores start/end as IST ISO strings)
    window_start_ist = shift_start.astimezone(IST)
    window_end_ist = shift_end.astimezone(IST)
    start_iso_ist = window_start_ist.isoformat()
    end_iso_ist = window_end_ist.isoformat()

    _log.info(
        "MTLINK DB COUNT | window start=%s end=%s (IST)",
        start_iso_ist,
        end_iso_ist,
    )

    # Use the EXACT same counting function as the OEE report (oee_report_source).
    # _fanuc_mtlink_stats_from_docs is proven correct — it matches the OEE report output.
    # It handles: PartCounter vs PartsNum_path1 separation, start_key dedup,
    # _count_counter_values on sorted values, cycle time from start/end delta.
    from core.oee_report_source import _fanuc_mtlink_stats_from_docs

    raw_docs = list(
        mtlink_coll.find(
            {
                "machine": {"$in": machine_list},
                "start": {"$gte": start_iso_ist, "$lt": end_iso_ist},
                "value": {"$ne": 0},
            },
            {"machine": 1, "source": 1, "start": 1, "end": 1, "value": 1, "_id": 0},
        )
    )
    _log.info("MTLINK DB COUNT | raw docs fetched: %d", len(raw_docs))

    counts, cycle_times = _fanuc_mtlink_stats_from_docs(
        raw_docs, machine_list, window_start_ist, window_end_ist
    )

    for machine, count in counts.items():
        ct = cycle_times.get(machine, 0)
        _log.info(
            "MTLINK DB COUNT | machine=%s | count=%s | cycle_sec=%s | window=[%s, %s]",
            machine,
            count,
            ct,
            start_iso_ist,
            end_iso_ist,
        )

    non_zero = {m: c for m, c in counts.items() if c > 0}
    _log.info("MTLINK DB COUNT | final map (non-zero): %s", non_zero)

    return counts, cycle_times


def _clamp_oee_pct(value, lo=0.0, hi=100.0):
    """Clamp OEE percentages to the valid 0–100% range."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(v):
        return 0.0
    return min(max(lo, v), hi)


def _oee_planned_runtime_seconds(runtime_windows, now_utc, break_seconds):
    """Sum elapsed selected-window time, capped at now and net of each break."""
    total_seconds = 0.0
    break_seconds = max(0, break_seconds)
    for window in runtime_windows:
        elapsed_seconds = max(
            0,
            (min(window["end"], now_utc) - window["start"]).total_seconds(),
        )
        total_seconds += max(0, elapsed_seconds - min(break_seconds, elapsed_seconds))
    return total_seconds


def calculate_bulk_oee_metrics_day(
    db,
    machines,
    start_date_obj,
    end_date_obj,
    total_time_minutes,
    trace_collection="PCB_Trace",
    allow_api_fallback=True,
    use_window_runtime=False,
    plant_code=None,
    runtime_windows=None,
    runtime_break_seconds=0,
):
    """Compute daywise OEE metrics for many machines."""

    IST = timezone(timedelta(hours=5, minutes=30))
    now_ist = datetime.now(IST)
    now_utc = now_ist.astimezone(timezone.utc)

    start_day_ist = start_date_obj.astimezone(IST).date()
    end_day_ist = end_date_obj.astimezone(IST).date()
    is_today = (
        start_day_ist <= now_ist.date() <= end_day_ist
        if use_window_runtime
        else start_day_ist == now_ist.date()
        or (end_day_ist == now_ist.date() and now_ist.time() < time(8, 0))
    )

    shift_start = start_date_obj
    shift_end = end_date_obj

    cost_data = cache.get_or_set(
        "cost_data",
        lambda: {
            doc["machine_name"]: float(doc["cost"]) for doc in db["PMS_costing"].find()
        },
        60,
    )

    part_cost_data = cache.get_or_set(
        "part_cost_data",
        lambda: {
            doc["part_name"]: float(doc.get("partcost", 0))
            for doc in db["PMS_partcosting"].find()
        },
        60,
    )

    actual_runtime_seconds_today = 0
    if not use_window_runtime:
        shift_start_ist = now_ist.replace(hour=8, minute=0, second=0, microsecond=0)
        if now_ist.hour < 8:
            shift_start_ist -= timedelta(days=1)
        actual_runtime_seconds_today = max(
            0, (now_ist - shift_start_ist).total_seconds()
        )

    unplanned_total = get_unplanned_downtime_map(
        db, machines, shift_start, shift_end  # ✅ FIXED
    )

    rejected_data = get_rejected_count_map(
        db, machines, start_date_obj, end_date_obj, trace_collection
    )
    trace_data = get_trace_count_map(
        db, machines, start_date_obj, end_date_obj, trace_collection
    )

    mbd_part_count_map = get_mbd_part_and_cycle_map(
        db, machines, shift_start, shift_end, plant_code=plant_code
    )
    machine_data_map = get_machine_data_map(
        db, machines, shift_start, shift_end, plant_code=plant_code
    )

    cell_cache_key = f"cell_docs:{shift_start.isoformat()}:{shift_end.isoformat()}"
    cell_docs = cache.get_or_set(
        cell_cache_key,
        lambda: list(
            db["PMS_oee_cell"].find(
                {"processes.process.createdAt": {"$gte": shift_start, "$lt": shift_end}}
            )
        ),
        60,
    )

    stroke_count_map = get_stroke_count_for_window(
        db, machines, shift_start, shift_end, trace_collection
    )

    local_now = datetime.now(IST)
    process_cycle_from_cell = build_process_cycle_time_map(cell_docs)

    mtlink_count_map = {}
    mtlink_cycle_map = {}
    if machines:
        mtlink_count_map, mtlink_cycle_map = get_mtlink_data_count_map(
            db, machines, shift_start, shift_end, plant_code=plant_code
        )

    result = []

    for machine in machines:

        unplanned_minutes = unplanned_total.get(machine, 0)
        rejected_count = rejected_data.get(machine, 0)
        today_stroke_count = stroke_count_map.get(machine, 0)

        total_part_count = 0
        ct_seconds = 0
        ct_minutes = 0.0
        cycle_time_available = False
        api_data_used = False
        used_machine_data = False

        machine_doc = machine_data_map.get(machine) or {}
        mbd_data = mbd_part_count_map.get(machine, {})

        is_mtlink_machine = machine in mtlink_count_map

        if is_mtlink_machine:
            # MT-Link machine: take count from mtlink_data (primary source).
            mtlink_count = mtlink_count_map.get(machine, 0)
            if mtlink_count > 0:
                total_part_count = mtlink_count
            if "rejected_count" not in machine_doc:
                rejected_count = 0
            # Cycle time: prefer mtlink_data avg cycle, then MBD/machine_data, then cell
            if mtlink_cycle_map.get(machine, 0) > 0:
                ct_seconds = mtlink_cycle_map[machine]
                ct_minutes = round(ct_seconds / 60, 2)
                cycle_time_available = True
            elif machine_doc.get("cycle_time", 0) > 0:
                ct_seconds = machine_doc["cycle_time"]
                ct_minutes = round(ct_seconds / 60, 2)
                cycle_time_available = True
            elif mbd_data.get("cycle_time", 0) > 0:
                ct_seconds = mbd_data["cycle_time"]
                ct_minutes = round(ct_seconds / 60, 2)
                cycle_time_available = True
        else:
            # Non-MT-Link machine: MBD / machine_data path (unchanged)
            if machine_doc.get("part_count", 0) > 0:
                total_part_count = machine_doc["part_count"]
                used_machine_data = True
                if "rejected_count" in machine_doc:
                    rejected_count = machine_doc["rejected_count"]
            elif "part_count" in mbd_data:
                total_part_count = mbd_data["part_count"]

            if machine_doc.get("cycle_time", 0) > 0:
                ct_seconds = machine_doc["cycle_time"]
                ct_minutes = round(ct_seconds / 60, 2)
                cycle_time_available = True
                used_machine_data = True
            elif mbd_data.get("cycle_time", 0) > 0:
                ct_seconds = mbd_data["cycle_time"]
                ct_minutes = round(ct_seconds / 60, 2)
                cycle_time_available = True

        # ===== Trace fallback (all machines) =====
        if not total_part_count:
            total_part_count = trace_data.get(machine, 0)

        # ===== Cell fallback (O(1) lookup; was O(machines * cell_docs)) =====
        if not cycle_time_available:
            ct_cell = process_cycle_from_cell.get(machine)
            if ct_cell:
                ct_seconds = ct_cell
                ct_minutes = round(ct_seconds / 60, 2)
                cycle_time_available = True

        if ct_seconds <= 0:
            ct_seconds = 1
            ct_minutes = round(ct_seconds / 60, 2)

        rejected_count = min(max(0, rejected_count), total_part_count)

        has_data = (
            total_part_count > 0
            or trace_data.get(machine, 0) > 0
            or today_stroke_count > 0
            or cycle_time_available
            or used_machine_data
        )

        if not has_data:
            result.append(
                {
                    "machine": machine,
                    "unplanned_downtime": unplanned_minutes,
                    "availability": 0,
                    "performance": 0,
                    "quality": 0,
                    "overall_oee": 0,
                    "total_count": 0,
                    "rejected_count": 0,
                    "ideal_runtime": 0,
                    "runtime_minutes": 0,
                    "downtime_cost": 0,
                    "revenue_loss_rejection": 0,
                    "cycle_time_minutes": 0,
                    "cycle_time_seconds": 0,
                    "cycle_time_available": False,
                    "data_source": "No Data",
                    "has_data": False,
                    "has_downtime": unplanned_minutes > 0,
                    "status": "OFF",
                    "stroke_count": today_stroke_count,
                }
            )
            continue

        good_count = max(0, total_part_count - rejected_count)

        if use_window_runtime:
            windows = runtime_windows or [
                {"start": start_date_obj, "end": end_date_obj}
            ]
            planned_runtime_seconds = _oee_planned_runtime_seconds(
                windows,
                now_utc,
                runtime_break_seconds,
            )
        elif is_today:
            planned_runtime_seconds = actual_runtime_seconds_today
        else:
            planned_runtime_seconds = total_time_minutes * 60

        planned_runtime_seconds = max(0, planned_runtime_seconds)
        operating_runtime_seconds = max(
            0, planned_runtime_seconds - (unplanned_minutes * 60)
        )
        if planned_runtime_seconds > 0:
            scoped_runtime = shift_scoped_machine_runtime_seconds(
                machine_doc.get("run_time_seconds", 0),
                planned_runtime_seconds,
            )
            if scoped_runtime > 0:
                operating_runtime_seconds = scoped_runtime

        planned_runtime_minutes = planned_runtime_seconds / 60
        total_runtime = operating_runtime_seconds / 60

        availability = (
            round((total_runtime / planned_runtime_minutes) * 100, 2)
            if planned_runtime_minutes > 0
            else 0
        )

        performance = (
            round(
                ((ct_seconds * total_part_count) / operating_runtime_seconds) * 100,
                2,
            )
            if operating_runtime_seconds > 0
            else 0
        )
        quality = (
            round((good_count / total_part_count) * 100, 2) if total_part_count else 0
        )

        availability = _clamp_oee_pct(availability)
        performance = _clamp_oee_pct(performance)
        quality = _clamp_oee_pct(quality)

        overall_oee = round((availability * performance * quality) / 10000, 2)

        downtime_cost = round((unplanned_minutes / 60) * cost_data.get(machine, 0), 2)
        rejection_loss = round(rejected_count * part_cost_data.get(machine, 0), 2)

        if is_mtlink_machine and mtlink_count_map.get(machine, 0) > 0:
            data_source_label = "MT-Link DB"
        elif used_machine_data:
            data_source_label = "Machine Data"
        elif machine in mbd_part_count_map:
            data_source_label = "MBD"
        elif api_data_used:
            data_source_label = "API"
        elif trace_data.get(machine):
            data_source_label = "Trace"
        else:
            data_source_label = "Cell Data"

        result.append(
            {
                "machine": machine,
                "unplanned_downtime": unplanned_minutes,
                "availability": availability,
                "performance": performance,
                "quality": quality,
                "overall_oee": overall_oee,
                "total_count": total_part_count,
                "rejected_count": rejected_count,
                "ideal_runtime": ct_seconds * total_part_count,
                "runtime_minutes": total_runtime,
                "downtime_cost": downtime_cost,
                "revenue_loss_rejection": rejection_loss,
                "cycle_time_minutes": ct_minutes,
                "cycle_time_seconds": ct_seconds,
                "cycle_time_available": cycle_time_available,
                "data_source": data_source_label,
                "has_data": True,
                "has_downtime": unplanned_minutes > 0,
                "status": "ON",
                "stroke_count": today_stroke_count,
            }
        )

    return result


def get_unplanned_downtime_reasons_map(db, machines, shift_start, shift_end):
    """
    Returns aggregated unplanned downtime reasons for given machines
    within the shift window.
    """

    pipeline = [
        {
            "$match": {
                "$and": [
                    {
                        "$or": [
                            {"process_name": {"$in": machines}},
                            {"process": {"$in": machines}},
                            {"machine": {"$in": machines}},
                            {"machine_name": {"$in": machines}},
                        ]
                    },
                    {
                        "$or": [
                            {"createdAt": {"$gte": shift_start, "$lt": shift_end}},
                            {"created_at": {"$gte": shift_start, "$lt": shift_end}},
                            {"createdat": {"$gte": shift_start, "$lt": shift_end}},
                        ]
                    },
                ]
            }
        },
        {"$unwind": "$unplanned_downtime"},
        {
            "$group": {
                "_id": {
                    "reason": {
                        "$ifNull": [
                            "$unplanned_downtime.short_text",
                            "$unplanned_downtime.code_group",
                        ]
                    }
                },
                "minutes": {"$sum": {"$toInt": "$unplanned_downtime.minutes"}},
            }
        },
        {
            "$project": {
                "_id": 0,
                "name": {"$ifNull": ["$_id.reason", "Unknown"]},
                "y": "$minutes",
            }
        },
        {"$sort": {"y": -1}},
    ]

    try:
        return list(db["PMS_unplanneddowntime"].aggregate(pipeline))
    except Exception:
        return []


IST = timezone(timedelta(hours=5, minutes=30))


def _extract_project_name(cell_id):
    """
    Derive project label from cell_id.
    Example: BMWCELL-1 -> BMW, BOSCH -> BOSCH.
    """
    if not cell_id:
        return ""

    cell = str(cell_id).strip().upper()
    head = cell.split("-", 1)[0]
    head = re.sub(r"CELL.*$", "", head)
    head = re.sub(r"\d+$", "", head)
    return head or cell


def get_shift_window_for_date(date_str, plant_code=""):
    """
    Input  : 'YYYY-MM-DD' (production/report date)
    Output : [shift1_start on that date, shift1_start on next date)

    Uses get_report_day_window — same logic as oeereport.py / oee_report_source.py.
    This ensures dashboard counts match the OEE report counts exactly.

    Example: date_str='2026-09-11', shift1=08:00
      → start = 2026-09-11T08:00 IST
      → end   = 2026-09-12T08:00 IST
    """
    from core.utility.shift_utils import get_report_day_window as _get_report_day_window

    local_date = datetime.strptime(date_str, "%Y-%m-%d").date()

    if plant_code:
        try:
            start_ist, end_ist, _ = _get_report_day_window(local_date, plant_code)
            return (
                start_ist.astimezone(timezone.utc),
                end_ist.astimezone(timezone.utc),
            )
        except Exception:
            pass

    # Fallback: 08:00 → next day 08:00
    local_shift_start = datetime.combine(local_date, time(8, 0), tzinfo=IST)
    shift_start_utc = local_shift_start.astimezone(timezone.utc)
    shift_end_utc = shift_start_utc + timedelta(days=1)
    return shift_start_utc, shift_end_utc


def _resolve_dashboard_filters(request):
    """
    Resolve project/cell/machine filters from GET and return a normalized
    """
    plant_code = request.session.get("plant_code", "")
    today = datetime.now().date()
    start_date = today.strftime("%Y-%m-%d")
    end_date = today.strftime("%Y-%m-%d")

    machine_filter = request.GET.get("machine", "")
    cell_filter = request.GET.get("cell", "")
    project_filter = request.GET.get("project", "").strip()
    customer_filter = (request.session.get("selected_customer_name") or "").strip()

    start_date_obj, end_date_obj = get_shift_window_for_date(start_date, plant_code)
    return {
        "plant_code": plant_code,
        "start_date": start_date,
        "end_date": end_date,
        "start_date_obj": start_date_obj,
        "end_date_obj": end_date_obj,
        "shift_start": start_date_obj,
        "shift_end": end_date_obj,
        "machine_filter": machine_filter,
        "cell_filter": cell_filter,
        "project_filter": project_filter,
        "customer_filter": customer_filter,
    }


def _build_filter_context(db, filters):
    """
    Build the filter UI context (cells, machines, project cards, machine->cell map).
    """
    plant_code = filters["plant_code"]
    project_filter = filters["project_filter"]
    cell_filter = filters["cell_filter"]
    customer_filter = filters.get("customer_filter", "")

    master_key = f"machine_dashboard_master:{plant_code}"
    master_data = cache.get_or_set(
        master_key,
        lambda: {
            "all_cells": sorted(
                cell
                for cell in db["PMS_machine_info"].distinct("cell_id")
                if cell is not None
            ),
        },
        120,
    )
    all_cells = master_data["all_cells"]
    project_map = {}
    for cell in all_cells:
        project_name = _extract_project_name(cell)
        project_map.setdefault(project_name, []).append(cell)

    project_cards = sorted(project_map.keys())

    machine_query = {}
    cells_for_project = []
    customer_scope = bool(customer_filter) and (
        not project_filter or project_filter.casefold() == customer_filter.casefold()
    )
    if customer_scope:
        cells_for_project = [
            cell
            for cell in all_cells
            if str(cell or "").strip().upper().startswith(customer_filter.upper())
        ]
        customer_prefix = re.compile(f"^{re.escape(customer_filter)}", re.IGNORECASE)
        machine_query = {
            "$or": [
                {"cell_name": customer_prefix},
                {"cell_id": customer_prefix},
                {"cell_id": {"$in": cells_for_project}},
            ]
        }
        all_cells = sorted(cells_for_project)
    elif project_filter:
        cells_for_project = project_map.get(project_filter, [])
        if customer_filter:
            cells_for_project = [
                cell
                for cell in cells_for_project
                if str(cell or "").strip().upper().startswith(customer_filter.upper())
            ]
        machine_query["cell_id"] = {"$in": cells_for_project}
        all_cells = sorted(cells_for_project)

    if cell_filter:
        if customer_scope:
            if cell_filter not in cells_for_project:
                machine_query = {"cell_id": {"$in": []}}
            else:
                machine_query = {"$and": [machine_query, {"cell_id": cell_filter}]}
        else:
            machine_query["cell_id"] = cell_filter

    machine_rows = list(
        db["PMS_machine_info"].find(
            machine_query,
            {"_id": 0, "machine_name": 1, "cell_id": 1, "category": 1},
        )
    )
    visible_rows = [
        row
        for row in machine_rows
        if str(row.get("category") or "").strip().lower() != "manual"
        and row.get("machine_name")
    ]
    all_machines = sorted({row["machine_name"] for row in visible_rows})

    if filters["machine_filter"]:
        filtered_machines = (
            [filters["machine_filter"]]
            if filters["machine_filter"] in all_machines
            else []
        )
    else:
        filtered_machines = all_machines

    machine_cell_query = {}
    if customer_scope:
        customer_prefix = re.compile(f"^{re.escape(customer_filter)}", re.IGNORECASE)
        machine_cell_query = {
            "$or": [
                {"cell_name": customer_prefix},
                {"cell_id": customer_prefix},
                {"cell_id": {"$in": cells_for_project}},
            ]
        }
    elif project_filter:
        machine_cell_query["cell_id"] = {"$in": cells_for_project}
    machine_cell_map = list(
        db["PMS_machine_info"].find(
            machine_cell_query,
            {"_id": 0, "machine_name": 1, "cell_id": 1, "category": 1},
        )
    )
    machine_cell_map = [
        row
        for row in machine_cell_map
        if str(row.get("category") or "").strip().lower() != "manual"
    ]
    machine_cell_map = [
        {"machine_name": row.get("machine_name"), "cell_id": row.get("cell_id")}
        for row in machine_cell_map
    ]

    return {
        "all_cells": all_cells,
        "all_machines": all_machines,
        "project_cards": project_cards,
        "project_map": project_map,
        "cells_for_project": cells_for_project,
        "filtered_machines": filtered_machines,
        "machine_cell_map": machine_cell_map,
        "selected_project": project_filter,
        "selected_cell": cell_filter,
        "selected_machine": filters["machine_filter"],
        "selected_customer_name": customer_filter,
    }


@mongo_login_required
def machine_dashboard_project_select(request):
    """Skip project picker; selected customer scopes machine dashboard."""
    plant_code = request.session.get("plant_code", "")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    selected_customer = (request.session.get("selected_customer_name") or "").strip()
    if not selected_customer:
        messages.info(request, "Please select a customer first.")
        return redirect("customer_select")

    return redirect("machine_dashboard")


@mongo_login_required
def machine_dashboard(request):
    """
    Render the machine dashboard HTML page quickly.


    """
    plant_code = request.session.get("plant_code", "")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    project_filter = (request.GET.get("project") or "").strip()
    cell_filter = (request.GET.get("cell") or "").strip()
    if not project_filter and not cell_filter:
        if not (request.session.get("selected_customer_name") or "").strip():
            return redirect("customer_select")

    if project_filter:
        request.session["selected_project"] = project_filter

    filters = _resolve_dashboard_filters(request)
    db = get_db_connection_machine(plant_code)
    ctx = _build_filter_context(db, filters)
    ctx["plant_code"] = plant_code
    ctx["start_date"] = filters["start_date"]
    ctx["end_date"] = filters["end_date"]
    return render(request, "Machinedashboard/machinedashboard.html", ctx)


def _get_dashboard_data(request):
    """
    Resolve filters, compute (or retrieve cached) OEE results, and return
    a context dict with everything the API endpoints need.

    """
    plant_code = request.session.get("plant_code", "")
    if not plant_code:
        return None

    filters = _resolve_dashboard_filters(request)

    if (
        not filters["project_filter"]
        and not filters["cell_filter"]
        and not filters["customer_filter"]
    ):
        return None

    db = get_db_connection_machine(plant_code)
    filter_ctx = _build_filter_context(db, filters)
    filtered_machines = filter_ctx["filtered_machines"]
    trace_collection = "work_order_entry" if plant_code == "034" else "PCB_Trace"
    today = datetime.now().date()
    is_today_filter = filters["start_date_obj"].astimezone(IST).date() == today

    cache_seed = (
        f"{plant_code}|{trace_collection}|{filters['project_filter']}|"
        f"{filters['cell_filter']}|{filters['customer_filter']}|"
        f"{filters['machine_filter']}|"
        f"{filters['start_date']}|{filters['end_date']}|mtlink_db_v13"
    )
    cache_hash = hashlib.md5(
        cache_seed.encode("utf-8"), usedforsecurity=False
    ).hexdigest()
    oee_cache_key = f"machine_dashboard_oee:{cache_hash}"

    oee_results = cache.get(oee_cache_key)
    if oee_results is None:
        try:
            oee_results = calculate_bulk_oee_metrics_day(
                db,
                filtered_machines,
                filters["start_date_obj"],
                filters["end_date_obj"],
                22.5 * 60,
                trace_collection=trace_collection,
                allow_api_fallback=is_today_filter,
                plant_code=plant_code,
            )
            cache_ttl = 10 if is_today_filter else 60
            cache.set(oee_cache_key, oee_results, cache_ttl)
        except Exception as exc:
            log_traceability(
                message=(
                    f"_get_dashboard_data OEE computation failed "
                    f"cache_hash={cache_hash} plant={plant_code}: {exc}"
                ),
                level=2,
                plant_code=plant_code,
            )
            oee_results = []

    # Guarantee every filtered machine appears in results (stub for no-data).
    oee_by_name = {m["machine"]: m for m in oee_results}
    for machine in filtered_machines:
        if machine not in oee_by_name:
            oee_by_name[machine] = {
                "machine": machine,
                "unplanned_downtime": 0,
                "availability": 0,
                "performance": 0,
                "quality": 0,
                "overall_oee": 0,
                "total_count": 0,
                "rejected_count": 0,
                "ideal_runtime": 0,
                "runtime_minutes": 0,
                "downtime_cost": 0,
                "revenue_loss_rejection": 0,
                "cycle_time_minutes": 0,
                "cycle_time_seconds": 0,
                "cycle_time_available": False,
                "data_source": "No Data",
                "has_data": False,
                "has_downtime": False,
                "status": "OFF",
                "stroke_count": 0,
            }
    oee_results = [oee_by_name[m] for m in filtered_machines if m in oee_by_name]

    return {
        "filters": filters,
        "filter_ctx": filter_ctx,
        "oee_results": oee_results,
        "plant_code": plant_code,
        "trace_collection": trace_collection,
        "start_date_obj": filters["start_date_obj"],
        "end_date_obj": filters["end_date_obj"],
        "shift_start": filters["shift_start"],
        "shift_end": filters["shift_end"],
        "start_date": filters["start_date"],
        "filtered_machines": filtered_machines,
        "machine_cell_map": filter_ctx["machine_cell_map"],
        "is_today_filter": is_today_filter,
    }


def _compute_overall_summary(oee_results):
    """Compute the KPI summary dict from per-machine OEE result dicts."""
    overall_summary = None
    if oee_results:
        machines_with_data = [
            m
            for m in oee_results
            if m.get("has_data")
            or m.get("total_count", 0) > 0
            or m.get("runtime_minutes", 0) > 0
        ]

        if machines_with_data:
            total_good = sum(
                max(0, m["total_count"] - m["rejected_count"])
                for m in machines_with_data
            )
            total_parts = sum(m["total_count"] for m in machines_with_data)
            total_runtime = sum(
                max(0, m.get("runtime_minutes", 0)) for m in machines_with_data
            )

            valid_availability_values = [
                m["availability"] for m in machines_with_data if m["availability"] > 0
            ]
            if valid_availability_values:
                overall_availability = round(
                    sum(valid_availability_values) / len(valid_availability_values), 2
                )
            else:
                overall_availability = 0

            overall_quality = (
                round((total_good / total_parts) * 100, 2) if total_parts else 0
            )

            valid_performance_values = [
                m["performance"] for m in machines_with_data if m["performance"] > 0
            ]
            if valid_performance_values:
                overall_performance = round(
                    sum(valid_performance_values) / len(valid_performance_values), 2
                )
            else:
                overall_performance = 0

            overall_availability = _clamp_oee_pct(overall_availability)
            overall_performance = _clamp_oee_pct(overall_performance)
            overall_quality = _clamp_oee_pct(overall_quality)

            overall_oee = round(
                (overall_availability * overall_performance * overall_quality) / 10000,
                2,
            )
        else:
            total_good = 0
            total_parts = 0
            total_runtime = 0
            overall_availability = 0
            overall_performance = 0
            overall_quality = 0
            overall_oee = 0

        overall_summary = {
            "availability": overall_availability,
            "performance": overall_performance,
            "quality": overall_quality,
            "overall_oee": overall_oee,
            "machines_online": len(machines_with_data),
            "machines_total": len(oee_results),
            "online_percentage": (
                round((len(machines_with_data) / len(oee_results)) * 100, 2)
                if oee_results
                else 0
            ),
            "total_parts": total_parts,
            "good_parts": total_good,
            "rejected_parts": total_parts - total_good,
            "total_runtime_hours": round(total_runtime / 60, 2),
        }

    return overall_summary


def _build_chart_data(oee_results):
    """Build OEE bar-chart series (preserves original format)."""
    return [
        {
            "name": m["machine"],
            "y": m["overall_oee"],
            "unplanned_downtime": m["unplanned_downtime"],
            "availability": m["availability"],
            "performance": m["performance"],
            "quality": m["quality"],
            "status": m.get("status", "OFF"),
            "has_data": m["has_data"],
            "total_count": m["total_count"],
            "data_source": m.get("data_source", "No Data"),
        }
        for m in oee_results
    ]


def _build_count_data(oee_results):
    """Build production count pie-chart data (Total / Rejected / Production)."""
    total_count_all = sum(m["total_count"] for m in oee_results)
    rejected_count_all = sum(m["rejected_count"] for m in oee_results)
    production_count_all = total_count_all - rejected_count_all
    return [
        {"name": "Total Count", "y": total_count_all},
        {"name": "Rejected Count", "y": rejected_count_all},
        {"name": "Production Count", "y": production_count_all},
    ]


def _build_runtime_downtime_data(oee_results):
    """Build runtime vs downtime chart data (hours) from OEE results."""
    return [
        {
            "machine": m["machine"],
            "runtime": round(m["runtime_minutes"] / 60, 2),
            "downtime": round(m["unplanned_downtime"] / 60, 2),
            "revenue_loss": m["downtime_cost"],
            "status": m.get("status", "OFF"),
            "has_data": m["has_data"],
            "has_downtime": m.get("has_downtime", False),
        }
        for m in oee_results
    ]


def _build_rejection_data(oee_results):
    """Build rejection loss chart data from OEE results."""
    return [
        {
            "machine": m["machine"],
            "rejected_count": m["rejected_count"],
            "revenue_loss_rejection": m["revenue_loss_rejection"],
            "status": m.get("status", "OFF"),
            "has_data": m["has_data"],
        }
        for m in oee_results
    ]


def _build_downtime_hours_data(oee_results):
    """Build downtime hours chart data from OEE results."""
    return [
        {
            "name": m["machine"],
            "planned": round(m.get("planned_downtime", 0), 2),
            "unplanned": round(m.get("unplanned_downtime", 0), 2),
            "status": m.get("status", "OFF"),
            "has_data": m["has_data"],
            "has_downtime": m.get("has_downtime", False),
        }
        for m in oee_results
    ]


def _build_stroke_data(oee_results):
    """Build stroke count chart data from OEE results."""
    return [
        {"machine": m["machine"], "total_stroke": m.get("stroke_count", 0)}
        for m in oee_results
    ]


def _build_planned_actual_data(db, oee_results, data):
    """Build planned vs actual data — reuses OEE counts, adds plan queries."""
    total_count_by_machine = {
        m["machine"]: m.get("total_count", 0) for m in oee_results
    }
    planned_qty_by_machine = get_cycle_setup_plan_qty_map(
        db,
        data["filtered_machines"],
        data["plant_code"],
    )
    return get_planned_actual_qty_map(
        db,
        data["filtered_machines"],
        data["shift_start"],
        data["shift_end"],
        data["start_date"],
        data["trace_collection"],
        total_count_by_machine=total_count_by_machine,
        plant_code=data["plant_code"],
        planned_qty_by_machine=planned_qty_by_machine,
    )


def _build_unplanned_reasons_data(db, data):
    """Build unplanned downtime reasons via aggregation pipeline."""
    return get_unplanned_downtime_reasons_map(
        db,
        data["filtered_machines"],
        data["shift_start"],
        data["shift_end"],
    )


def _api_json(payload, status=200, request=None):
    """JsonResponse with safe fallback for non-serializable types."""
    try:
        resp = JsonResponse(payload, status=status, json_dumps_params={"default": str})
    except TypeError:
        resp = JsonResponse(payload, status=status)
    return resp


@mongo_login_required
@require_GET
def api_dashboard_kpi(request):
    """KPI summary + per-machine OEE results for the machine cards."""
    data = _get_dashboard_data(request)
    if data is None:
        return _api_json(
            {"error": "No project or cell selected"}, status=400, request=request
        )
    overall_summary = _compute_overall_summary(data["oee_results"])
    return _api_json(
        {"overall_summary": overall_summary, "oee_results": data["oee_results"]}
    )


@mongo_login_required
@require_GET
def api_dashboard_chart_oee(request):
    """OEE bar-chart series + machine/cell map for the dropdown."""
    data = _get_dashboard_data(request)
    if data is None:
        return _api_json(
            {"error": "No project or cell selected"}, status=400, request=request
        )
    return _api_json(
        {
            "chart_data": _build_chart_data(data["oee_results"]),
            "machine_cell_map": data["machine_cell_map"],
        }
    )


@mongo_login_required
@require_GET
def api_dashboard_chart_runtime_downtime(request):
    """Runtime vs downtime chart data."""
    data = _get_dashboard_data(request)
    if data is None:
        return _api_json(
            {"error": "No project or cell selected"}, status=400, request=request
        )
    return _api_json(
        {"runtime_downtime_data": _build_runtime_downtime_data(data["oee_results"])}
    )


@mongo_login_required
@require_GET
def api_dashboard_chart_rejection(request):
    """Rejection loss chart data."""
    data = _get_dashboard_data(request)
    if data is None:
        return _api_json(
            {"error": "No project or cell selected"}, status=400, request=request
        )
    return _api_json(
        {"rejection_loss_data": _build_rejection_data(data["oee_results"])}
    )


@mongo_login_required
@require_GET
def api_dashboard_chart_counts(request):
    """Production count pie-chart data."""
    data = _get_dashboard_data(request)
    if data is None:
        return _api_json(
            {"error": "No project or cell selected"}, status=400, request=request
        )
    return _api_json({"count_data": _build_count_data(data["oee_results"])})


@mongo_login_required
@require_GET
def api_dashboard_chart_downtime_hours(request):
    """Downtime hours chart data."""
    data = _get_dashboard_data(request)
    if data is None:
        return _api_json(
            {"error": "No project or cell selected"}, status=400, request=request
        )
    return _api_json(
        {"downtime_hours_data": _build_downtime_hours_data(data["oee_results"])}
    )


@mongo_login_required
@require_GET
def api_dashboard_stroke(request):
    """Stroke count chart data."""
    data = _get_dashboard_data(request)
    if data is None:
        return _api_json(
            {"error": "No project or cell selected"}, status=400, request=request
        )
    return _api_json({"stroke_data": _build_stroke_data(data["oee_results"])})


@mongo_login_required
@require_GET
def api_dashboard_planned_actual(request):
    """Planned vs actual quantity chart data."""
    data = _get_dashboard_data(request)
    if data is None:
        return _api_json(
            {"error": "No project or cell selected"}, status=400, request=request
        )
    db = get_db_connection_machine(data["plant_code"])
    planned_actual = _build_planned_actual_data(db, data["oee_results"], data)
    return _api_json({"planned_actual_data": planned_actual})


@mongo_login_required
@require_GET
def api_dashboard_unplanned_reasons(request):
    """Unplanned downtime reasons pie-chart data."""
    data = _get_dashboard_data(request)
    if data is None:
        return _api_json(
            {"error": "No project or cell selected"}, status=400, request=request
        )
    db = get_db_connection_machine(data["plant_code"])
    unplanned_reasons = _build_unplanned_reasons_data(db, data)
    return _api_json({"unplanned_reasons_data": unplanned_reasons})


def _safe_int_qty(value, default=0):
    if value is None:
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _norm_machine_key(name):
    return (name or "").strip().upper()


def _normalize_machine_code(value):
    """KM-TU-12 / km tu 12 / KM_TU_12 -> KMTU12"""
    text = str(value or "").strip().upper()
    return re.sub(r"[^A-Z0-9]", "", text)


def _machine_match_keys(value):
    base = _normalize_machine_code(value)
    keys = set()
    if not base:
        return keys
    keys.add(base)
    if base.startswith("KM") and len(base) > 4:
        keys.add(base[2:])
    return keys


def build_machine_alias_map(db, machines):
    """
    Map machine_name / machine_id / cell_id variants to canonical machine_name.
    """
    machines = [m for m in (machines or []) if m]
    alias = {}
    for m in machines:
        for key in _machine_match_keys(m):
            alias[key] = m
        alias[_norm_machine_key(m)] = m
    if not machines:
        return alias
    try:
        for doc in db["PMS_machine_info"].find(
            {"machine_name": {"$in": machines}},
            {"machine_name": 1, "machine_id": 1, "cell_id": 1},
        ):
            canonical = doc.get("machine_name")
            if not canonical:
                continue
            for field in ("machine_name", "machine_id", "cell_id"):
                val = doc.get(field)
                if val:
                    for key in _machine_match_keys(val):
                        alias[key] = canonical
                    alias[_norm_machine_key(val)] = canonical
    except Exception:
        log_traceability(f"Error building machine alias map: {traceback.format_exc()}")
    return alias


def _resolve_canonical_machine(alias_map, raw_id, machines):
    if not raw_id:
        return None
    if raw_id in machines:
        return raw_id
    for key in _machine_match_keys(raw_id):
        if key in alias_map:
            return alias_map[key]
    return alias_map.get(_norm_machine_key(raw_id))


def _row_planned_for_date(row, target_day, target_month_title):
    date_values = row.get("Date_Values", {}) or {}
    dates_list = row.get("Dates", []) or []
    if str(target_day) in date_values or target_day in date_values:
        return True
    if f"{target_day:02d}-{target_month_title}" in date_values:
        return True
    for date_item in dates_list:
        date_str = str(date_item).strip()
        if str(target_day) == date_str.split("-")[0]:
            return True
    return False


def _plan_date_candidates(plan_date_str):
    candidates = [plan_date_str]
    try:
        y, m, d = [int(x) for x in plan_date_str.split("-")]
        candidates.append(date(y, m, d))
        candidates.append(datetime(y, m, d, tzinfo=ZoneInfo("Asia/Kolkata")))
        candidates.append(datetime(y, m, d))
    except (ValueError, TypeError):
        log_traceability(
            f"Error getting plan date candidates: {traceback.format_exc()}"
        )
    return candidates


def get_monthly_planned_qty_map(
    db, machines, plan_date_str, alias_map=None, plan_doc_cache=None
):
    """
    Planned qty per machine from uploaded PMS_timing_sprocket_planning (monthly sheet).
    """
    machines = [m for m in (machines or []) if m]
    out = {m: 0 for m in machines}
    if not machines:
        return out

    try:
        plan_date = datetime.strptime(plan_date_str, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return out

    target_day = plan_date.day
    month_title = plan_date.strftime("%b").title()
    cache_key = (plan_date.year, month_title.upper())
    if alias_map is None:
        alias_map = build_machine_alias_map(db, machines)
    aggregated = {}

    try:
        if plan_doc_cache is not None and cache_key in plan_doc_cache:
            plan = plan_doc_cache[cache_key]
        else:
            plan = db["PMS_timing_sprocket_planning"].find_one(
                {
                    "$or": [
                        {
                            "planning_month": month_title.upper(),
                            "planning_year": plan_date.year,
                        },
                        {
                            "planning_month": plan_date.strftime("%B").upper(),
                            "planning_year": plan_date.year,
                        },
                    ]
                },
                {"data": 1, "_id": 0},
                sort=[("uploaded_at", -1)],
            )
            if plan_doc_cache is not None:
                plan_doc_cache[cache_key] = plan
        if not plan:
            return out

        for row in plan.get("data", []):
            if not _row_planned_for_date(row, target_day, month_title):
                continue
            mn = (
                row.get("Machine_Number")
                or row.get("Machine_ID")
                or row.get("Customer")
                or row.get("machine")
            )
            canonical = _resolve_canonical_machine(alias_map, mn, machines)
            if not canonical:
                continue
            row_qty = _safe_int_qty(
                row.get("Output_Per_Day") or row.get("planned_qty_per_day"), 0
            )
            if not row_qty:
                row_qty = _safe_int_qty(
                    row.get("Schedule_Qty")
                    or row.get("Scheduled_Qty")
                    or row.get("Total_Qty")
                    or row.get("total_planned_qty"),
                    0,
                )
            aggregated[canonical] = aggregated.get(canonical, 0) + row_qty
    except Exception:
        log_traceability(
            f"Error getting monthly planned qty map: {traceback.format_exc()}"
        )

    for machine, qty in aggregated.items():
        out[machine] = qty
    return out


def get_trace_planned_qty_map(
    db, machines, shift_start_utc, shift_end_utc, trace_collection
):
    """Max planned/work-order qty per machine from trace in the window."""
    machines = [m for m in (machines or []) if m]
    out = {m: 0 for m in machines}
    if not machines:
        return out

    alias_map = build_machine_alias_map(db, machines)
    try:
        pipeline = [
            {
                "$match": {
                    "timestamp": {"$gte": shift_start_utc, "$lt": shift_end_utc},
                    "flag": 0,
                }
            },
            {
                "$group": {
                    "_id": {"$ifNull": ["$machine_name", "$machine_id"]},
                    "planned_qty": {
                        "$max": {
                            "$ifNull": [
                                "$planned_qty",
                                {"$ifNull": ["$work_order_qty", 0]},
                            ]
                        }
                    },
                }
            },
        ]
        for doc in db[trace_collection].aggregate(pipeline):
            canonical = _resolve_canonical_machine(alias_map, doc.get("_id"), machines)
            if not canonical:
                continue
            qty = _safe_int_qty(doc.get("planned_qty"), 0)
            if qty > out[canonical]:
                out[canonical] = qty
    except Exception:
        log_traceability(
            f"Error getting trace planned qty map: {traceback.format_exc()}"
        )
    return out


def get_daily_planned_qty_map(
    db,
    machines,
    plan_date_str,
    plant_code=None,
    alias_map=None,
    plan_doc_cache=None,
):
    """
    Per-machine planned qty for a business date:
    PMS_daily_planning, then monthly timing sheet fallback.
    """
    machines = [m for m in (machines or []) if m]
    out = {m: 0 for m in machines}
    if not machines:
        return out

    if alias_map is None:
        alias_map = build_machine_alias_map(db, machines)
    aggregated = {}

    date_clause = {"plan_date": {"$in": _plan_date_candidates(plan_date_str)}}

    try:
        projection = {
            "_id": 0,
            "machine": 1,
            "machine_name": 1,
            "machine_id": 1,
            "output_per_day": 1,
            "schedule_qty": 1,
            "total_qty": 1,
        }
        for doc in db["PMS_daily_planning"].find(date_clause, projection):
            mn = doc.get("machine") or doc.get("machine_name") or doc.get("machine_id")
            canonical = _resolve_canonical_machine(alias_map, mn, machines)
            if not canonical:
                continue
            row_qty = _safe_int_qty(doc.get("output_per_day"), 0)
            if not row_qty:
                row_qty = _safe_int_qty(
                    doc.get("schedule_qty") or doc.get("total_qty"), 0
                )
            aggregated[canonical] = aggregated.get(canonical, 0) + row_qty
    except Exception:
        log_traceability(
            f"Error getting daily planned qty map: {traceback.format_exc()}"
        )

    monthly = get_monthly_planned_qty_map(
        db,
        machines,
        plan_date_str,
        alias_map=alias_map,
        plan_doc_cache=plan_doc_cache,
    )
    for machine in machines:
        daily_qty = aggregated.get(machine, 0)
        monthly_qty = monthly.get(machine, 0)
        out[machine] = daily_qty if daily_qty > 0 else monthly_qty

    return out


def get_planned_actual_qty_map(
    db,
    machines,
    shift_start_utc,
    shift_end_utc,
    plan_date_str,
    trace_collection,
    total_count_by_machine=None,
    plant_code=None,
    daily_planned_map=None,
    planned_qty_by_machine=None,
):
    """
    Per-machine planned vs actual qty — same logic as machine dashboard
    "Planned vs Actual (QTY)" chart.

    - Planned: explicit capacity map when supplied; otherwise legacy plan data.
    - Actual: OEE total_count (MBD/trace/API) when provided; else WIP-style trace
      sum (one work_order_count per work order, then summed per machine).
    """
    machines = [m for m in (machines or []) if m]
    total_count_by_machine = total_count_by_machine or {}
    out = {m: {"planned": 0, "actual": 0} for m in machines}
    if not machines:
        return out

    trace_planned_map = {}
    if planned_qty_by_machine is None:
        if daily_planned_map is None:
            daily_planned_map = get_daily_planned_qty_map(
                db, machines, plan_date_str, plant_code=plant_code
            )
        trace_planned_map = get_trace_planned_qty_map(
            db, machines, shift_start_utc, shift_end_utc, trace_collection
        )

    alias_map = build_machine_alias_map(db, machines)
    actual_map = {}
    try:
        # One count per work order (same as WIP dashboard) — not sum of every trace row
        actual_pipeline = [
            {
                "$match": {
                    "timestamp": {"$gte": shift_start_utc, "$lt": shift_end_utc},
                    "flag": {"$in": [0, 1]},
                }
            },
            {
                "$group": {
                    "_id": {
                        "machine": {"$ifNull": ["$machine_name", "$machine_id"]},
                        "work_order": "$work_order",
                    },
                    "work_order_count": {"$first": "$work_order_count"},
                }
            },
            {
                "$group": {
                    "_id": "$_id.machine",
                    "actual_qty": {"$sum": "$work_order_count"},
                }
            },
        ]
        for doc in db[trace_collection].aggregate(actual_pipeline):
            canonical = _resolve_canonical_machine(alias_map, doc.get("_id"), machines)
            if canonical:
                actual_map[canonical] = actual_map.get(canonical, 0) + (
                    doc.get("actual_qty", 0) or 0
                )
    except Exception:
        log_traceability(f"Error getting actual qty map: {traceback.format_exc()}")

    for machine in machines:
        if planned_qty_by_machine is None:
            planned_qty = _safe_int_qty(daily_planned_map.get(machine, 0), 0)
            if planned_qty <= 0:
                planned_qty = _safe_int_qty(trace_planned_map.get(machine, 0), 0)
        else:
            planned_qty = _safe_int_qty(planned_qty_by_machine.get(machine, 0), 0)
        # Prefer OEE part count (machine dashboard); trace is fallback only
        actual_qty = _safe_int_qty(total_count_by_machine.get(machine, 0), 0)
        if actual_qty <= 0:
            actual_qty = _safe_int_qty(actual_map.get(machine, 0), 0)
        if planned_qty <= 0 and actual_qty > 0 and planned_qty_by_machine is None:
            planned_qty = actual_qty
        out[machine] = {"planned": planned_qty, "actual": actual_qty}
    return [
        {"machine": m, "planned": v["planned"], "actual": v["actual"]}
        for m, v in out.items()
    ]
