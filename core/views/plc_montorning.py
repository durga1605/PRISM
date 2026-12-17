import hashlib
import logging
import math
import re
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from time import perf_counter

from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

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
from core.views.line_monitoring import (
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
from core.views.mainviews import mongo_login_required

logger = logging.getLogger(__name__)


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

    for timestamp, machine_name, metrics, _ in machine_rows:
        if metrics.get("production_count") is None:
            continue
        machine_key = machine_name.casefold()
        current_count = _safe_int(metrics.get("production_count"))
        previous_count = previous_counts.get(machine_key)
        previous_counts[machine_key] = current_count
        if previous_count is None:
            continue
        count_delta = (
            current_count
            if current_count < previous_count
            else current_count - previous_count
        )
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
                        if hourly_counts[bucket_index] is None:
                            hourly_counts[bucket_index] = 0
                        hourly_counts[bucket_index] += max(count_delta, 0)
        else:
            if hourly_counts[timestamp.hour] is None:
                hourly_counts[timestamp.hour] = 0
            hourly_counts[timestamp.hour] += max(count_delta, 0)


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
    return {
        "machine_name": machine_name,
        "production_count": None,
        "run_time_seconds": _plc_timer_seconds(running_value),
        "idle_time_seconds": None,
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
        "prev_tray_total": applicable("prev_tray_day_total", "prev_tray_by_shift"),
        "prev_output_total": applicable(
            "prev_output_day_total", "prev_output_by_shift"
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
            grouped_member_keys.update(name.casefold() for name in members)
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

    machine_options = sorted(
        machines_by_key.values(),
        key=str.casefold,
    )

    requested_machine = str(selected_machine or "").strip()

    if requested_machine.casefold() == "__all__":
        selected_machine = "__all__"
    else:
        selected_machine = next(
            (
                name
                for name in machine_options
                if name.casefold() == requested_machine.casefold()
            ),
            "__all__",
        )

    selected_machine_is_group_member = (
        selected_machine != "__all__"
        and selected_machine.casefold() in grouped_member_keys
        and selected_machine.casefold() not in opc_group_members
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

    _plc_add_hourly_production(
        hourly_counts,
        machine_rows,
        business_windows,
    )

    period_production = _plc_production_total(
        machine_rows,
        business_windows,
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

    oee = {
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

            machine_cards.append(
                {
                    "machine_name": machine_name,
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

    production_summary["total_output"] = (
        None if selected_machine_is_group_member else period_production
    )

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
    connection_status = "Unavailable"

    if machine:
        snapshot_datetime = datetime.fromisoformat(machine["snapshot_time"])

        snapshot_datetime = _plc_plant_datetime(snapshot_datetime)

        snapshot_age_seconds = (
            datetime.now(PLANT_TIMEZONE) - snapshot_datetime
        ).total_seconds()

        connection_status = "Online" if -30 <= snapshot_age_seconds <= 45 else "Stale"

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
        "average_cycle_time": average_cycle_time,
        "total_runtime": (machine["run_time_seconds"] if machine else None),
        "total_idle": (machine["idle_time_seconds"] if machine else None),
        "cycle_trend": cycle_trend,
        "hourly_counts": hourly_counts,
        "hourly_labels": hourly_labels,
        "shift_options": shift_options or [],
        "selected_shift": str(shift_filter or "all"),
        "current_shift": shift_config.get("current_shift"),
        "connection_status": connection_status,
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


# from pprint import pformat


def _load_plc_snapshot_dashboard(
    plant_code,
    production_date,
    selected_machine=None,
    end_date=None,
    shift_filter="all",
    period="custom",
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

    # --------------------------------------------------
    # SHIFT CONFIGURATION
    # --------------------------------------------------

    shift_cache_key = plc_dashboard_shift_cache_key(plant_code)
    shifts = cache.get(shift_cache_key)
    if shifts is None:
        shifts = _configured_working_shifts(db, plant_code)
        cache.set(shift_cache_key, shifts, timeout=60)

    current_shift = _plc_current_shift(shifts)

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

    snapshots = list(db["plc_monitoring"].find(query, projection).batch_size(500))

    mongo_seconds = perf_counter() - mongo_start

    logger.info(
        "PLC snapshot query completed | documents=%s time=%.3fs",
        len(snapshots),
        mongo_seconds,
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

    if selected_group and selected_group != "__all__":
        # Selected OPC group or individual machine
        plan_machine_names = selected_machine_names or []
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
        "plc-cycle-plan:v1:"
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
        "period": period,
        "machine_data_counts": normalized_machine_data_counts,
        "selected_windows": selected_windows,
        "planned_qty_by_machine": normalized_planned_qty_by_machine,
        "counter_shift_letter": counter_shift_letter,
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
        "Payload=%.3fs | Total=%.3fs",
        plant_code,
        selected_machine,
        len(snapshots),
        mongo_seconds,
        count_seconds,
        plan_seconds,
        payload_seconds,
        total_seconds,
    )

    return payload


@mongo_login_required
def plc_snapshot_dashboard(request):
    """Show PLC snapshot production metrics for the selected business date."""
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return redirect("signin")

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
    try:
        payload = _load_plc_snapshot_dashboard(
            plant_code,
            production_date,
            request.GET.get("machine"),
            end_date,
            shift_filter,
            period,
        )
    except Exception:
        logger.exception("PLC snapshot dashboard query failed for plant %s", plant_code)
        response = render(
            request,
            "LineMonitoring/plc_snapshot_dashboard.html",
            {
                "dashboard": {
                    "production_date": production_date,
                    "machines": [],
                    "hourly_counts": [],
                    "has_data": False,
                },
                "load_error": True,
                "skip_inline_style_vendors": True,
            },
            status=503,
        )
        response["Cache-Control"] = "no-store"
        return response

    response = render(
        request,
        "LineMonitoring/plc_snapshot_dashboard.html",
        {
            "dashboard": payload,
            "load_error": False,
            "skip_inline_style_vendors": True,
        },
    )
    response["Cache-Control"] = "no-store"
    return response


@mongo_login_required
@require_GET
def plc_snapshot_dashboard_api(request):
    """Return fresh metrics for one machine and business date."""
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return JsonResponse(
            {"success": False, "error": "Plant is not selected."},
            status=400,
        )

    raw_date = (request.GET.get("date") or "").strip()
    production_date = raw_date or datetime.now(PLANT_TIMEZONE).strftime("%Y-%m-%d")
    try:
        parsed_date = datetime.strptime(production_date, "%Y-%m-%d")
    except ValueError:
        return JsonResponse(
            {"success": False, "error": "Date must use YYYY-MM-DD format."},
            status=400,
        )
    if parsed_date.strftime("%Y-%m-%d") != production_date:
        return JsonResponse(
            {"success": False, "error": "Date must use YYYY-MM-DD format."},
            status=400,
        )

    raw_end_date = (request.GET.get("end_date") or "").strip()
    end_date = None
    if raw_end_date:
        try:
            parsed_end_date = datetime.strptime(raw_end_date, "%Y-%m-%d")
        except ValueError:
            return JsonResponse(
                {"success": False, "error": "End date must use YYYY-MM-DD format."},
                status=400,
            )
        if parsed_end_date.strftime("%Y-%m-%d") != raw_end_date:
            return JsonResponse(
                {"success": False, "error": "End date must use YYYY-MM-DD format."},
                status=400,
            )
        end_date = raw_end_date

    if end_date and end_date < production_date:
        return JsonResponse(
            {"success": False, "error": "End date cannot be earlier than start date."},
            status=400,
        )

    period = str(request.GET.get("period") or "custom").strip().casefold()
    if period not in (
        "current",
        "today",
        "yesterday",
        "7days",
        "month",
        "year",
        "custom",
    ):
        return JsonResponse(
            {"success": False, "error": "Unsupported dashboard period."},
            status=400,
        )
    shift_filter = "current" if period == "current" else request.GET.get("shift", "all")

    try:
        payload = _load_plc_snapshot_dashboard(
            plant_code,
            production_date,
            request.GET.get("machine"),
            end_date,
            shift_filter,
            period,
        )
    except Exception:
        logger.exception("PLC snapshot API query failed for plant %s", plant_code)
        response = JsonResponse(
            {"success": False, "error": "Could not load PLC snapshot data."},
            status=503,
        )
    else:
        payload["refreshed_at"] = datetime.now(PLANT_TIMEZONE).isoformat()
        response = JsonResponse({"success": True, "dashboard": payload})
    response["Cache-Control"] = "no-store"
    return response
