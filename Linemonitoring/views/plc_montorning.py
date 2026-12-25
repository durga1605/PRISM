import copy
import hashlib
import json
import logging
import math
import re
import subprocess
import sys
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from time import perf_counter, sleep

from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.customer_selection import get_selected_customer_for_user
from core.mbd_cycle_utils import parse_hhmmss_to_seconds
from core.mongo_connection import get_db_connection_machine
from core.utility.machine_plan import (
    BREAK_SECONDS_PER_SHIFT,
    get_cycle_setup_plan_cache_version,
    get_cycle_setup_plan_qty_map,
)
from core.utility.shift_utils import (
    ShiftConfigurationError,
    plc_dashboard_shift_cache_key,
)
from core.views.machinedashboard import (
    _compute_overall_summary,
    calculate_bulk_oee_metrics_day,
)
from core.views.mainviews import mongo_login_required
from Linemonitoring.plc_dashboard import sections as plc_dashboard_sections
from Linemonitoring.plc_dashboard.sections import PayloadLockTimeout
from Linemonitoring.views.line_monitoring import (
    PLANT_TIMEZONE,
    _configured_working_shifts,
    _parse_source_datetime,
    _plant_code_or_signin,
    _safe_int,
    _shift_window_bounds,
    _snapshot_document_datetime,
    _snapshot_machine_name,
    _validated_production_date,
)

logger = logging.getLogger(__name__)

PLC_COMMUNICATION_TIMEOUT_SECONDS = 45
COBO_MASTER_COLLECTION = "PMS_cobo_master"

PLC_PAYLOAD_CACHE_VERSION = "v31"
PLC_PAYLOAD_LIVE_TTL_SECONDS = 15
PLC_PAYLOAD_HISTORICAL_TTL_SECONDS = 300
PLC_PAYLOAD_LOCK_TIMEOUT_SECONDS = 45
PLC_PAYLOAD_WAIT_TIMEOUT_SECONDS = 25

from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def _to_ist_string(value):
    """
    Convert datetime to IST formatted string.
    Assumes naive datetime values are already IST.
    """
    if value.tzinfo is None:
        value = value.replace(tzinfo=IST)
    else:
        value = value.astimezone(IST)

    return value.strftime("%Y-%m-%d %H:%M:%S")


def _get_machine_data_part_counts(db, selected_windows, machine_names=None):
    """
    Optimized production count aggregation.

    Logic:
    1. Match all selected shift windows in one MongoDB query.
    2. Find latest total_part_count per machine per window.
    3. Sum the latest counts across selected windows.
    4. Ignore missing or invalid counts.
    """

    if not selected_windows:
        return {}

    collection = db["machine_data"]

    # Build valid shift windows
    valid_windows = []

    for window in selected_windows:

        if not isinstance(window, dict):
            continue

        start = window.get("start")
        end = window.get("end")

        if start is None or end is None:
            continue

        start_str = _to_ist_string(start)
        end_str = _to_ist_string(end)

        if start_str >= end_str:
            continue

        valid_windows.append(
            {
                "start": start_str,
                "end": end_str,
            }
        )

    if not valid_windows:
        return {}

    # Match all windows in one query
    window_conditions = [
        {
            "cycle_stop": {
                "$gte": window["start"],
                "$lt": window["end"],
            }
        }
        for window in valid_windows
    ]

    # Assign each matching document to its shift window
    window_branches = [
        {
            "case": {
                "$and": [
                    {
                        "$gte": [
                            "$cycle_stop",
                            window["start"],
                        ]
                    },
                    {
                        "$lt": [
                            "$cycle_stop",
                            window["end"],
                        ]
                    },
                ]
            },
            "then": index,
        }
        for index, window in enumerate(valid_windows)
    ]

    match_conditions = [
        {"$or": window_conditions},
        {
            "machine_name": {
                "$type": "string",
                "$nin": ["", None],
            }
        },
        {"cycle_stop": {"$type": "string"}},
    ]
    machine_names = sorted(
        {str(name).strip() for name in (machine_names or []) if str(name).strip()},
        key=str.casefold,
    )
    if machine_names:
        match_conditions.append(
            {
                "$or": [
                    {
                        "machine_name": {
                            "$regex": f"^{re.escape(name)}$",
                            "$options": "i",
                        }
                    }
                    for name in machine_names
                ]
            }
        )

    pipeline = [
        {"$match": {"$and": match_conditions}},
        {
            "$project": {
                "machine_name": 1,
                "cycle_stop": 1,
                "timestamp": 1,
                "total_part_count": 1,
            }
        },
        {
            "$addFields": {
                "machine_normalized": {
                    "$toLower": {
                        "$trim": {
                            "input": "$machine_name",
                        }
                    }
                },
                "window_index": {
                    "$switch": {
                        "branches": window_branches,
                        "default": -1,
                    }
                },
            }
        },
        {
            "$sort": {
                "cycle_stop": -1,
                "timestamp": -1,
            }
        },
        {
            "$group": {
                "_id": {
                    "machine": "$machine_normalized",
                    "window": "$window_index",
                },
                "count": {
                    "$first": "$total_part_count",
                },
            }
        },
        {
            "$project": {
                "_id": 0,
                "machine": "$_id.machine",
                "count": 1,
            }
        },
    ]

    counts = {}

    for row in collection.aggregate(
        pipeline,
        allowDiskUse=True,
    ):

        machine = row.get("machine")

        if not machine:
            continue

        raw_count = row.get("count")

        if raw_count is None or isinstance(raw_count, bool):
            continue

        try:
            count = int(float(raw_count))
        except (TypeError, ValueError, OverflowError):
            continue

        counts[machine] = counts.get(machine, 0) + count

    logger.info(
        "PLC machine_data optimized counts | windows=%s machines=%s",
        len(valid_windows),
        len(counts),
    )

    return counts


def _plc_hour_bucket_edges(start, end):
    """Build hourly edges anchored to configured shift boundaries."""
    edges = [start]
    next_hour = start.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    while next_hour < end:
        edges.append(next_hour)
        next_hour += timedelta(hours=1)
    edges.append(end)
    return edges


def _plc_plant_datetime(value):
    """Normalize a PLC timestamp to the plant timezone."""
    if value.tzinfo is None:
        return value.replace(tzinfo=PLANT_TIMEZONE)
    return value.astimezone(PLANT_TIMEZONE)


def _plc_current_shift(shifts, now=None):
    """Resolve the current configured shift and its business date."""
    now = now or datetime.now(PLANT_TIMEZONE)
    for business_day in (now.date(), now.date() - timedelta(days=1)):
        day_text = business_day.strftime("%Y-%m-%d")
        for index, shift in enumerate(shifts, start=1):
            shift_id = shift.get("display_order", index)
            start, end = _shift_window_bounds(str(shift_id), day_text, shifts)
            start = start.replace(tzinfo=PLANT_TIMEZONE)
            end = end.replace(tzinfo=PLANT_TIMEZONE)
            if start <= now < end:
                shift_name = str(shift.get("name") or f"Shift {shift_id}")
                return {
                    "value": str(shift_id),
                    "name": shift_name,
                    "label": (
                        f'{shift_name} ({shift["start_time"]}–{shift["end_time"]})'
                    ),
                    "business_date": day_text,
                }
    return None


def _plc_add_hourly_production(hourly_counts, machine_rows, business_windows):
    """Accumulate deltas with O(log d) window lookup per row (d = selected days)."""
    previous_counts = {}
    window_ends = []
    bucket_offsets = []
    bucket_offset = 0
    if business_windows:
        for window in business_windows:
            window_ends.append(window["chart_end"])
            bucket_offsets.append(bucket_offset)
            bucket_offset += len(window["bucket_edges"]) - 1

    for index in range(len(hourly_counts)):
        if hourly_counts[index] is None:
            hourly_counts[index] = 0

    for timestamp, machine_name, metrics, _ in machine_rows:
        if metrics.get("production_count") is None:
            continue
        machine_key = machine_name.casefold()
        current_count = _safe_int(metrics.get("production_count"))
        if business_windows:
            window_index = bisect_right(window_ends, timestamp)
            if window_index < len(business_windows):
                window = business_windows[window_index]
                if window["chart_start"] <= timestamp < window["chart_end"]:
                    bucket_index = (
                        bucket_offsets[window_index]
                        + bisect_right(window["bucket_edges"], timestamp)
                        - 1
                    )
                    if 0 <= bucket_index < len(hourly_counts):
                        previous_key = (window_index, machine_key)
                        previous_count = previous_counts.get(previous_key)
                        previous_counts[previous_key] = current_count
                        if previous_count is None:
                            count_delta = current_count
                        elif current_count < previous_count:
                            count_delta = current_count
                        else:
                            count_delta = current_count - previous_count
                        if count_delta > 0:
                            hourly_counts[bucket_index] += count_delta
        else:
            previous_key = machine_key
            previous_count = previous_counts.get(previous_key)
            previous_counts[previous_key] = current_count
            if previous_count is None:
                count_delta = current_count
            elif current_count < previous_count:
                count_delta = current_count
            else:
                count_delta = current_count - previous_count
            if count_delta > 0:
                hourly_counts[timestamp.hour] += count_delta


def _plc_production_total(machine_rows, business_windows):
    """Sum latest counters with O(log d) window lookup per row (d = selected days)."""
    latest_by_window_machine = {}
    window_ends = (
        [window["full_end"] for window in business_windows] if business_windows else []
    )

    for timestamp, machine_name, metrics, _ in machine_rows:
        value = metrics.get("production_count")
        if value is None:
            continue
        if business_windows:
            window_index = bisect_right(window_ends, timestamp)
            if window_index >= len(business_windows):
                continue
            window = business_windows[window_index]
            if not window["full_start"] <= timestamp < window["full_end"]:
                continue
        else:
            window_index = timestamp.date()
        key = (window_index, machine_name.casefold())
        previous = latest_by_window_machine.get(key)
        if previous is None or timestamp > previous[0]:
            latest_by_window_machine[key] = (timestamp, _safe_int(value))
    values = [entry[1] for entry in latest_by_window_machine.values()]
    return sum(values) if values else None


def _plc_opc_member_metrics(document, machine_name):
    """Return only the selected CNC member's readable metrics from an OPC group."""
    data = document.get("data") if isinstance(document, dict) else None
    data = data if isinstance(data, dict) else {}
    status = data.get("CNC STATUS SINGAL") or {}
    running = data.get("MACHINE RUNNING TIME") or {}
    loading = data.get("Cobot - Loading and unloading Time") or {}
    running_value = _plc_nested_value(running, f"{machine_name} - RUNNING TIMER")
    loading_value = _plc_nested_value(loading, f"{machine_name} - Machine")
    idle_by_machine = document.get("idle_by_machine") or {}
    idle_time_seconds = idle_by_machine.get(machine_name.casefold())
    return {
        "machine_name": machine_name,
        "production_count": None,
        "run_time_seconds": _plc_timer_seconds(running_value),
        "idle_time_seconds": (
            round(float(idle_time_seconds), 2)
            if idle_time_seconds is not None
            else None
        ),
        "cycle_time_seconds": None,
        "cnc_busy": _plc_nested_signal(
            _plc_nested_value(status, f"{machine_name} - BUSY")
        ),
        "cnc_error": _plc_nested_signal(
            _plc_nested_value(status, f"{machine_name} - ERROR")
        ),
        "cnc_stop": _plc_nested_signal(
            _plc_nested_value(status, f"{machine_name} - ESTOP")
        ),
        "cnc_job_complete": _plc_nested_signal(
            _plc_nested_value(status, f"{machine_name} - JOB COMPLETED")
        ),
        "running_timer": running_value,
        "loading_unloading_duration": loading_value,
        "loading_unloading_seconds": _plc_timer_seconds(loading_value),
    }


def _plc_calculate_cobot_idle_seconds(
    timed_documents,
    selected_machine,
    opc_cache=None,
    timeout_seconds=PLC_COMMUNICATION_TIMEOUT_SECONDS,
):
    """Accumulate Cobot idle intervals from PLC signal transitions."""

    idle_by_machine = {}
    target_members = None
    if selected_machine != "__all__":
        target_members = {str(selected_machine).strip().casefold()}

    samples_by_member = {}
    members_with_reliable_interval = set()

    for timestamp, document in timed_documents:
        raw_document = document.get("_nested_plc") or document
        raw_name = str(raw_document.get("machine_name") or "").strip()
        data = raw_document.get("data") or {}
        cobot_signals = data.get("COBOT READY / ERROR SIGNAL") or {}
        auto = _plc_nested_signal(
            _plc_nested_value(cobot_signals, "COBOT IN AUTO MODE")
        )
        error = _plc_nested_signal(
            _plc_nested_value(cobot_signals, "COBOT IN ERROR MODE")
        )
        status = data.get("CNC STATUS SINGAL") or {}

        if raw_name.upper().startswith("OPC-"):
            members = _plc_opc_members_from_status(status, opc_cache)
            if not members:
                members = _plc_opc_group_members(raw_name)
        else:
            members = [
                str(name).strip()
                for name in (document.get("machines") or {}).keys()
                if str(name).strip()
            ]

        for member in members:
            member_key = member.casefold()
            if target_members is not None and (
                member_key not in target_members
                and raw_name.casefold() not in target_members
            ):
                continue

            busy = (
                _plc_group_signal(status, [member], "BUSY")
                if raw_name.upper().startswith("OPC-")
                else _plc_nested_signal(_plc_nested_value(status, f"{member} - BUSY"))
            )
            source_times = []
            readings = []
            for section, key in (
                (cobot_signals, "COBOT IN AUTO MODE"),
                (cobot_signals, "COBOT IN ERROR MODE"),
                (status, f"{member} - BUSY"),
            ):
                if isinstance(section, dict):
                    expected = _plc_normalized_key(key)
                    readings.append(
                        next(
                            (
                                value
                                for name, value in section.items()
                                if _plc_normalized_key(name) == expected
                            ),
                            None,
                        )
                    )
            for reading in readings:
                if not isinstance(reading, dict):
                    continue
                parsed = _parse_source_datetime(
                    reading.get("source_timestamp_ist")
                    or reading.get("source_timestamp")
                )
                if parsed:
                    source_times.append(parsed)
            sample_timestamp = max(source_times) if source_times else timestamp
            samples_by_member.setdefault(member_key, []).append(
                (sample_timestamp, auto, error, busy)
            )

    for member_key, samples in samples_by_member.items():
        samples.sort(key=lambda item: item[0])
        for index in range(len(samples) - 1):
            timestamp, auto, error, busy = samples[index]
            next_timestamp = samples[index + 1][0]
            interval = (next_timestamp - timestamp).total_seconds()
            if interval <= 0 or interval > timeout_seconds:
                continue
            members_with_reliable_interval.add(member_key)
            idle_by_machine.setdefault(member_key, 0.0)
            if auto is True and error is False and busy is False:
                idle_by_machine[member_key] = (
                    idle_by_machine.get(member_key, 0.0) + interval
                )

    for _, document in timed_documents:
        document["idle_by_machine"] = {
            member_key: round(idle_by_machine.get(member_key, 0.0), 2)
            for member_key in idle_by_machine
            if member_key in members_with_reliable_interval
        }
        machines = document.get("machines") or {}
        for machine_key, metrics in machines.items():
            if not isinstance(metrics, dict):
                continue
            member_key = str(machine_key).strip().casefold()
            if member_key in members_with_reliable_interval:
                metrics["idle_time_seconds"] = round(
                    idle_by_machine.get(member_key, 0.0),
                    2,
                )

    return idle_by_machine


def _plc_machine_rows(timed_documents, selected_machine, opc_cache=None):
    """Return one or all machines' valid snapshot rows in timestamp order."""
    rows = []
    for timestamp, document in timed_documents:
        nested_document = document.get("_nested_plc") or document
        nested_name = str(nested_document.get("machine_name") or "").strip()
        if selected_machine != "__all__" and nested_name.upper().startswith("OPC-"):
            if selected_machine.casefold() != nested_name.casefold():
                status = (nested_document.get("data") or {}).get(
                    "CNC STATUS SINGAL"
                ) or {}
                members = _plc_opc_members_from_status(status, opc_cache)
                if any(
                    member.casefold() == selected_machine.casefold()
                    for member in members
                ):
                    rows.append(
                        (
                            timestamp,
                            selected_machine,
                            _plc_opc_member_metrics(nested_document, selected_machine),
                            document,
                        )
                    )
                continue
            # The OPC group itself was selected: fall through so its single
            # group entry in document["machines"] contributes exactly one row.
        for machine_key, metrics in document["machines"].items():
            if not isinstance(metrics, dict):
                continue
            machine_name = _snapshot_machine_name(machine_key, metrics)
            if (
                selected_machine != "__all__"
                and machine_name.casefold() != selected_machine.casefold()
            ):
                continue
            rows.append((timestamp, machine_name, metrics, document))
    return rows


def _plc_machine_history(machine_rows):
    """Build de-duplicated cycle trend and latest snapshot per machine."""
    cycle_trend = []
    seen_cycle_keys = set()
    latest_by_machine = {}
    for timestamp, machine_name, metrics, document in machine_rows:
        machine_key = machine_name.casefold()
        latest_by_machine[machine_key] = (timestamp, machine_name, metrics, document)

        cycle_time = _snapshot_number(metrics.get("cycle_time_seconds"))
        if cycle_time <= 0:
            continue
        cycle_stop = str(metrics.get("cycle_stop_time_ist") or "").strip()
        cycle_key = (
            (machine_key, "stop", cycle_stop)
            if cycle_stop
            else (machine_key, "time", timestamp)
        )
        if cycle_key in seen_cycle_keys:
            continue
        seen_cycle_keys.add(cycle_key)
        cycle_trend.append(
            {
                "timestamp": timestamp.isoformat(),
                "cycle_time_seconds": cycle_time,
            }
        )
    return cycle_trend, latest_by_machine


import re


def _plc_opc_group_members(machine_name):
    """Extract individual CNC members from an OPC group name."""
    machine_name = str(machine_name or "").strip()

    if not machine_name.upper().startswith("OPC-"):
        return []

    group_name = machine_name[4:]
    return re.findall(r"[A-Za-z]+-[A-Za-z]+-\d+", group_name)


import re

_opc_members_cache: dict = {}


def _plc_opc_members_from_status(status, _cache=None):
    """Return CNC member names represented by an OPC group status dictionary."""
    if _cache is not None:
        status_id = id(status)
        cached = _cache.get(status_id)
        if cached is not None:
            return cached
    members = set()
    if not isinstance(status, dict):
        return []
    for key in status:
        match = re.match(
            r"^(.+?)\s*-\s*(?:BUSY|ERROR|ESTOP|JOB COMPLETED)$", str(key), re.I
        )
        if match:
            members.add(match.group(1).strip())
    result = sorted(members, key=str.casefold)
    if _cache is not None:
        _cache[id(status)] = result
    return result


def _plc_group_signal(status, members, signal):
    """Aggregate member signals: true if any true; false only if all known false."""
    values = [
        _plc_nested_signal(_plc_nested_value(status, f"{member} - {signal}"))
        for member in members
    ]
    if any(value is True for value in values):
        return True
    if values and all(value is False for value in values):
        return False
    return None


def _plc_group_timer(section, members, suffix):
    """Sum timer seconds for group members; return None if none are readable."""
    values = []
    for member in members:
        raw = _plc_nested_value(section, f"{member} - {suffix}")
        seconds = _plc_timer_seconds(raw)
        if seconds is not None:
            values.append(seconds)
    return sum(values) if values else None


def _plc_int_value(section, key):
    """Return a non-negative PLC counter as ``int``, or ``None`` when unavailable."""
    number = _plc_display_number(_plc_nested_value(section, key))
    return int(number) if number is not None else None


def _plc_cycle_time_seconds(document):
    """Latest valid CYCLE TIME value from one PLC snapshot document.

    Reads ``data["Cobot - Loading and unloading Time"]["CYCLE TIME"]`` and
    returns its ``value`` when the wrapped reading is Good.  Missing,
    non-finite or non-positive readings yield ``None`` (never zero).
    """
    if not isinstance(document, dict):
        return None
    data = document.get("data") if isinstance(document.get("data"), dict) else {}
    loading = data.get("Cobot - Loading and unloading Time") or {}
    value = _plc_display_number(_plc_nested_value(loading, "CYCLE TIME"))
    return value if value is not None and value > 0 else None


def _plc_shift_cycle_runtime_seconds(machine_rows, windows, shift_letter):
    """Count cycle time only for output increments inside selected shift windows."""
    if not windows:
        return None

    total_seconds = 0.0
    has_cycle_data = False

    for window in windows:
        window_shift_letter = (
            str(window.get("shift_letter") or shift_letter or "").strip().upper()
        )
        if window_shift_letter not in ("A", "B", "C"):
            continue
        samples_by_machine = {}
        counter_key = f"SHIFT - {window_shift_letter} - TOTAL OUTPUT QTY"

        for timestamp, machine_name, _, document in machine_rows:
            raw_document = document.get("_nested_plc") or document
            data = raw_document.get("data") or {}
            counters = data.get("CURRENT DAY SHIFT COUNTERS") or {}
            output_count = _plc_int_value(counters, counter_key)
            if output_count is None or timestamp >= window["end"]:
                continue
            samples_by_machine.setdefault(machine_name.casefold(), []).append(
                (
                    timestamp,
                    output_count,
                    _plc_cycle_time_seconds(raw_document),
                    timestamp >= window["start"],
                )
            )

        for samples in samples_by_machine.values():
            samples.sort(key=lambda item: item[0])
            previous_count = None
            for timestamp, output_count, cycle_seconds, in_window in samples:
                if not in_window:
                    previous_count = output_count
                    continue
                if previous_count is None:
                    previous_count = 0
                output_delta = (
                    output_count - previous_count
                    if output_count >= previous_count
                    else output_count
                )
                previous_count = output_count
                if output_delta and cycle_seconds is not None:
                    total_seconds += output_delta * cycle_seconds
                    has_cycle_data = True

    return total_seconds if has_cycle_data else None


def _plc_available_shift_seconds(windows, period, now=None):
    """Return net shift time; live periods stop at now instead of shift end."""
    now = now or datetime.now(PLANT_TIMEZONE)
    available_seconds = 0
    for window in windows:
        start = window["start"]
        end = window["end"]
        if period == "current":
            end = min(end, now)
        elapsed_seconds = max(0, int((end - start).total_seconds()))
        available_seconds += max(
            0,
            elapsed_seconds - min(BREAK_SECONDS_PER_SHIFT, elapsed_seconds),
        )
    return available_seconds


def _plc_document_group_name(document):
    """Group identity for a snapshot document: OPC group or standalone name."""
    raw = (
        (document.get("_nested_plc") or document) if isinstance(document, dict) else {}
    )
    name = str(raw.get("machine_name") or "").strip()
    if name:
        return name
    machines = raw.get("machines") if isinstance(raw, dict) else None
    if isinstance(machines, dict) and machines:
        return str(next(iter(machines))).strip()
    return ""


def _plc_document_matches_machines(document, machine_names, member_cache=None):
    """Check whether snapshot represents any machine in selected cell scope."""
    wanted = {
        str(name).strip().casefold()
        for name in (machine_names or [])
        if str(name).strip()
    }
    if not wanted or not isinstance(document, dict):
        return False
    raw = document.get("_nested_plc") or document
    raw_name = str(raw.get("machine_name") or "").strip()
    if raw_name.upper().startswith("OPC-"):
        status = (raw.get("data") or {}).get("CNC STATUS SINGAL") or {}
        members = _plc_opc_members_from_status(status, member_cache)
        if not members:
            members = _plc_opc_group_members(raw_name)
    else:
        members = _plc_nested_machine_names(raw)
        if raw_name:
            members.append(raw_name)
    return any(str(name).strip().casefold() in wanted for name in members)


def _plc_latest_by_group(timed_documents):
    """Latest snapshot per document group, keyed by case-folded group name."""
    latest = {}
    for timestamp, document in timed_documents:
        name = _plc_document_group_name(document)
        if not name:
            continue
        latest[name.casefold()] = (timestamp, document, name)
    return latest


def _plc_sum_values(values):
    """Sum present values; ``None`` when every value is missing."""
    present = [value for value in values if value is not None]
    return sum(present) if present else None


def _plc_group_counter_values(document):
    """Tray/output counter values from one group's latest snapshot."""
    data = document.get("data") if isinstance(document.get("data"), dict) else {}
    current = data.get("CURRENT DAY SHIFT COUNTERS") or {}
    previous = data.get("PRIVOUS DAY SHIFT COUNTERS") or {}

    def per_shift(section, suffix):
        return {
            letter: _plc_int_value(section, f"SHIFT - {letter} - {suffix}")
            for letter in ("A", "B", "C")
        }

    def day_total(section, suffix, values):
        combined = _plc_int_value(section, f"SHIFT - A,B,C - {suffix}")
        if combined is not None:
            return combined
        if all(value is not None for value in values.values()):
            return sum(values.values())
        return None

    tray = per_shift(current, "TRAY QTY")
    output = per_shift(current, "TOTAL OUTPUT QTY")
    prev_tray = per_shift(previous, "TRAY QTY")
    prev_output = per_shift(previous, "TOTAL OUTPUT QTY")
    return {
        "tray_by_shift": tray,
        "output_by_shift": output,
        "tray_day_total": day_total(current, "TRAY QTY", tray),
        "output_day_total": day_total(current, "TOTAL OUTPUT QTY", output),
        "finished_tray": _plc_int_value(current, "FINISHED JOB ON OUTPUT TRAY QTY"),
        "prev_tray_by_shift": prev_tray,
        "prev_output_by_shift": prev_output,
        "prev_tray_day_total": day_total(previous, "TRAY QTY", prev_tray),
        "prev_output_day_total": day_total(previous, "TOTAL OUTPUT QTY", prev_output),
    }


def _plc_aggregate_group_counters(documents, counter_shift_letter):
    """Aggregate counters across OPC group docs; missing is never zero.

    With ``counter_shift_letter`` set (single configured shift) the totals
    are that shift's tray/output; otherwise the day totals are used.
    """
    per_group = [_plc_group_counter_values(document) for document in documents]

    def sum_letter(key, letter):
        return _plc_sum_values(group[key].get(letter) for group in per_group)

    def applicable(day_key, shift_key):
        if counter_shift_letter:
            return sum_letter(shift_key, counter_shift_letter)
        return _plc_sum_values(group[day_key] for group in per_group)

    return {
        "tray_by_shift": {
            letter: sum_letter("tray_by_shift", letter) for letter in ("A", "B", "C")
        },
        "output_by_shift": {
            letter: sum_letter("output_by_shift", letter) for letter in ("A", "B", "C")
        },
        "tray_total": applicable("tray_day_total", "tray_by_shift"),
        "output_total": applicable("output_day_total", "output_by_shift"),
        "finished_tray": _plc_sum_values(group["finished_tray"] for group in per_group),
        "prev_tray_by_shift": {
            letter: sum_letter("prev_tray_by_shift", letter)
            for letter in ("A", "B", "C")
        },
        "prev_output_by_shift": {
            letter: sum_letter("prev_output_by_shift", letter)
            for letter in ("A", "B", "C")
        },
        "prev_tray_total": _plc_sum_values(
            group["prev_tray_day_total"] for group in per_group
        ),
        "prev_output_total": _plc_sum_values(
            group["prev_output_day_total"] for group in per_group
        ),
    }


def _plc_timestamp_ist_query(start, end):
    """``timestamp_ist`` range covering ISO-T, space-separated and Date values.

    The OPC logger writes ``timestamp_ist`` as an ISO string with ``+05:30``;
    space-separated strings and native dates are covered defensively.  Bounds
    are start-inclusive and end-exclusive.
    """

    def text(value, separator):
        return value.strftime("%Y-%m-%d" + separator + "%H:%M:%S")

    return {
        "$or": [
            {
                "timestamp_ist": {
                    "$gte": text(start, "T"),
                    "$lt": text(end, "T"),
                }
            },
            {
                "timestamp_ist": {
                    "$gte": text(start, " "),
                    "$lt": text(end, " "),
                }
            },
            {"timestamp_ist": {"$gte": start, "$lt": end}},
        ]
    }


def _plc_snapshot_dashboard_payload(
    documents,
    production_date,
    selected_machine=None,
    end_date=None,
    shift_config=None,
):
    """Build machine metrics and shift-aligned hourly counts."""
    shift_config = shift_config or {}
    business_windows = shift_config.get("business_windows")
    shift_filter = shift_config.get("filter", "all")
    shift_options = shift_config.get("options", [])
    raw_machine_data_counts = shift_config.get("machine_data_counts") or {}
    machine_data_counts = {
        str(name).strip().casefold(): value
        for name, value in raw_machine_data_counts.items()
        if str(name).strip()
    }

    raw_planned_qty = shift_config.get("planned_qty_by_machine") or {}

    planned_qty_by_machine = {
        str(name).strip().casefold(): _safe_int(value)
        for name, value in raw_planned_qty.items()
        if str(name).strip()
    }

    selected_counter_shift = str(shift_filter or "all").strip()
    counter_shift_letter = (
        {"1": "A", "2": "B", "3": "C"}.get(selected_counter_shift)
        if selected_counter_shift not in ("all", "fullday")
        else None
    )
    counter_key = (
        f"SHIFT - {counter_shift_letter} - TOTAL OUTPUT QTY"
        if counter_shift_letter
        else "SHIFT - A,B,C - TOTAL OUTPUT QTY"
    )

    selected_day = datetime.strptime(production_date, "%Y-%m-%d").date()
    selected_end_day = (
        datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else selected_day
    )
    selected_end_day = max(selected_end_day, selected_day)

    # Request-scoped cache for OPC member resolution:
    # the same OPC group document's status is queried 4-5x during payload build.
    opc_member_cache: dict = {}
    selected_scope = str(shift_config.get("selected_customer_scope") or "").strip()
    selected_scope_machines = {
        str(name).strip().casefold()
        for name in shift_config.get("selected_customer_machine_names") or []
        if str(name).strip()
    }
    selected_counter_group_names = set()
    machine_status_config = shift_config.get("machine_status_config") or {}
    configured_machines = machine_status_config.get("configured_machines") or {}
    fresh_machines = machine_status_config.get("fresh_machines") or {}
    selected_line_status = machine_status_config.get("selected_line_status") or {
        "total": 0,
        "online": 0,
        "offline": 0,
        "running": 0,
    }
    actual_cycle_by_machine = machine_status_config.get("actual_cycle_by_machine") or {}
    actual_cycle_by_group = machine_status_config.get("actual_cycle_by_group") or {}
    planned_cycles_by_machine = (
        machine_status_config.get("planned_cycles_by_machine") or {}
    )
    planned_cycles_by_cobo = machine_status_config.get("planned_cycles_by_cobo") or []

    normalized_documents = []

    for document in documents:
        data = document.get("data") if isinstance(document, dict) else None

        if not isinstance(data, dict):
            normalized_documents.append(document)
            continue

        status = data.get("CNC STATUS SINGAL") or {}
        running = data.get("MACHINE RUNNING TIME") or {}
        loading = data.get("Cobot - Loading and unloading Time") or {}
        counters = data.get("CURRENT DAY SHIFT COUNTERS") or {}

        machines = {}
        document_machine_name = str(document.get("machine_name") or "").strip()
        is_opc_group = document_machine_name.upper().startswith("OPC-")
        member_names = (
            _plc_opc_members_from_status(status, opc_member_cache)
            if is_opc_group
            else []
        )

        machine_names = (
            [document_machine_name]
            if is_opc_group and document_machine_name
            else _plc_nested_machine_names(document)
        )

        for machine_name in machine_names:
            metric_members = member_names if is_opc_group else [machine_name]

            loading_key = (
                next(
                    (
                        key
                        for key in loading
                        if str(key)
                        .strip()
                        .casefold()
                        .startswith(machine_name.casefold())
                    ),
                    None,
                )
                if isinstance(loading, dict)
                else None
            )

            loading_reading = (
                _plc_group_timer(loading, metric_members, "Machine")
                if is_opc_group
                else (_plc_nested_value(loading, loading_key) if loading_key else None)
            )

            running_value = (
                _plc_group_timer(running, metric_members, "RUNNING TIMER")
                if is_opc_group
                else _plc_nested_value(running, f"{machine_name} - RUNNING TIMER")
            )

            machines[machine_name] = {
                "machine_name": machine_name,
                "production_count": _plc_display_number(
                    _plc_nested_value(counters, counter_key)
                ),
                "run_time_seconds": _plc_timer_seconds(running_value),
                "idle_time_seconds": None,
                "cnc_busy": (
                    _plc_group_signal(status, metric_members, "BUSY")
                    if is_opc_group
                    else _plc_nested_signal(
                        _plc_nested_value(status, f"{machine_name} - BUSY")
                    )
                ),
                "cnc_error": (
                    _plc_group_signal(status, metric_members, "ERROR")
                    if is_opc_group
                    else _plc_nested_signal(
                        _plc_nested_value(status, f"{machine_name} - ERROR")
                    )
                ),
                "cnc_stop": (
                    _plc_group_signal(status, metric_members, "ESTOP")
                    if is_opc_group
                    else _plc_nested_signal(
                        _plc_nested_value(status, f"{machine_name} - ESTOP")
                    )
                ),
                "cnc_job_complete": (
                    _plc_group_signal(status, metric_members, "JOB COMPLETED")
                    if is_opc_group
                    else _plc_nested_signal(
                        _plc_nested_value(status, f"{machine_name} - JOB COMPLETED")
                    )
                ),
                "running_timer": running_value,
                "loading_unloading_duration": loading_reading,
                "loading_unloading_seconds": _plc_timer_seconds(loading_reading),
            }

        document["source"] = document.get("source") or "plc_monitoring"
        document["machines"] = machines
        normalized_documents.append(document)

    documents = normalized_documents

    timed_documents = []

    for document in documents:
        timestamp = _snapshot_document_datetime(document)

        if timestamp:
            timestamp = _plc_plant_datetime(timestamp)

            if business_windows:
                in_business_window = any(
                    window["full_start"] <= timestamp < window["full_end"]
                    for window in business_windows
                )
            else:
                in_business_window = (
                    selected_day <= timestamp.date() <= selected_end_day
                )

            if in_business_window:
                timed_documents.append((timestamp, document))

    timed_documents.sort(key=lambda item: (item[0], str(item[1].get("_id") or "")))

    timed_documents = [
        item for item in timed_documents if isinstance(item[1].get("machines"), dict)
    ]

    machines_by_key = {}
    grouped_member_keys = set()
    opc_group_members = {}
    standalone_names = {}

    for _, timed_doc in timed_documents:
        raw_doc = timed_doc.get("_nested_plc") or timed_doc
        raw_name = str(raw_doc.get("machine_name") or "").strip()

        if raw_name.upper().startswith("OPC-"):
            status = (raw_doc.get("data") or {}).get("CNC STATUS SINGAL") or {}

            members = _plc_opc_members_from_status(status, opc_member_cache)
            members = members or _plc_opc_group_members(raw_name)

            opc_group_members[raw_name.casefold()] = (raw_name, members)
            grouped_member_keys.update(member.casefold() for member in members)
            machines_by_key.setdefault(raw_name.casefold(), raw_name)

        else:
            names = [
                _snapshot_machine_name(machine_key, metrics)
                for machine_key, metrics in timed_doc["machines"].items()
                if isinstance(metrics, dict)
            ]

            for name in names:
                if name:
                    standalone_names.setdefault(name.casefold(), name)
                    machines_by_key.setdefault(name.casefold(), name)

    snapshot_opc_options = sorted(
        (name for name in machines_by_key.values() if name.upper().startswith("OPC-")),
        key=str.casefold,
    )
    machine_options = shift_config.get("machine_options") or snapshot_opc_options

    requested_machine = str(selected_machine or "").strip()

    if requested_machine.casefold() == "__all__":
        selected_machine = (
            snapshot_opc_options[0]
            if snapshot_opc_options
            else machine_options[0] if machine_options else "__all__"
        )
    else:
        selected_machine = next(
            (
                name
                for name in machine_options
                if name.casefold() == requested_machine.casefold()
            ),
            (
                snapshot_opc_options[0]
                if snapshot_opc_options
                else machine_options[0] if machine_options else "__all__"
            ),
        )

    selected_machine_is_group_member = (
        selected_machine != "__all__"
        and selected_machine.casefold() in grouped_member_keys
        and selected_machine.casefold() not in opc_group_members
    )

    _plc_calculate_cobot_idle_seconds(
        timed_documents,
        selected_machine,
        opc_member_cache,
        PLC_COMMUNICATION_TIMEOUT_SECONDS,
    )

    # --------------------------------------------------
    # SELECTED MACHINE PLANNED TARGET
    # --------------------------------------------------

    if selected_machine == "__all__":
        selected_planned_target = (
            sum(planned_qty_by_machine.values()) if planned_qty_by_machine else None
        )

    elif selected_machine.casefold() in opc_group_members:
        _, group_members = opc_group_members[selected_machine.casefold()]

        target_values = [
            planned_qty_by_machine[member.casefold()]
            for member in group_members
            if member.casefold() in planned_qty_by_machine
        ]

        selected_planned_target = sum(target_values) if target_values else None

    else:
        selected_planned_target = planned_qty_by_machine.get(
            selected_machine.casefold()
        )

    if business_windows:
        multi_day = len(business_windows) > 1
        hourly_labels = [
            edge.strftime("%d %b %H:%M") if multi_day else edge.strftime("%H:%M")
            for window in business_windows
            for edge in window["bucket_edges"][:-1]
        ]
    else:
        hourly_labels = [f"{hour:02d}:00" for hour in range(24)]

    hourly_counts = [None] * len(hourly_labels)

    machine_rows = _plc_machine_rows(
        timed_documents,
        selected_machine,
        opc_member_cache,
    )
    if selected_machine == "__all__" and selected_scope:
        machine_rows = [
            row
            for row in machine_rows
            if _plc_document_group_name(row[3]).casefold()
            in selected_counter_group_names
        ]

    _plc_add_hourly_production(
        hourly_counts,
        machine_rows,
        business_windows,
    )

    period_production = _plc_production_total(
        machine_rows,
        business_windows,
    )
    selected_windows = shift_config.get("selected_windows") or []
    available_shift_seconds = _plc_available_shift_seconds(
        selected_windows,
        shift_config.get("period"),
    )
    cobot_running_seconds = _plc_shift_cycle_runtime_seconds(
        machine_rows,
        selected_windows,
        counter_shift_letter,
    )
    cobot_idle_seconds = (
        max(0, available_shift_seconds - cobot_running_seconds)
        if cobot_running_seconds is not None
        else None
    )
    hourly_production_total = sum(_safe_int(value) for value in hourly_counts)
    if period_production is not None and hourly_production_total != period_production:
        logger.warning(
            "PLC hourly output differs from latest total | hourly=%s latest=%s groups=%s",
            hourly_production_total,
            period_production,
            len(selected_counter_group_names),
        )

    cycle_trend, latest_by_machine = _plc_machine_history(machine_rows)

    machine = None

    if latest_by_machine:
        latest_rows = list(latest_by_machine.values())

        latest_timestamp, _, latest_metrics, _ = max(
            latest_rows,
            key=lambda row: row[0],
        )

        runtime_values = [
            _snapshot_number(metrics["run_time_seconds"])
            for _, _, metrics, _ in latest_rows
            if metrics.get("run_time_seconds") is not None
        ]

        idle_values = [
            _snapshot_number(metrics["idle_time_seconds"])
            for _, _, metrics, _ in latest_rows
            if metrics.get("idle_time_seconds") is not None
        ]

        total_production = period_production
        runtime = sum(runtime_values) if runtime_values else None
        idle = sum(idle_values) if idle_values else None

        cycle_times = [
            _snapshot_number(metrics.get("cycle_time_seconds"))
            for _, _, metrics, _ in latest_rows
        ]
        cycle_times = [value for value in cycle_times if value > 0]

        cycle_time = (
            round(sum(cycle_times) / len(cycle_times), 2) if cycle_times else None
        )

        busy_values = [metrics.get("cnc_busy") for _, _, metrics, _ in latest_rows]
        stop_values = [metrics.get("cnc_stop") for _, _, metrics, _ in latest_rows]
        error_values = [metrics.get("cnc_error") for _, _, metrics, _ in latest_rows]
        complete_values = [
            metrics.get("cnc_job_complete") for _, _, metrics, _ in latest_rows
        ]

        busy = any(value is True for value in busy_values)
        stopped = bool(stop_values) and all(value is True for value in stop_values)
        error = any(value is True for value in error_values)
        job_complete = bool(complete_values) and all(
            value is True for value in complete_values
        )

        alarm_count = sum(
            _safe_int(metrics.get("alarm_count")) for _, _, metrics, _ in latest_rows
        )

        machine_label = (
            "All Machines" if selected_machine == "__all__" else latest_rows[0][1]
        )

        has_status = any(
            value is not None
            for value in (busy_values + stop_values + error_values + complete_values)
        )

        if not has_status:
            status, status_class = "Unavailable", "unknown"
        elif error:
            status, status_class = "Alarm", "alarm"
        elif stopped:
            status, status_class = "Stopped", "stopped"
        elif busy:
            status, status_class = "Running", "running"
        else:
            status, status_class = "Idle", "idle"

        total_time = (runtime or 0) + (idle or 0)

        sources = sorted(
            {
                str(row[3].get("source") or "").strip()
                for row in latest_rows
                if str(row[3].get("source") or "").strip()
            }
        )

        plc_ips = sorted(
            {
                str(row[3].get("plc_ip") or "").strip()
                for row in latest_rows
                if str(row[3].get("plc_ip") or "").strip()
            }
        )

        cobot_cycle_times = [
            {
                "machine_name": machine_name,
                "cycle_time_per_part": _snapshot_number(
                    metrics.get("cobot_cycle_time_per_part")
                ),
            }
            for _, machine_name, metrics, _ in latest_rows
            if _snapshot_number(metrics.get("cobot_cycle_time_per_part")) > 0
        ]

        machine = {
            "machine_name": machine_label,
            "production_count": total_production,
            "run_time_seconds": runtime,
            "idle_time_seconds": idle,
            "cycle_time_seconds": cycle_time,
            "cobot_cycle_times": cobot_cycle_times,
            "alarm_count": alarm_count,
            "cnc_busy": busy,
            "cnc_stop": stopped,
            "cnc_error": error,
            "cnc_job_complete": job_complete,
            "cycle_start_time_ist": str(
                latest_metrics.get("cycle_start_time_ist") or ""
            ),
            "cycle_stop_time_ist": str(latest_metrics.get("cycle_stop_time_ist") or ""),
            "current_cycle_start_time_ist": str(
                latest_metrics.get("current_cycle_start_time_ist") or ""
            ),
            "status": status,
            "status_class": status_class,
            "run_percent": (
                round(runtime / total_time * 100, 1)
                if runtime is not None and total_time > 0
                else None
            ),
            "snapshot_time": latest_timestamp.isoformat(),
            "source": ", ".join(sources),
            "plc_ip": ", ".join(plc_ips),
        }

    average_cycle_time = (
        round(
            sum(point["cycle_time_seconds"] for point in cycle_trend)
            / len(cycle_trend),
            2,
        )
        if cycle_trend
        else None
    )

    nested_latest = next(
        (
            document
            for _, document in reversed(timed_documents)
            if isinstance(document, dict)
        ),
        None,
    )

    oee = shift_config.get("oee") or {
        "oee": None,
        "availability": None,
        "performance": None,
        "quality": None,
    }

    production_summary = {
        "total_output": None,
        "finished_tray": None,
        "tray_quantity": None,
        "target": None,
        "remaining": None,
    }

    current_shift_table = []
    previous_shift_table = []

    shift_chart = {
        "labels": ["Shift A", "Shift B", "Shift C"],
        "values": [0, 0, 0],
    }

    cobot_operations = {}

    plc_signals = {
        "tray_plan": None,
        "shift_active": None,
        "cobot_auto": None,
        "cobot_error": None,
    }

    machine_cards = []
    machine_cycle_rows = []
    nested_last_update = ""

    if nested_latest:
        nested_data = nested_latest.get("data") or {}

        status_data = nested_data.get("CNC STATUS SINGAL") or {}
        running_data = nested_data.get("MACHINE RUNNING TIME") or {}
        loading_data = nested_data.get("Cobot - Loading and unloading Time") or {}

        # --------------------------------------------------
        # SHIFT COUNTER AGGREGATION
        # --------------------------------------------------

        def plc_int(section, key):
            number = _plc_display_number(_plc_nested_value(section, key))
            return int(number) if number is not None else None

        # Reuse latest_by_group already computed for options building;
        # filter to OPC groups only for counter aggregation.
        latest_groups = {
            k: (v[0], v[1])
            for k, v in _plc_latest_by_group(timed_documents).items()
            if k in opc_group_members
        }
        if selected_machine == "__all__" and selected_scope:
            latest_groups = {
                key: value
                for key, value in latest_groups.items()
                if _plc_document_matches_machines(
                    value[1],
                    selected_scope_machines,
                    opc_member_cache,
                )
            }
            selected_counter_group_names = set(latest_groups)

        if selected_machine == "__all__":
            selected_counter_documents = [entry[1] for entry in latest_groups.values()]

        elif selected_machine.casefold() in latest_groups:
            selected_counter_documents = [latest_groups[selected_machine.casefold()][1]]

        else:
            selected_counter_documents = []

        counter_totals = _plc_aggregate_group_counters(
            selected_counter_documents,
            counter_shift_letter,
        )
        shifts = ("A", "B", "C")
        tray_values = [counter_totals["tray_by_shift"][shift] for shift in shifts]
        shift_outputs = [counter_totals["output_by_shift"][shift] for shift in shifts]
        previous_tray_values = [
            counter_totals["prev_tray_by_shift"][shift] for shift in shifts
        ]
        previous_output_values = [
            counter_totals["prev_output_by_shift"][shift] for shift in shifts
        ]
        tray_total = counter_totals["tray_total"]
        current_total_output = counter_totals["output_total"]
        previous_total_output = counter_totals["prev_output_total"]
        finished_tray_total = counter_totals["finished_tray"]

        current_shift_table = [
            {
                "shift": shift,
                "tray": tray_values[index],
                "output": shift_outputs[index],
            }
            for index, shift in enumerate(shifts)
        ]

        current_shift_table.append(
            {
                "shift": "Total",
                "tray": tray_total,
                "output": current_total_output,
            }
        )

        previous_tray_total = counter_totals["prev_tray_total"]

        previous_shift_table = [
            {
                "shift": shift,
                "tray": previous_tray_values[index],
                "output": previous_output_values[index],
            }
            for index, shift in enumerate(shifts)
        ]

        previous_shift_table.append(
            {
                "shift": "Total",
                "tray": previous_tray_total,
                "output": previous_total_output,
            }
        )

        production_summary = {
            "total_output": current_total_output,
            "finished_tray": finished_tray_total,
            "tray_quantity": tray_total,
            "target": selected_planned_target,
            "remaining": None,
        }

        shift_chart = {
            "labels": ["Shift A", "Shift B", "Shift C"],
            "values": shift_outputs,
        }

        # Individual CNC members do not have independent shift counters.
        if selected_machine_is_group_member:
            production_summary = {
                "total_output": None,
                "finished_tray": None,
                "tray_quantity": None,
                "target": None,
                "remaining": None,
            }

            current_shift_table = [
                {
                    "shift": row["shift"],
                    "tray": None,
                    "output": None,
                }
                for row in current_shift_table
            ]

            previous_shift_table = [
                {
                    "shift": row["shift"],
                    "tray": None,
                    "output": None,
                }
                for row in previous_shift_table
            ]

            shift_chart = {
                "labels": shift_chart["labels"],
                "values": [None] * len(shift_chart["values"]),
            }

        # --------------------------------------------------
        # Resolve latest source document independently
        # for every CNC member.
        # --------------------------------------------------

        latest_doc_by_name = {}
        latest_group_doc_by_name = {}
        all_display_names = {}

        for ts, normalized_doc in timed_documents:
            raw_doc = normalized_doc.get("_nested_plc") or normalized_doc

            raw_name = str(raw_doc.get("machine_name") or "").strip()

            if raw_name.upper().startswith("OPC-"):
                status_section = (raw_doc.get("data") or {}).get(
                    "CNC STATUS SINGAL"
                ) or {}

                members = _plc_opc_members_from_status(status_section, opc_member_cache)

                members = members or _plc_opc_group_members(raw_name)

                latest_group_doc_by_name[raw_name.casefold()] = (
                    ts,
                    raw_doc,
                    members,
                )

                for member in members:
                    all_display_names.setdefault(
                        member.casefold(),
                        member,
                    )

                    latest_doc_by_name[member.casefold()] = (
                        ts,
                        raw_doc,
                    )

            else:
                for member in _plc_nested_machine_names(raw_doc):
                    all_display_names.setdefault(
                        member.casefold(),
                        member,
                    )

                    latest_doc_by_name.setdefault(
                        member.casefold(),
                        (ts, raw_doc),
                    )

                if raw_name:
                    all_display_names.setdefault(
                        raw_name.casefold(),
                        raw_name,
                    )

                    latest_doc_by_name[raw_name.casefold()] = (
                        ts,
                        raw_doc,
                    )

        if selected_machine == "__all__":
            selected_names = sorted(
                all_display_names.values(),
                key=str.casefold,
            )

        elif selected_machine.casefold() in latest_group_doc_by_name:
            _, _, group_members = latest_group_doc_by_name[selected_machine.casefold()]
            selected_names = group_members[:]

        else:
            selected_names = [selected_machine]

        if selected_machine == "__all__":
            selected_names_by_key = {
                str(name).strip().casefold(): str(name).strip()
                for name in selected_names
                if str(name).strip()
            }
            for machine_name in machine_status_config.get("configured_names", []):
                key = str(machine_name).strip().casefold()
                if key not in selected_names_by_key:
                    selected_names_by_key[key] = str(machine_name).strip()
            selected_names = sorted(
                selected_names_by_key.values(),
                key=str.casefold,
            )

        for machine_name in selected_names:
            entry = latest_doc_by_name.get(machine_name.casefold())

            source_doc = entry[1] if entry else nested_latest

            source_data = (
                (source_doc.get("data") or {}) if isinstance(source_doc, dict) else {}
            )

            status_section = source_data.get("CNC STATUS SINGAL") or {}

            running_section = source_data.get("MACHINE RUNNING TIME") or {}

            loading_section = (
                source_data.get("Cobot - Loading and unloading Time") or {}
            )

            is_group = machine_name.upper().startswith("OPC-")

            members = (
                _plc_opc_members_from_status(status_section, opc_member_cache)
                if is_group
                else [machine_name]
            )

            signal_members = members or [machine_name]

            if is_group:
                busy = _plc_group_signal(
                    status_section,
                    signal_members,
                    "BUSY",
                )

                error = _plc_group_signal(
                    status_section,
                    signal_members,
                    "ERROR",
                )

                estop = _plc_group_signal(
                    status_section,
                    signal_members,
                    "ESTOP",
                )

                completed = _plc_group_signal(
                    status_section,
                    signal_members,
                    "JOB COMPLETED",
                )

                running_value = _plc_group_timer(
                    running_section,
                    signal_members,
                    "RUNNING TIMER",
                )

                loading_value = _plc_group_timer(
                    loading_section,
                    signal_members,
                    "Machine",
                )

            else:
                busy = _plc_nested_signal(
                    _plc_nested_value(
                        status_section,
                        f"{machine_name} - BUSY",
                    )
                )

                error = _plc_nested_signal(
                    _plc_nested_value(
                        status_section,
                        f"{machine_name} - ERROR",
                    )
                )

                estop = _plc_nested_signal(
                    _plc_nested_value(
                        status_section,
                        f"{machine_name} - ESTOP",
                    )
                )

                completed = _plc_nested_signal(
                    _plc_nested_value(
                        status_section,
                        f"{machine_name} - JOB COMPLETED",
                    )
                )

                running_value = _plc_nested_value(
                    running_section,
                    f"{machine_name} - RUNNING TIMER",
                )

                loading_key = (
                    next(
                        (
                            key
                            for key in loading_section
                            if str(key)
                            .strip()
                            .casefold()
                            .startswith(machine_name.casefold())
                        ),
                        None,
                    )
                    if isinstance(loading_section, dict)
                    else None
                )

                loading_value = (
                    _plc_nested_value(
                        loading_section,
                        loading_key,
                    )
                    if loading_key
                    else None
                )

            if error is True:
                state, state_class = "Error", "error"
            elif estop is True:
                state, state_class = "E-Stop", "estop"
            elif busy is True:
                state, state_class = "Busy", "busy"
            elif completed is True:
                state, state_class = "Job Completed", "completed"
            elif all(value is False for value in (busy, error, estop, completed)):
                state, state_class = "Idle", "idle"
            else:
                state, state_class = "Unavailable", "unknown"

            machine_key = machine_name.casefold()
            is_configured = machine_key in configured_machines
            is_online = bool(fresh_machines.get(machine_key, False))

            if is_configured and not is_online:
                state, state_class = "Offline", "offline"
            elif is_configured and is_online:
                planned_cycle = _safe_int(configured_machines.get(machine_key))
                live_cycle = _plc_cycle_time_seconds(source_doc)
                if live_cycle is not None and planned_cycle > 0:
                    if live_cycle <= planned_cycle:
                        state, state_class = "Running", "running"
                    else:
                        state, state_class = "Idle", "idle"
                elif busy is True:
                    state, state_class = "Running", "running"

            machine_cards.append(
                {
                    "machine_name": machine_name,
                    "online": is_online if is_configured else None,
                    "offline": is_configured and not is_online,
                    "production_count": machine_data_counts.get(
                        str(machine_name).strip().casefold(),
                        0,
                    ),
                    "state": state,
                    "status_class": state_class,
                    "busy": busy,
                    "error": error,
                    "estop": estop,
                    "job_completed": completed,
                    "running_timer": running_value,
                    "running_seconds": _plc_timer_seconds(running_value),
                    "loading_unloading_duration": loading_value,
                    "loading_unloading_seconds": _plc_timer_seconds(loading_value),
                }
            )

            machine_cycle_rows.append(
                {
                    "machine_name": machine_name,
                    "cycle_time": None,
                }
            )

        # --------------------------------------------------
        # Cobot operations
        # --------------------------------------------------

        cobot_operations = {}

        for machine_name in selected_names:
            entry = latest_doc_by_name.get(machine_name.casefold())

            source_doc = entry[1] if entry else nested_latest

            source_loading = (
                (
                    (source_doc.get("data") or {}).get(
                        "Cobot - Loading and unloading Time"
                    )
                    or {}
                )
                if isinstance(source_doc, dict)
                else {}
            )

            if machine_name.upper().startswith("OPC-"):
                cobot_status_section = (source_doc.get("data") or {}).get(
                    "CNC STATUS SINGAL"
                ) or {}
                members = _plc_opc_members_from_status(
                    cobot_status_section,
                    opc_member_cache,
                )

                value = _plc_group_timer(
                    source_loading,
                    members,
                    "Machine",
                )

            else:
                loading_key = (
                    next(
                        (
                            key
                            for key in source_loading
                            if str(key)
                            .strip()
                            .casefold()
                            .startswith(machine_name.casefold())
                        ),
                        None,
                    )
                    if isinstance(source_loading, dict)
                    else None
                )

                value = (
                    _plc_nested_value(
                        source_loading,
                        loading_key,
                    )
                    if loading_key
                    else None
                )

            cobot_operations[f"machine_{machine_name}"] = {
                "label": (f"{machine_name} Machine Loading/Unloading"),
                "value": _plc_timer_seconds(value),
            }

        for key, label in (
            (
                "job_pick_op10",
                "JOB PICK TO OP 10 BEFORE LOADING",
            ),
            (
                "op10_op20",
                "OP 10 UNLOADING TO OP20 BEFORE LOADING",
            ),
            (
                "op20_home",
                "OP20 UNLOADING TO COBOT HOME POSITION",
            ),
        ):
            cobot_operations[key] = {
                "label": label.title(),
                "value": _plc_timer_seconds(_plc_nested_value(loading_data, label)),
            }

        # --------------------------------------------------
        # PLC signals
        # --------------------------------------------------

        tray_plan_data = nested_data.get("TRAY COUNTERS") or {}
        active_bits = nested_data.get("SHIFT ACTIVE BITS") or {}
        cobot_signals = nested_data.get("COBOT READY / ERROR SIGNAL") or {}

        plc_signals = {
            "tray_plan": _plc_nested_signal(
                _plc_nested_value(
                    tray_plan_data,
                    "TRAY PLAN",
                )
            ),
            "shift_active": _plc_nested_signal(_plc_nested_value(active_bits, "1")),
            "cobot_auto": _plc_nested_signal(
                _plc_nested_value(
                    cobot_signals,
                    "COBOT IN AUTO MODE",
                )
            ),
            "cobot_error": _plc_nested_signal(
                _plc_nested_value(
                    cobot_signals,
                    "COBOT IN ERROR MODE",
                )
            ),
        }

        # --------------------------------------------------
        # Last update timestamp
        # --------------------------------------------------

        latest_source_timestamp = None

        for section in nested_data.values():
            if not isinstance(section, dict):
                continue

            for reading in section.values():
                if (
                    not isinstance(reading, dict)
                    or str(reading.get("status") or "").strip().casefold() != "good"
                ):
                    continue

                parsed = _parse_source_datetime(
                    reading.get("source_timestamp_ist")
                    or reading.get("source_timestamp")
                )

                if parsed and (
                    latest_source_timestamp is None or parsed > latest_source_timestamp
                ):
                    latest_source_timestamp = parsed

        latest_source_timestamp = (
            latest_source_timestamp or _snapshot_document_datetime(nested_latest)
        )

        if latest_source_timestamp:
            nested_last_update = latest_source_timestamp.strftime("%d-%b-%Y %H:%M:%S")

    if selected_machine_is_group_member:
        production_summary["total_output"] = None
    elif hourly_production_total > (production_summary["total_output"] or 0):
        production_summary["total_output"] = hourly_production_total
    elif production_summary["total_output"] is None:
        production_summary["total_output"] = period_production

    production_summary["target"] = selected_planned_target

    actual_output = production_summary["total_output"]

    production_summary["remaining"] = (
        max(selected_planned_target - actual_output, 0)
        if selected_planned_target is not None and actual_output is not None
        else None
    )

    loading_values = [
        card["loading_unloading_seconds"]
        for card in machine_cards
        if card.get("loading_unloading_seconds") is not None
    ]

    loading_unloading_seconds = sum(loading_values) if loading_values else None

    snapshot_age_seconds = None
    configured_names = machine_status_config.get("configured_names") or []
    fresh_machine_count = sum(1 for key in fresh_machines if fresh_machines.get(key))
    configured_machine_count = len(configured_names)
    connection_status = (
        f"{fresh_machine_count}/{configured_machine_count}"
        if configured_machine_count
        else "0/0"
    )

    if machine and machine.get("snapshot_time"):
        try:
            snapshot_datetime = datetime.fromisoformat(machine["snapshot_time"])
            snapshot_datetime = _plc_plant_datetime(snapshot_datetime)
            snapshot_age_seconds = (
                datetime.now(PLANT_TIMEZONE) - snapshot_datetime
            ).total_seconds()
        except (TypeError, ValueError):
            snapshot_age_seconds = None

    if machine:
        selected_machine_key = (
            str(selected_machine).strip().casefold()
            if selected_machine != "__all__"
            else ""
        )
        selected_machine_offline = (
            selected_machine_key in fresh_machines
            and not fresh_machines.get(selected_machine_key)
        )
        all_machines_offline = (
            selected_machine == "__all__"
            and configured_machine_count > 0
            and fresh_machine_count == 0
        )
        if selected_machine_offline or all_machines_offline:
            machine["status"] = "Offline"
            machine["status_class"] = "offline"

    actual_cycle_time = None
    if str(selected_machine).casefold() in actual_cycle_by_group:
        selected_cycle = actual_cycle_by_group[str(selected_machine).casefold()]
        actual_cycle_time = _snapshot_number(selected_cycle[1])
    elif selected_machine == "__all__":
        latest_actual_cycle = machine_status_config.get("latest_actual_cycle")
        if latest_actual_cycle:
            actual_cycle_time = _snapshot_number(latest_actual_cycle[1])
    else:
        selected_cycle = actual_cycle_by_machine.get(
            str(selected_machine).strip().casefold()
        )
        if selected_cycle:
            actual_cycle_time = _snapshot_number(selected_cycle[1])

    planned_cycle_time = None
    if selected_machine == "__all__":
        cobo_cycles = [
            _plc_display_number(cobo.get("seconds"))
            for cobo in planned_cycles_by_cobo
            if isinstance(cobo, dict)
        ]
        cobo_cycles = [
            value for value in cobo_cycles if value is not None and value > 0
        ]
        if cobo_cycles:
            planned_cycle_time = round(
                sum(cobo_cycles) / len(cobo_cycles),
                2,
            )
        else:
            machine_planned_averages = []
            for machine_cycles in planned_cycles_by_machine.values():
                valid_cycles = [
                    float(value)
                    for value in machine_cycles
                    if value is not None
                    and str(value).strip() != ""
                    and float(value) > 0
                ]
                if valid_cycles:
                    machine_planned_averages.append(
                        sum(valid_cycles) / len(valid_cycles)
                    )
            if machine_planned_averages:
                planned_cycle_time = round(
                    sum(machine_planned_averages) / len(machine_planned_averages),
                    2,
                )
    else:
        if str(selected_machine).casefold() in opc_group_members:
            _, selected_group_members = opc_group_members[
                str(selected_machine).casefold()
            ]
            machine_planned_cycles = [
                value
                for member in selected_group_members
                for value in planned_cycles_by_machine.get(member.casefold(), [])
            ]
        else:
            machine_planned_cycles = planned_cycles_by_machine.get(
                str(selected_machine).strip().casefold(),
                [],
            )
        valid_machine_cycles = [
            float(value)
            for value in machine_planned_cycles
            if value is not None and str(value).strip() != "" and float(value) > 0
        ]
        if valid_machine_cycles:
            planned_cycle_time = round(
                sum(valid_machine_cycles) / len(valid_machine_cycles),
                2,
            )

    payload = {
        "production_date": production_date,
        "end_date": end_date or production_date,
        "period": shift_config.get("period", "custom"),
        "machine": machine,
        "machine_options": machine_options,
        "selected_machine": selected_machine,
        "machine_cards": machine_cards,
        "oee": oee,
        "production_summary": production_summary,
        "current_shift_table": current_shift_table,
        "previous_shift_table": previous_shift_table,
        "shift_chart": shift_chart,
        "cobot_cycle": {
            "average": average_cycle_time,
            "data_available": average_cycle_time is not None,
            "operations": cobot_operations,
        },
        "cobot_performance": {
            "running_seconds": None,
            "loading_seconds": None,
            "unloading_seconds": None,
            "loading_unloading_seconds": loading_unloading_seconds,
            "total_cycle_seconds": average_cycle_time,
        },
        "machine_cycle_rows": machine_cycle_rows,
        "plc_signals": plc_signals,
        "total_production": (machine["production_count"] if machine else None),
        "cobot_running_seconds": cobot_running_seconds,
        "cobot_idle_seconds": cobot_idle_seconds,
        "average_cycle_time": average_cycle_time,
        "actual_cycle_time": actual_cycle_time,
        "planned_cycle_time": planned_cycle_time,
        "planned_cycles_by_cobo": planned_cycles_by_cobo,
        "total_runtime": (machine["run_time_seconds"] if machine else None),
        "total_idle": (machine["idle_time_seconds"] if machine else None),
        "cycle_trend": cycle_trend,
        "hourly_counts": hourly_counts,
        "hourly_labels": hourly_labels,
        "shift_options": shift_options or [],
        "selected_shift": str(shift_filter or "all"),
        "current_shift": shift_config.get("current_shift"),
        "shift_schedule": shift_config.get("shift_schedule") or [],
        "production_day_start_time": shift_config.get("production_day_start_time"),
        "production_day_end_time": shift_config.get("production_day_end_time"),
        "production_day_seconds": shift_config.get("production_day_seconds"),
        "connection_status": connection_status,
        "fresh_machines_count": fresh_machine_count,
        "configured_machines_total": configured_machine_count,
        "selected_line_status": selected_line_status,
        "cobo_active_count": fresh_machine_count,
        "cobo_offline_count": max(
            0,
            configured_machine_count - fresh_machine_count,
        ),
        "snapshot_age_seconds": snapshot_age_seconds,
        "source": machine["source"] if machine else "",
        "plc_ip": machine["plc_ip"] if machine else "",
        "last_update": (
            nested_last_update
            or (
                datetime.fromisoformat(machine["snapshot_time"]).strftime(
                    "%d-%b-%Y %H:%M:%S"
                )
                if machine
                else ""
            )
        ),
        "has_data": machine is not None,
    }

    return payload


def _snapshot_number(value):
    """Return a finite, non-negative PLC numeric value."""
    if value is None or isinstance(value, bool):
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) and number >= 0 else 0.0


@lru_cache(maxsize=2048)
def _plc_normalized_key(value):
    """Normalize a PLC key once for repeated lookups across snapshots."""
    return re.sub(r"[^A-Z0-9]", "", str(value).upper())


def _plc_section_lookup(section):
    """Build an O(1) normalized-key lookup for a PLC section dict."""
    if not isinstance(section, dict):
        return {}
    return {_plc_normalized_key(name): value for name, value in section.items()}


def _plc_nested_value(section, key, _lookup=None):
    """Return a PLC value only when a wrapped reading has Good status."""
    if not isinstance(section, dict):
        return None
    expected = _plc_normalized_key(key)
    if _lookup is None:
        reading = next(
            (
                value
                for name, value in section.items()
                if _plc_normalized_key(name) == expected
            ),
            None,
        )
    else:
        reading = _lookup.get(expected)
    if isinstance(reading, dict):
        if str(reading.get("status") or "").strip().casefold() != "good":
            return None
        return reading.get("value")
    return reading


def _plc_nested_signal(value):
    """Convert a PLC reading to True/False without treating missing as False."""
    if isinstance(value, dict):
        if str(value.get("status") or "").strip().casefold() != "good":
            return None
        value = value.get("value")
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().casefold()
    if text in ("true", "1", "yes", "on"):
        return True
    if text in ("false", "0", "no", "off"):
        return False
    return None


def _plc_display_number(value):
    """Convert finite, non-negative PLC numbers while preserving unavailable."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _plc_timer_seconds(value):
    """Convert a PLC timer value to seconds without using it as cycle time."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if ":" in text:
        parsed = parse_hhmmss_to_seconds(text)
        return parsed if parsed >= 0 else None
    return _plc_display_number(value)


def _plc_nested_machine_names(document):
    """Discover CNC machine names from PLC status and timer signal keys."""
    data = document.get("data")
    if not isinstance(data, dict):
        return []

    names = set()

    for section_name in ("CNC STATUS SINGAL", "MACHINE RUNNING TIME"):
        section = data.get(section_name)

        if not isinstance(section, dict):
            continue

    loading = data.get("Cobot - Loading and unloading Time")

    if isinstance(loading, dict):
        for key in loading:
            match = re.match(
                r"^(.+?)\s+-\s+Machine$", str(key or "").strip(), re.IGNORECASE
            )
            if match:
                names.add(match.group(1).strip())

    # Always include document-level machine name
    machine_name = str(document.get("machine_name") or "").strip()
    if machine_name:
        names.add(machine_name)

    return sorted(names, key=str.casefold)


def _ensure_plc_dashboard_indexes(db, plant_code):
    cache_key = f"plc-dashboard-indexes:v2:{plant_code}"
    if cache.get(cache_key):
        return
    try:
        db["plc_monitoring"].create_index(
            [("timestamp_ist", 1), ("machine_name", 1)],
            name="plc_snapshot_ts_machine",
        )
        db["plc_monitoring"].create_index(
            [("machine_name", 1)],
            name="plc_snapshot_machine_name",
        )
        db["machine_data"].create_index(
            [("cycle_stop", 1), ("machine_name", 1), ("timestamp", -1)],
            name="plc_output_cycle_machine",
        )
    except Exception:
        logger.exception("PLC dashboard index setup failed | Plant=%s", plant_code)
        return
    cache.set(cache_key, True, timeout=86400)


def _plc_calculate_oee(db, plant_code, machines, start, end, runtime_windows=None):
    """Reuse the existing OEE Dashboard calculation for Cobot Dashboard cards."""

    machines = sorted(
        {str(name).strip() for name in (machines or []) if str(name).strip()},
        key=str.casefold,
    )
    if not machines or start is None or end is None:
        return {
            "oee": None,
            "availability": None,
            "performance": None,
            "quality": None,
        }

    trace_collection = "work_order_entry" if plant_code == "034" else "PCB_Trace"
    try:
        today = datetime.now(PLANT_TIMEZONE).date()
        is_today = (
            start.astimezone(PLANT_TIMEZONE).date()
            <= today
            <= end.astimezone(PLANT_TIMEZONE).date()
        )
        windows = runtime_windows or [{"start": start, "end": end}]
        oee_cache_data = "\0".join(
            [
                str(plant_code),
                trace_collection,
                start.astimezone(PLANT_TIMEZONE).isoformat(),
                end.astimezone(PLANT_TIMEZONE).isoformat(),
                *(
                    window["start"].astimezone(PLANT_TIMEZONE).isoformat()
                    + "/"
                    + window["end"].astimezone(PLANT_TIMEZONE).isoformat()
                    for window in windows
                ),
                *machines,
            ]
        )
        oee_cache_key = (
            "plc-cobot-oee:v2:"
            + hashlib.sha256(oee_cache_data.encode("utf-8")).hexdigest()
        )
        cached_oee = cache.get(oee_cache_key)
        if cached_oee is not None:
            return copy.deepcopy(cached_oee)

        oee_results = calculate_bulk_oee_metrics_day(
            db,
            machines,
            start,
            end,
            sum(
                max(
                    0,
                    (window["end"] - window["start"]).total_seconds()
                    - BREAK_SECONDS_PER_SHIFT,
                )
                for window in windows
            )
            / 60,
            trace_collection=trace_collection,
            allow_api_fallback=is_today,
            use_window_runtime=True,
            plant_code=plant_code,
            runtime_windows=windows,
            runtime_break_seconds=BREAK_SECONDS_PER_SHIFT,
        )
        overall_summary = _compute_overall_summary(oee_results)
        if not overall_summary:
            result = {
                "oee": None,
                "availability": None,
                "performance": None,
                "quality": None,
            }
        else:
            result = {
                "oee": overall_summary.get("overall_oee"),
                "availability": overall_summary.get("availability"),
                "performance": overall_summary.get("performance"),
                "quality": overall_summary.get("quality"),
            }
        cache.set(oee_cache_key, result, timeout=15 if is_today else 60)
        return result
    except Exception:
        logger.exception("PLC Cobot OEE calculation failed | Plant=%s", plant_code)
        return {
            "oee": None,
            "availability": None,
            "performance": None,
            "quality": None,
        }


def _plc_selected_line_status_summary(
    db,
    snapshots,
    timeout_seconds,
    plant_code,
    selected_line=None,
    machine_info_documents=None,
):
    """Build active/total machine counts for selected plant and line/cell."""

    def normalized(value):
        return re.sub(
            r"[^a-z0-9]+",
            " ",
            str(value or "").strip().casefold(),
        ).strip()

    def matches_selected_line(doc):
        if not selected_line:
            return True
        wanted = normalized(selected_line)
        values = (
            doc.get("line"),
            doc.get("cell_name"),
            doc.get("cell_id"),
            doc.get("line_name"),
        )
        return any(normalized(value) == wanted for value in values if normalized(value))

    line_machines = {}

    machine_docs = (
        machine_info_documents
        if machine_info_documents is not None
        else _plc_machine_info_documents(db)
    )
    for doc in machine_docs:
        if not matches_selected_line(doc):
            continue

        if doc.get("enabled") is False:
            continue
        configured_status = str(doc.get("status") or "").strip().casefold()
        if configured_status in ("inactive", "disabled", "offline"):
            continue

        name = str(doc.get("machine_name") or doc.get("machine_id") or "").strip()
        if not name:
            continue
        line_machines[name.casefold()] = {
            "name": name,
            "plc_ip": str(doc.get("ip_address") or "").strip(),
        }

    if not line_machines:
        return {"total": 0, "online": 0, "offline": 0, "running": 0}

    reachability = _plc_ip_reachability_map(
        mapping["plc_ip"] for mapping in line_machines.values()
    )
    online = sum(
        1
        for mapping in line_machines.values()
        if reachability.get(mapping["plc_ip"], False)
    )
    running = online
    total = len(line_machines)
    offline = max(0, total - online)
    return {
        "total": total,
        "online": online,
        "offline": offline,
        "running": running,
    }


def _plc_cobo_machine_status_config(
    db,
    snapshots,
    timeout_seconds=None,
    plant_code=None,
    selected_line=None,
    machine_info_documents=None,
    master_documents=None,
):
    """Map Cobo Master machine names to Active/Inactive status."""
    timeout_seconds = (
        PLC_COMMUNICATION_TIMEOUT_SECONDS
        if timeout_seconds is None
        else max(1, int(timeout_seconds))
    )

    configured_machines = {}
    configured_names = {}
    fresh_machines = {}
    cycle_configs = {}
    planned_cycles_by_machine = {}
    planned_cycles_by_cobo = {}
    selected_line_key = re.sub(
        r"[^a-z0-9]+", " ", str(selected_line or "").strip().casefold()
    ).strip()
    masters = (
        master_documents
        if master_documents is not None
        else _plc_cobo_master_documents(db, plant_code)
    )
    for doc in masters:
        cobos = doc.get("cobo_details") or []
        if not cobos:
            continue
        doc_line_key = re.sub(
            r"[^a-z0-9]+",
            " ",
            str(doc.get("line_name_norm") or doc.get("line_name") or "")
            .strip()
            .casefold(),
        ).strip()
        if selected_line_key and doc_line_key != selected_line_key:
            continue
        for cobo in cobos:
            if not isinstance(cobo, dict):
                continue
            cobo_status = str(cobo.get("status") or "").strip().casefold()
            is_active = cobo_status == "active"
            try:
                planned_cycle = float(cobo.get("planned_cycle") or 0)
            except (TypeError, ValueError):
                planned_cycle = 0
            cobo_name = str(cobo.get("cobo_name") or cobo.get("cobo_id") or "").strip()
            if cobo_name and planned_cycle > 0:
                planned_cycles_by_cobo[cobo_name.casefold()] = {
                    "name": cobo_name,
                    "seconds": planned_cycle,
                }
            for machine_name in cobo.get("machine_names") or []:
                name = str(machine_name or "").strip()
                if name:
                    key = name.casefold()
                    previous = configured_machines.get(key)
                    if previous is None or planned_cycle > previous:
                        configured_machines[key] = planned_cycle
                    configured_names[key] = name
                    if planned_cycle > 0:
                        planned_cycles_by_machine.setdefault(key, []).append(
                            planned_cycle
                        )
                    if is_active:
                        fresh_machines[key] = True
                    else:
                        fresh_machines.setdefault(key, False)
                    cycle_configs[key] = {
                        "line_name": str(doc.get("line_name") or "").strip(),
                        "plc_id": str(doc.get("plc_id") or "").strip(),
                        "plc_ip": str(doc.get("plc_ip") or "").strip(),
                    }

    selected_line_status = _plc_selected_line_status_summary(
        db,
        snapshots,
        timeout_seconds,
        plant_code,
        selected_line,
        machine_info_documents,
    )

    actual_cycle_by_machine = {}
    actual_cycle_by_group = {}
    latest_actual_cycle = None
    member_cache = {}
    for document in snapshots:
        timestamp = _snapshot_document_datetime(document)
        if timestamp is None:
            continue
        timestamp = _plc_plant_datetime(timestamp)
        cycle_seconds = _plc_cycle_time_seconds(document)
        if cycle_seconds is None:
            continue

        document_name = str(document.get("machine_name") or "").strip()
        if document_name.upper().startswith("OPC-"):
            previous_group_cycle = actual_cycle_by_group.get(document_name.casefold())
            if previous_group_cycle is None or timestamp > previous_group_cycle[0]:
                actual_cycle_by_group[document_name.casefold()] = (
                    timestamp,
                    cycle_seconds,
                )
        snapshot_names = set()
        if document_name.upper().startswith("OPC-"):
            status = (document.get("data") or {}).get("CNC STATUS SINGAL") or {}
            members = _plc_opc_members_from_status(status, member_cache)
            snapshot_names.update(members or _plc_opc_group_members(document_name))
        else:
            snapshot_names.update(_plc_nested_machine_names(document))

        snapshot_plc_ip = str(document.get("plc_ip") or "").strip()
        for name in snapshot_names:
            key = str(name).strip().casefold()
            config = cycle_configs.get(key)
            if not config:
                continue
            configured_ip = str(config.get("plc_ip") or "").strip()
            if configured_ip and snapshot_plc_ip and configured_ip != snapshot_plc_ip:
                continue

            previous = actual_cycle_by_machine.get(key)
            if previous is None or timestamp > previous[0]:
                actual_cycle_by_machine[key] = (timestamp, cycle_seconds)

            if latest_actual_cycle is None or timestamp > latest_actual_cycle[0]:
                latest_actual_cycle = (timestamp, cycle_seconds)

    return {
        "timeout_seconds": timeout_seconds,
        "configured_machines": configured_machines,
        "configured_names": sorted(
            configured_names.values(),
            key=str.casefold,
        ),
        "latest_by_machine": {},
        "fresh_machines": fresh_machines,
        "actual_cycle_by_machine": actual_cycle_by_machine,
        "actual_cycle_by_group": actual_cycle_by_group,
        "latest_actual_cycle": latest_actual_cycle,
        "planned_cycles_by_machine": planned_cycles_by_machine,
        "planned_cycles_by_cobo": list(planned_cycles_by_cobo.values()),
        "selected_line_status": selected_line_status,
    }


def _plc_ip_reachable(ip_address):
    ip_address = str(ip_address or "").strip()
    if not ip_address:
        return False
    cache_key = (
        "plc-ip-status:v1:"
        + hashlib.sha256(ip_address.casefold().encode("utf-8")).hexdigest()
    )
    cached = _plc_cache_get(cache_key)
    if isinstance(cached, bool):
        return cached
    try:
        if sys.platform.startswith("win"):
            command = ["ping", "-n", "1", "-w", "1000", ip_address]
        else:
            command = ["ping", "-c", "1", "-W", "1", ip_address]
        result = subprocess.run(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=False,
        )
        reachable = result.returncode == 0
        _plc_cache_set(cache_key, reachable, timeout=15)
        return reachable
    except (OSError, subprocess.TimeoutExpired):
        _plc_cache_set(cache_key, False, timeout=15)
        return False


def _plc_ip_reachability_map(ip_addresses):
    unique_ips = sorted(
        {str(ip or "").strip() for ip in ip_addresses if str(ip or "").strip()},
        key=str.casefold,
    )
    if not unique_ips:
        return {}
    with ThreadPoolExecutor(max_workers=min(16, len(unique_ips))) as executor:
        results = list(executor.map(_plc_ip_reachable, unique_ips))
    return dict(zip(unique_ips, results))


def _plc_machine_info_documents(db):
    try:
        return list(
            db["PMS_machine_info"].find(
                {},
                {
                    "_id": 0,
                    "machine_name": 1,
                    "machine_id": 1,
                    "serial_number": 1,
                    "line": 1,
                    "cell_id": 1,
                    "cell_name": 1,
                    "status": 1,
                    "enabled": 1,
                    "ip_address": 1,
                    "plc_ip": 1,
                    "line_name": 1,
                },
            )
        )
    except Exception:
        logger.exception("PLC PMS_machine_info lookup failed")
        return []


def _plc_cobo_master_documents(db, plant_code):
    query = {"cobo_details": {"$exists": True}}
    if plant_code:
        query["plant_code"] = plant_code
    try:
        return list(
            db[COBO_MASTER_COLLECTION].find(
                query,
                {
                    "cobo_details": 1,
                    "line_name": 1,
                    "line_name_norm": 1,
                    "plc_id": 1,
                    "plc_id_norm": 1,
                    "plc_ip": 1,
                    "plant_code": 1,
                    "_id": 0,
                },
            )
        )
    except Exception:
        logger.exception("PLC Cobo master lookup failed | Plant=%s", plant_code)
        return []


def _plc_selected_machine_status(
    db,
    selected_scope,
    plant_code=None,
    selected_customer=None,
    selected_line_name=None,
    machine_info_documents=None,
):
    """Count machines for exact selected line/cell from PMS_machine_info."""
    wanted = re.sub(
        r"[^a-z0-9]+", " ", str(selected_scope or "").strip().casefold()
    ).strip()

    machines = {}
    if wanted:
        docs = (
            machine_info_documents
            if machine_info_documents is not None
            else _plc_machine_info_documents(db)
        )
        for doc in docs:
            values = (
                doc.get("line"),
                doc.get("cell_id"),
                doc.get("cell_name"),
                doc.get("line_name"),
            )
            if not any(
                re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().casefold()).strip()
                == wanted
                for value in values
            ):
                continue
            if doc.get("enabled") is False:
                continue
            status = str(doc.get("status") or "").strip().casefold()
            if status in ("inactive", "disabled", "offline"):
                continue
            name = str(doc.get("machine_name") or doc.get("machine_id") or "").strip()
            if name:
                machines[name.casefold()] = str(doc.get("ip_address") or "").strip()

    logger.info(
        "PLC machine KPI lookup | plant=%s customer=%s line/cell=%s machine_count=%s",
        plant_code,
        selected_customer or "",
        selected_line_name or "",
        len(machines),
    )

    reachability = _plc_ip_reachability_map(machines.values())
    online = sum(
        1 for ip_address in machines.values() if reachability.get(ip_address, False)
    )
    total = len(machines)
    return {
        "total": total,
        "online": online,
        "offline": max(0, total - online),
        "running": online,
    }


def _plc_selected_plan_machine_names(
    db,
    selected_scope,
    machine_info_documents=None,
):
    """Get enabled machine names assigned to selected line/cell/customer."""
    wanted = re.sub(
        r"[^a-z0-9]+", " ", str(selected_scope or "").strip().casefold()
    ).strip()
    if not wanted:
        return []

    names = {}
    docs = (
        machine_info_documents
        if machine_info_documents is not None
        else _plc_machine_info_documents(db)
    )
    for doc in docs:
        assigned_values = (
            doc.get("line"),
            doc.get("cell_id"),
            doc.get("cell_name"),
            doc.get("line_name"),
        )
        matches_scope = any(
            re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().casefold()).strip()
            == wanted
            for value in assigned_values
        )
        if not matches_scope or doc.get("enabled") is False:
            continue
        status = str(doc.get("status") or "").strip().casefold()
        if status in ("inactive", "disabled", "offline"):
            continue
        name = str(doc.get("machine_name") or doc.get("machine_id") or "").strip()
        if name:
            names.setdefault(name.casefold(), name)
    return list(names.values())


def _plc_master_status_summary(
    db,
    plant_code,
    selected_line=None,
    master_documents=None,
):
    """Get PLC and cobo counts from PMS_cobo_master for selected plant/cell."""

    def normalized(value):
        return re.sub(r"[^a-z0-9]+", " ", str(value or "").strip().casefold()).strip()

    wanted_line = normalized(selected_line)
    source_docs = (
        master_documents
        if master_documents is not None
        else _plc_cobo_master_documents(db, plant_code)
    )
    docs = []
    for doc in source_docs:
        if (
            plant_code
            and str(doc.get("plant_code") or "").strip() != str(plant_code).strip()
        ):
            continue
        if wanted_line:
            doc_line = normalized(doc.get("line_name_norm") or doc.get("line_name"))
            if doc_line != wanted_line:
                continue
        docs.append(doc)

    plc_by_key = {}
    for doc in docs:
        key = normalized(doc.get("plc_id_norm") or doc.get("plc_id"))
        if not key:
            key = str(doc.get("plc_ip") or "").strip()
        if key:
            plc_by_key[key] = str(doc.get("plc_ip") or "").strip()

    cobos = []
    for doc in docs:
        for cobo in doc.get("cobo_details") or []:
            if isinstance(cobo, dict):
                cobos.append(cobo)

    reachability = _plc_ip_reachability_map(
        list(plc_by_key.values()) + [cobo.get("cobo_ip") for cobo in cobos]
    )
    plc_online = sum(
        1 for ip_address in plc_by_key.values() if reachability.get(ip_address, False)
    )
    cobo_online = sum(
        1
        for cobo in cobos
        if reachability.get(str(cobo.get("cobo_ip") or "").strip(), False)
    )
    cobo_active = sum(
        1
        for cobo in cobos
        if str(cobo.get("status") or "").strip().casefold() == "active"
    )
    cobo_total = len(cobos)
    return {
        "plc_total": len(plc_by_key),
        "plc_online": plc_online,
        "cobo_total": cobo_total,
        "cobo_online": cobo_online,
        "cobo_offline": max(0, cobo_total - cobo_online),
        "cobo_active": cobo_active,
    }


def _plc_payload_cache_key(
    plant_code,
    production_date,
    selected_machine=None,
    end_date=None,
    shift_filter="all",
    period="custom",
    selected_line=None,
    selected_customer=None,
):
    """Versioned cache key for one complete dashboard payload."""
    token = "\0".join(
        (
            str(plant_code),
            str(production_date),
            str(end_date or ""),
            str(selected_machine or "__all__"),
            str(shift_filter or "all"),
            str(period),
            str(selected_line or ""),
            str(selected_customer or ""),
        )
    )
    return (
        "plc-dashboard-payload:"
        + PLC_PAYLOAD_CACHE_VERSION
        + ":"
        + hashlib.sha256(token.encode("utf-8")).hexdigest()
    )


def _plc_payload_ttl(period):
    """Live periods use a short TTL; historical periods reuse for longer."""
    if str(period or "").casefold() in ("current", "today"):
        return PLC_PAYLOAD_LIVE_TTL_SECONDS
    return PLC_PAYLOAD_HISTORICAL_TTL_SECONDS


def _plc_cache_get(key):
    """Read from Redis without ever letting a cache failure break the request."""
    try:
        return cache.get(key)
    except Exception:
        logger.warning(
            "PLC dashboard cache read failed; falling back to MongoDB",
            exc_info=True,
        )
        return None


def _plc_cache_set(key, value, timeout):
    """Write to Redis; a cache outage must never fail the dashboard."""
    try:
        cache.set(key, value, timeout=timeout)
        return True
    except Exception:
        logger.warning(
            "PLC dashboard cache write failed; continuing without cache",
            exc_info=True,
        )
        return False


def _plc_cache_delete(key):
    try:
        cache.delete(key)
    except Exception:
        logger.debug("PLC dashboard cache delete failed", exc_info=True)


def _plc_opc_machine_options(db, plant_code):
    cache_key = f"plc-opc-machine-options:v1:{plant_code}"
    cached = _plc_cache_get(cache_key)
    if isinstance(cached, list):
        return cached

    names = {
        str(name).strip()
        for name in db["plc_monitoring"].distinct(
            "machine_name",
            {"machine_name": {"$regex": r"^OPC-", "$options": "i"}},
        )
        if str(name or "").strip() and str(name).strip().upper().startswith("OPC-")
    }
    options = sorted(names, key=str.casefold)
    _plc_cache_set(cache_key, options, timeout=60)
    return options


_PLC_PAYLOAD_REQUIRED_KEYS = (
    "hourly_counts",
    "hourly_labels",
    "cycle_trend",
    "current_shift_table",
    "previous_shift_table",
    "shift_chart",
    "production_summary",
    "oee",
    "machine",
)


def _plc_payload_is_valid(payload):
    """Reject empty/partial cached payloads so a bad entry is recomputed."""
    if not isinstance(payload, dict):
        return False
    return all(key in payload for key in _PLC_PAYLOAD_REQUIRED_KEYS)


def _plc_get_plc_payload(
    plant_code,
    production_date,
    selected_machine=None,
    end_date=None,
    shift_filter="all",
    period="custom",
    section="aggregate",
    selected_line=None,
    selected_customer=None,
):
    """Return the full dashboard payload, using Redis + a lock to avoid stampedes.

    Redis is only an optimization layer: when it is unavailable the request
    falls through to MongoDB.  Concurrent misses wait briefly for the lock
    holder instead of each running the expensive aggregation.
    """
    started_at = perf_counter()
    if (
        section == "status"
        and str(selected_machine or "__all__").casefold() == "__all__"
    ):
        db = get_db_connection_machine(plant_code)
        _ensure_plc_dashboard_indexes(db, plant_code)
        machine_options = _plc_opc_machine_options(db, plant_code)
        if machine_options:
            selected_machine = machine_options[0]

    cache_key = _plc_payload_cache_key(
        plant_code,
        production_date,
        selected_machine,
        end_date,
        shift_filter,
        period,
        selected_line,
        selected_customer,
    )
    ttl = _plc_payload_ttl(period)

    cached = _plc_cache_get(cache_key)
    if cached is not None and not _plc_payload_is_valid(cached):
        logger.warning(
            "PLC dashboard cached payload invalid/partial; recomputing | section=%s",
            section,
        )
        _plc_cache_delete(cache_key)
        cached = None
    if cached is None:
        logger.info(
            "PLC dashboard payload cache miss | section=%s Plant=%s Machine=%s Period=%s",
            section,
            plant_code,
            selected_machine,
            period,
        )
    else:
        payload = copy.deepcopy(cached)
        payload["performance"] = {
            "cache_hit": True,
            "section": section,
            "total_seconds": round(perf_counter() - started_at, 3),
        }
        logger.info(
            "PLC dashboard payload cache hit | section=%s Plant=%s Machine=%s Period=%s",
            section,
            plant_code,
            selected_machine,
            period,
        )
        return payload

    lock_key = cache_key + ":lock"
    acquired = False
    try:
        acquired = bool(
            cache.add(lock_key, "1", timeout=PLC_PAYLOAD_LOCK_TIMEOUT_SECONDS)
        )
    except Exception:
        logger.warning(
            "PLC dashboard cache lock unavailable; computing directly",
            exc_info=True,
        )
        acquired = True

    if acquired:
        try:
            payload = _plc_compute_plc_snapshot_dashboard(
                plant_code,
                production_date,
                selected_machine,
                end_date,
                shift_filter,
                period,
                selected_line,
                selected_customer,
            )
            _plc_cache_set(cache_key, payload, timeout=ttl)
            return payload
        finally:
            _plc_cache_delete(lock_key)

    deadline = perf_counter() + PLC_PAYLOAD_WAIT_TIMEOUT_SECONDS
    while perf_counter() < deadline:
        cached = _plc_cache_get(cache_key)
        if cached is not None and _plc_payload_is_valid(cached):
            payload = copy.deepcopy(cached)
            payload["performance"] = {
                "cache_hit": True,
                "section": section,
                "total_seconds": round(perf_counter() - started_at, 3),
            }
            return payload
        sleep(0.05)

    logger.warning(
        "PLC dashboard payload lock wait timed out; another request is still computing | section=%s",
        section,
    )
    raise PayloadLockTimeout(section)


def _plc_compute_plc_snapshot_dashboard(
    plant_code,
    production_date,
    selected_machine=None,
    end_date=None,
    shift_filter="all",
    period="custom",
    selected_line=None,
    selected_customer=None,
):
    """Fetch PLC snapshots and apply configured shift-aligned business windows."""
    total_start = perf_counter()

    selected_day = datetime.strptime(
        production_date,
        "%Y-%m-%d",
    ).date()

    selected_end_day = (
        datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else selected_day
    )

    selected_end_day = max(selected_end_day, selected_day)

    db = get_db_connection_machine(plant_code)
    db_start = perf_counter()
    _ensure_plc_dashboard_indexes(db, plant_code)
    machine_info_documents = _plc_machine_info_documents(db)
    master_documents = _plc_cobo_master_documents(db, plant_code)
    db_connect_seconds = perf_counter() - db_start

    # --------------------------------------------------
    # SHIFT CONFIGURATION
    # --------------------------------------------------

    shift_start = perf_counter()
    shift_cache_key = plc_dashboard_shift_cache_key(plant_code)
    shifts = cache.get(shift_cache_key)
    if shifts is None:
        shifts = _configured_working_shifts(db, plant_code)
        cache.set(shift_cache_key, shifts, timeout=60)
    shift_seconds = perf_counter() - shift_start

    current_shift = _plc_current_shift(shifts)
    production_day_start, production_day_end = _shift_window_bounds(
        "all",
        selected_day.strftime("%Y-%m-%d"),
        shifts,
    )
    shift_schedule = [
        {
            "name": str(shift["name"]),
            "start_time": str(shift["start_time"]),
            "end_time": str(shift["end_time"]),
        }
        for shift in shifts
    ]

    shift_options = [{"value": "all", "label": "All Shifts"}]

    shift_options.extend(
        {
            "value": str(shift["display_order"]),
            "label": (
                f'{shift["name"]} ' f'({shift["start_time"]}–{shift["end_time"]})'
            ),
        }
        for shift in shifts
    )

    requested_shift = str(shift_filter or "all").strip().casefold()

    # --------------------------------------------------
    # RESOLVE SELECTED SHIFT
    # --------------------------------------------------

    if period == "current" or requested_shift == "current":

        if current_shift:

            selected_shift = str(current_shift["value"])

            selected_day = datetime.strptime(
                current_shift["business_date"],
                "%Y-%m-%d",
            ).date()

            selected_end_day = selected_day

        else:

            selected_shift = "all"

            selected_day = datetime.now(PLANT_TIMEZONE).date()

            selected_end_day = selected_day

    elif requested_shift in ("all", "fullday"):

        selected_shift = "all"

    else:

        selected_shift = next(
            (
                str(shift["display_order"])
                for shift in shifts
                if str(shift["display_order"]) == requested_shift
            ),
            None,
        )

        if selected_shift is None:
            raise ShiftConfigurationError(
                f"Unknown PLC dashboard shift filter: {shift_filter!r}."
            )

    # --------------------------------------------------
    # BUILD BUSINESS WINDOWS
    # --------------------------------------------------

    business_windows = []
    selected_windows = []
    counter_shift_letter = None

    current_day = selected_day

    while current_day <= selected_end_day:

        day_text = current_day.strftime("%Y-%m-%d")

        full_start_naive, full_end_naive = _shift_window_bounds(
            "all",
            day_text,
            shifts,
        )

        if selected_shift == "all":

            chart_start_naive = full_start_naive
            chart_end_naive = full_end_naive

        else:

            chart_start_naive, chart_end_naive = _shift_window_bounds(
                selected_shift,
                day_text,
                shifts,
            )

        full_start = full_start_naive.replace(tzinfo=PLANT_TIMEZONE)

        full_end = full_end_naive.replace(tzinfo=PLANT_TIMEZONE)

        chart_start = chart_start_naive.replace(tzinfo=PLANT_TIMEZONE)

        chart_end = chart_end_naive.replace(tzinfo=PLANT_TIMEZONE)

        business_windows.append(
            {
                "full_start": full_start,
                "full_end": full_end,
                "chart_start": chart_start,
                "chart_end": chart_end,
                "bucket_edges": _plc_hour_bucket_edges(
                    chart_start,
                    chart_end,
                ),
            }
        )

        # Configured shift windows
        for index, shift in enumerate(shifts):

            shift_value = str(shift["display_order"])

            if selected_shift != "all" and shift_value != selected_shift:
                continue

            shift_start_naive, shift_end_naive = _shift_window_bounds(
                shift_value,
                day_text,
                shifts,
            )

            if selected_shift != "all" and index < 3:
                counter_shift_letter = "ABC"[index]

            selected_windows.append(
                {
                    "start": shift_start_naive.replace(tzinfo=PLANT_TIMEZONE),
                    "end": shift_end_naive.replace(tzinfo=PLANT_TIMEZONE),
                    "shift_letter": "ABC"[index],
                }
            )

        current_day += timedelta(days=1)

    # --------------------------------------------------
    # PLC SNAPSHOT QUERY
    # --------------------------------------------------

    query_start = business_windows[0]["full_start"]
    query_end = business_windows[-1]["full_end"]

    query = _plc_timestamp_ist_query(
        query_start,
        query_end,
    )
    selected_group = str(selected_machine or "").strip()
    if selected_group.upper().startswith("OPC-"):
        query = {
            "$and": [
                query,
                {
                    "machine_name": {
                        "$regex": f"^{re.escape(selected_group)}$",
                        "$options": "i",
                    }
                },
            ]
        }

    logger.info(
        "PLC snapshot query | plant=%s machine=%s "
        "date=%s end_date=%s shift=%s window=[%s, %s)",
        plant_code,
        selected_machine,
        selected_day,
        selected_end_day,
        selected_shift,
        query_start.isoformat(),
        query_end.isoformat(),
    )

    projection = {
        "_id": 1,
        "machine_name": 1,
        "timestamp": 1,
        "timestamp_ist": 1,
        "source": 1,
        "plc_ip": 1,
        "data.CNC STATUS SINGAL": 1,
        "data.MACHINE RUNNING TIME": 1,
        "data.Cobot - Loading and unloading Time": 1,
        "data.CURRENT DAY SHIFT COUNTERS": 1,
        "data.PRIVOUS DAY SHIFT COUNTERS": 1,
        "data.TRAY COUNTERS": 1,
        "data.SHIFT ACTIVE BITS": 1,
        "data.COBOT READY / ERROR SIGNAL": 1,
    }

    # --------------------------------------------------
    # FETCH PLC DATA
    # --------------------------------------------------

    mongo_start = perf_counter()

    snapshots = list(db["plc_monitoring"].find(query, projection).batch_size(2000))

    mongo_seconds = perf_counter() - mongo_start
    opc_machine_options = _plc_opc_machine_options(db, plant_code)

    logger.info(
        "PLC snapshot query completed | documents=%s time=%.3fs",
        len(snapshots),
        mongo_seconds,
    )

    machine_status_config = _plc_cobo_machine_status_config(
        db,
        snapshots,
        PLC_COMMUNICATION_TIMEOUT_SECONDS,
        plant_code,
        selected_customer or selected_line,
        machine_info_documents,
        master_documents,
    )

    # --------------------------------------------------
    # PRODUCTION COUNTS
    # --------------------------------------------------

    count_start = perf_counter()

    selected_machine_names = None
    loader_opc_cache: dict = {}
    if selected_group and selected_group != "__all__":
        if selected_group.upper().startswith("OPC-"):
            latest_snapshot = max(
                snapshots,
                key=lambda document: _snapshot_document_datetime(document)
                or datetime.min.replace(tzinfo=PLANT_TIMEZONE),
                default=None,
            )
            latest_status = ((latest_snapshot or {}).get("data") or {}).get(
                "CNC STATUS SINGAL"
            ) or {}
            selected_machine_names = _plc_opc_members_from_status(
                latest_status, loader_opc_cache
            )
            if not selected_machine_names:
                selected_machine_names = _plc_opc_group_members(selected_group)
        else:
            selected_machine_names = [selected_group]

    machine_data_counts = _get_machine_data_part_counts(
        db,
        selected_windows,
        selected_machine_names,
    )

    count_seconds = perf_counter() - count_start

    # Normalize machine names
    normalized_machine_data_counts = {
        str(machine_name).strip().casefold(): count
        for machine_name, count in machine_data_counts.items()
        if str(machine_name).strip()
    }

    # --------------------------------------------------
    # PLANNED PRODUCTION TARGET
    # --------------------------------------------------

    selected_customer_scope = selected_customer or selected_line
    selected_customer_machine_names = _plc_selected_plan_machine_names(
        db,
        selected_customer_scope,
        machine_info_documents,
    )

    if selected_group and selected_group != "__all__":
        # Selected OPC group or individual machine
        plan_machine_names = selected_machine_names or []
    elif selected_customer_scope:
        plan_machine_names = selected_customer_machine_names
    else:
        # All CNC machines: collect members from every OPC group
        # and standalone machines from the PLC snapshots.
        plan_names_seen: dict = {}
        plan_machine_names = []

        for document in snapshots:
            machine_name = str(document.get("machine_name") or "").strip()

            if machine_name.upper().startswith("OPC-"):
                status = (document.get("data") or {}).get("CNC STATUS SINGAL") or {}

                members = _plc_opc_members_from_status(
                    status, loader_opc_cache
                ) or _plc_opc_group_members(machine_name)
                for member in members:
                    key = member.casefold()
                    if key and key not in plan_names_seen:
                        plan_names_seen[key] = member
                        plan_machine_names.append(member)
            else:
                for name in _plc_nested_machine_names(document):
                    key = name.casefold()
                    if key and key not in plan_names_seen:
                        plan_names_seen[key] = name
                        plan_machine_names.append(name)

    planned_production_seconds = sum(
        max(
            0,
            int((window["end"] - window["start"]).total_seconds())
            - BREAK_SECONDS_PER_SHIFT,
        )
        for window in selected_windows
    )
    plan_cache_data = "\0".join(
        [
            str(plant_code),
            str(get_cycle_setup_plan_cache_version(plant_code)),
            str(planned_production_seconds),
            *sorted(
                (name.casefold() for name in plan_machine_names),
            ),
        ]
    )
    plan_cache_key = (
        "plc-cycle-plan:v2:"
        + hashlib.sha256(plan_cache_data.encode("utf-8")).hexdigest()
    )
    plan_start = perf_counter()
    planned_qty_by_machine = cache.get(plan_cache_key)
    plan_cache_hit = planned_qty_by_machine is not None
    if planned_qty_by_machine is None:
        planned_qty_by_machine = get_cycle_setup_plan_qty_map(
            db,
            plan_machine_names,
            plant_code,
            shifts=shifts,
            production_seconds=planned_production_seconds,
        )
        cache.set(plan_cache_key, planned_qty_by_machine, timeout=300)
    plan_seconds = perf_counter() - plan_start
    logger.info(
        "PLC plan target lookup | machines=%s cache_hit=%s time=%.3fs",
        len(plan_machine_names),
        plan_cache_hit,
        plan_seconds,
    )

    oee_machines = (
        plan_machine_names
        if selected_group and selected_group == "__all__"
        else (selected_machine_names or plan_machine_names)
    )
    oee_start = selected_windows[0]["start"] if selected_windows else None
    oee_end = selected_windows[-1]["end"] if selected_windows else None
    oee_timing_start = perf_counter()
    oee_values = _plc_calculate_oee(
        db,
        plant_code,
        oee_machines,
        oee_start,
        oee_end,
        selected_windows,
    )
    oee_seconds = perf_counter() - oee_timing_start

    normalized_planned_qty_by_machine = {
        str(machine_name).strip().casefold(): count
        for machine_name, count in planned_qty_by_machine.items()
        if str(machine_name).strip()
    }

    logger.info(
        "PLC production count completed | " "windows=%s machines=%s time=%.3fs",
        len(selected_windows),
        len(normalized_machine_data_counts),
        count_seconds,
    )

    # --------------------------------------------------
    # SHIFT CONFIG
    # --------------------------------------------------

    shift_config = {
        "filter": selected_shift,
        "business_windows": business_windows,
        "options": shift_options,
        "current_shift": current_shift,
        "shift_schedule": shift_schedule,
        "production_day_start_time": production_day_start.strftime("%H:%M"),
        "production_day_end_time": production_day_end.strftime("%H:%M"),
        "production_day_seconds": int(
            (production_day_end - production_day_start).total_seconds()
        ),
        "period": period,
        "machine_data_counts": normalized_machine_data_counts,
        "machine_options": opc_machine_options,
        "selected_windows": selected_windows,
        "planned_qty_by_machine": normalized_planned_qty_by_machine,
        "counter_shift_letter": counter_shift_letter,
        "machine_status_config": machine_status_config,
        "selected_customer_scope": selected_customer_scope,
        "selected_customer_machine_names": selected_customer_machine_names,
        "oee": oee_values,
    }

    # --------------------------------------------------
    # BUILD DASHBOARD PAYLOAD
    # --------------------------------------------------

    payload_start = perf_counter()

    payload = _plc_snapshot_dashboard_payload(
        snapshots,
        selected_day.strftime("%Y-%m-%d"),
        selected_machine,
        selected_end_day.strftime("%Y-%m-%d"),
        shift_config,
    )
    master_status = _plc_master_status_summary(
        db,
        plant_code,
        selected_line,
        master_documents,
    )
    payload["line_machine_status"] = _plc_selected_machine_status(
        db,
        selected_customer or selected_line,
        plant_code,
        selected_customer,
        selected_line,
        machine_info_documents,
    )
    payload["selected_customer_name"] = selected_customer or ""
    payload["connection_status"] = (
        f"{master_status['plc_online']}/{master_status['plc_total']}"
        if master_status["plc_total"]
        else "0/0"
    )
    payload["fresh_machines_count"] = master_status["plc_online"]
    payload["configured_machines_total"] = master_status["plc_total"]
    payload["cobo_total"] = master_status["cobo_total"]
    payload["cobo_active_count"] = master_status["cobo_online"]
    payload["cobo_offline_count"] = master_status["cobo_offline"]
    payload["cobo_configured_active_count"] = master_status["cobo_active"]
    payload["selected_line_name"] = selected_line

    payload_seconds = perf_counter() - payload_start

    # --------------------------------------------------
    # PERFORMANCE LOG
    # --------------------------------------------------

    total_seconds = perf_counter() - total_start

    logger.info(
        "PLC DASHBOARD PERFORMANCE | "
        "Plant=%s | Machine=%s | "
        "Snapshots=%s | Mongo=%.3fs | "
        "ProductionCounts=%.3fs | "
        "Plan=%.3fs | "
        "OEE=%.3fs | "
        "Payload=%.3fs | Shift=%.3fs | DBSetup=%.3fs | "
        "Total=%.3fs",
        plant_code,
        selected_machine,
        len(snapshots),
        mongo_seconds,
        count_seconds,
        plan_seconds,
        oee_seconds,
        payload_seconds,
        shift_seconds,
        db_connect_seconds,
        total_seconds,
    )

    payload["performance"] = {
        "cache_hit": False,
        "snapshots": len(snapshots),
        "mongo_snapshot_seconds": round(mongo_seconds, 3),
        "production_count_seconds": round(count_seconds, 3),
        "plan_seconds": round(plan_seconds, 3),
        "oee_seconds": round(oee_seconds, 3),
        "payload_seconds": round(payload_seconds, 3),
        "shift_seconds": round(shift_seconds, 3),
        "db_setup_seconds": round(db_connect_seconds, 3),
        "total_seconds": round(total_seconds, 3),
        "json_bytes": len(
            json.dumps(payload, default=str, separators=(",", ":")).encode("utf-8")
        ),
    }
    return payload


plc_snapshot_dashboard_status_api = plc_dashboard_sections.make_section_view(
    _plc_get_plc_payload,
    "status",
)
plc_snapshot_dashboard_kpis_api = plc_dashboard_sections.make_section_view(
    _plc_get_plc_payload,
    "kpis",
)
plc_snapshot_dashboard_hourly_api = plc_dashboard_sections.make_section_view(
    _plc_get_plc_payload,
    "hourly",
)
plc_snapshot_dashboard_shift_api = plc_dashboard_sections.make_section_view(
    _plc_get_plc_payload,
    "shift",
)
plc_snapshot_dashboard_extra_api = plc_dashboard_sections.make_section_view(
    _plc_get_plc_payload,
    "extra",
)


@mongo_login_required
def plc_snapshot_dashboard(request):
    """Show PLC snapshot production metrics for the selected business date."""
    page_start = perf_counter()
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return redirect("signin")

    selected_line_name = (
        str(request.GET.get("line") or "").strip()
        or str(request.session.get("selected_line_name") or "").strip()
    )
    if selected_line_name:
        request.session["selected_line_name"] = selected_line_name

    production_date = _validated_production_date(request.GET.get("date"))
    end_date_param = request.GET.get("end_date")
    end_date = _validated_production_date(end_date_param) if end_date_param else None
    default_period = "custom" if request.GET.get("date") else "current"
    period = str(request.GET.get("period") or default_period).strip().casefold()
    if period not in (
        "current",
        "today",
        "yesterday",
        "7days",
        "month",
        "year",
        "custom",
    ):
        period = "current"
    shift_filter = "current" if period == "current" else request.GET.get("shift", "all")
    selected_machine = request.GET.get("machine") or "__all__"
    payload = {
        "production_date": production_date,
        "end_date": end_date or production_date,
        "period": period,
        "selected_machine": selected_machine,
        "selected_shift": shift_filter,
        "selected_line_name": selected_line_name,
        "machine_options": [],
        "shift_options": [{"value": "all", "label": "All Shifts"}],
        "machine_cards": [],
        "hourly_counts": [],
        "hourly_labels": [],
        "cycle_trend": [],
        "current_shift_table": [],
        "previous_shift_table": [],
        "shift_chart": {
            "labels": ["Shift A", "Shift B", "Shift C"],
            "values": [0, 0, 0],
        },
        "production_summary": {
            "total_output": None,
            "finished_tray": None,
            "tray_quantity": None,
            "target": None,
            "remaining": None,
        },
        "oee": {
            "oee": None,
            "availability": None,
            "performance": None,
            "quality": None,
        },
        "cobot_cycle": {
            "average": None,
            "data_available": False,
            "operations": {},
        },
        "cobot_performance": {
            "loading_unloading_seconds": None,
        },
        "machine": None,
        "actual_cycle_time": None,
        "planned_cycle_time": None,
        "total_runtime": None,
        "total_idle": None,
        "plc_signals": {
            "tray_plan": None,
            "shift_active": None,
            "cobot_auto": None,
            "cobot_error": None,
        },
        "current_shift": None,
        "connection_status": "Unavailable",
        "fresh_machines_count": 0,
        "configured_machines_total": 0,
        "selected_line_status": {"total": 0, "online": 0, "offline": 0, "running": 0},
        "cobo_active_count": 0,
        "cobo_offline_count": 0,
        "snapshot_age_seconds": None,
        "has_data": False,
        "source": "",
        "plc_ip": "",
        "last_update": "Loading live data...",
    }

    response = render(
        request,
        "plc_snapshot_dashboard.html",
        {
            "dashboard": payload,
            "selected_line_name": selected_line_name,
            "load_error": False,
            "skip_inline_style_vendors": True,
        },
    )
    page_seconds = perf_counter() - page_start
    response["Server-Timing"] = f"initial;dur={page_seconds * 1000:.1f}"
    response["X-PLC-Initial-Seconds"] = f"{page_seconds:.3f}"
    response["Cache-Control"] = "no-store"
    return response


@mongo_login_required
@require_GET
def plc_snapshot_dashboard_api(request):
    """Return the full dashboard payload (backward-compatible aggregate endpoint)."""
    started_at = perf_counter()
    (
        plant_code,
        production_date,
        end_date,
        shift_filter,
        period,
        error_response,
    ) = plc_dashboard_sections.parse_snapshot_request(request)
    if error_response is not None:
        return error_response

    selected_machine = request.GET.get("machine") or "__all__"
    selected_line = (
        str(request.GET.get("line") or "").strip()
        or str(request.session.get("selected_line_name") or "").strip()
    )
    selected_customer = get_selected_customer_for_user(request)
    try:
        payload = _plc_get_plc_payload(
            plant_code,
            production_date,
            selected_machine,
            end_date,
            shift_filter,
            period,
            section="aggregate",
            selected_line=selected_line,
            selected_customer=selected_customer,
        )
    except PayloadLockTimeout:
        logger.warning(
            "PLC aggregate busy (lock wait timeout) | plant=%s machine=%s",
            plant_code,
            selected_machine,
        )
        response = JsonResponse(
            {
                "success": False,
                "error": "Dashboard is still loading. Please retry.",
                "busy": True,
            },
            status=503,
        )
        response["Retry-After"] = "2"
        response["Cache-Control"] = "no-store"
        return response
    except Exception:
        logger.exception("PLC snapshot API query failed for plant %s", plant_code)
        return JsonResponse(
            {"success": False, "error": "Could not load PLC snapshot data."},
            status=503,
        )

    payload["selected_line_name"] = selected_line
    payload["refreshed_at"] = datetime.now(PLANT_TIMEZONE).isoformat()
    response = JsonResponse({"success": True, "dashboard": payload})
    api_seconds = perf_counter() - started_at
    response["Server-Timing"] = f"api;dur={api_seconds * 1000:.1f}"
    payload_performance = payload.get("performance") or {}
    response["X-PLC-Server-Seconds"] = str(
        payload_performance.get("total_seconds", round(api_seconds, 3))
    )
    response["Cache-Control"] = "no-store"
    return response
