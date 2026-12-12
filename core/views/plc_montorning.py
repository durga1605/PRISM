import math
import re
from bisect import bisect_right
from datetime import datetime, timedelta, timezone

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.mbd_cycle_utils import parse_hhmmss_to_seconds
from core.mongo_connection import get_db_connection_machine
from core.utility.shift_utils import ShiftConfigurationError
from core.views.line_monitoring import (
    PLANT_TIMEZONE,
    _coerce_bool,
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


def _plc_add_hourly_production(hourly_counts, machine_rows, business_windows):
    """Accumulate per-machine counter deltas into configured hour buckets."""
    previous_counts = {}
    for timestamp, machine_name, metrics, _ in machine_rows:
        machine_key = machine_name.casefold()
        current_count = _safe_int(metrics.get("production_count"))
        previous_count = previous_counts.get(machine_key)
        count_delta = (
            current_count
            if previous_count is None or current_count < previous_count
            else current_count - previous_count
        )
        if business_windows:
            for window in business_windows:
                if window["chart_start"] <= timestamp < window["chart_end"]:
                    bucket_index = bisect_right(window["bucket_edges"], timestamp) - 1
                    if 0 <= bucket_index < len(hourly_counts):
                        hourly_counts[bucket_index] += max(count_delta, 0)
                    break
        else:
            hourly_counts[timestamp.hour] += max(count_delta, 0)
        previous_counts[machine_key] = current_count


def _plc_machine_rows(timed_documents, selected_machine):
    """Return one or all machines' valid snapshot rows in timestamp order."""
    rows = []
    for timestamp, document in timed_documents:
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
    selected_day = datetime.strptime(production_date, "%Y-%m-%d").date()
    selected_end_day = (
        datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else selected_day
    )
    selected_end_day = max(selected_end_day, selected_day)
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
        for machine_name in _plc_nested_machine_names(document):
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
                _plc_nested_value(loading, loading_key) if loading_key else None
            )
            running_value = _plc_nested_value(
                running, f"{machine_name} - RUNNING TIMER"
            )
            machines[machine_name] = {
                "machine_name": machine_name,
                "production_count": _plc_display_number(
                    _plc_nested_value(counters, "SHIFT - A,B,C - TOTAL OUTPUT QTY")
                ),
                "run_time_seconds": _plc_timer_seconds(running_value),
                "idle_time_seconds": None,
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
                "loading_unloading_duration": loading_reading,
                "loading_unloading_seconds": _plc_timer_seconds(loading_reading),
            }
        normalized_documents.append(
            {
                **document,
                "source": document.get("source") or "plc_monitoring",
                "machines": machines,
                "_nested_plc": document,
            }
        )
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
    for timestamp, document in timed_documents:
        for machine_key, metrics in document["machines"].items():
            if not isinstance(metrics, dict):
                continue
            machine_name = _snapshot_machine_name(machine_key, metrics)
            if machine_name:
                machines_by_key.setdefault(machine_name.casefold(), machine_name)
    machine_options = sorted(machines_by_key.values(), key=str.casefold)
    requested_machine = str(selected_machine or "").strip()
    if requested_machine.casefold() == "__all__":
        selected_machine = "__all__"
    else:
        selected_machine = next(
            (
                machine_name
                for machine_name in machine_options
                if machine_name.casefold() == requested_machine.casefold()
            ),
            "__all__",
        )

    if business_windows:
        first_bucket_edges = business_windows[0]["bucket_edges"]
        hourly_labels = [edge.strftime("%H:%M") for edge in first_bucket_edges[:-1]]
    else:
        hourly_labels = [f"{hour:02d}:00" for hour in range(24)]
    hourly_counts = [0] * len(hourly_labels)
    machine_rows = _plc_machine_rows(timed_documents, selected_machine)
    _plc_add_hourly_production(hourly_counts, machine_rows, business_windows)
    cycle_trend, latest_by_machine = _plc_machine_history(machine_rows)

    machine = None
    if latest_by_machine:
        latest_rows = list(latest_by_machine.values())
        latest_timestamp, _, latest_metrics, _ = max(
            latest_rows, key=lambda row: row[0]
        )
        total_production = sum(
            _safe_int(metrics.get("production_count"))
            for _, _, metrics, _ in latest_rows
        )
        runtime = sum(
            _snapshot_number(metrics.get("run_time_seconds"))
            for _, _, metrics, _ in latest_rows
        )
        idle = sum(
            _snapshot_number(metrics.get("idle_time_seconds"))
            for _, _, metrics, _ in latest_rows
        )
        cycle_times = [
            _snapshot_number(metrics.get("cycle_time_seconds"))
            for _, _, metrics, _ in latest_rows
        ]
        cycle_times = [value for value in cycle_times if value > 0]
        cycle_time = round(sum(cycle_times) / len(cycle_times), 2) if cycle_times else 0
        busy = any(
            _coerce_bool(metrics.get("cnc_busy")) for _, _, metrics, _ in latest_rows
        )
        stopped = all(
            _coerce_bool(metrics.get("cnc_stop")) for _, _, metrics, _ in latest_rows
        )
        error = any(
            _coerce_bool(metrics.get("cnc_error")) for _, _, metrics, _ in latest_rows
        )
        job_complete = all(
            _coerce_bool(metrics.get("cnc_job_complete"))
            for _, _, metrics, _ in latest_rows
        )
        alarm_count = sum(
            _safe_int(metrics.get("alarm_count")) for _, _, metrics, _ in latest_rows
        )
        machine_label = (
            "All Machines" if selected_machine == "__all__" else latest_rows[0][1]
        )
        if error:
            status, status_class = "Alarm", "alarm"
        elif stopped:
            status, status_class = "Stopped", "stopped"
        elif busy:
            status, status_class = "Running", "running"
        else:
            status, status_class = "Idle", "idle"
        total_time = runtime + idle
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
                round(runtime / total_time * 100, 1) if total_time > 0 else 0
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
        else 0
    )

    nested_latest = next(
        (
            document.get("_nested_plc")
            for _, document in reversed(timed_documents)
            if isinstance(document.get("_nested_plc"), dict)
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
    }
    current_shift_table = []
    previous_shift_table = []
    shift_chart = {"labels": ["Shift A", "Shift B", "Shift C"], "values": [0, 0, 0]}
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
        current = nested_data.get("CURRENT DAY SHIFT COUNTERS") or {}
        previous = nested_data.get("PRIVOUS DAY SHIFT COUNTERS") or {}
        status_data = nested_data.get("CNC STATUS SINGAL") or {}
        running_data = nested_data.get("MACHINE RUNNING TIME") or {}
        loading_data = nested_data.get("Cobot - Loading and unloading Time") or {}

        def plc_int(section, key):
            number = _plc_display_number(_plc_nested_value(section, key))
            return int(number) if number is not None else None

        tray_values = [
            plc_int(current, f"SHIFT - {shift} - TRAY QTY") for shift in ("A", "B", "C")
        ]
        shift_outputs = [
            plc_int(current, f"SHIFT - {shift} - TOTAL OUTPUT QTY")
            for shift in ("A", "B", "C")
        ]
        tray_total = (
            sum(tray_values)
            if all(value is not None for value in tray_values)
            else None
        )
        current_shift_table = [
            {
                "shift": shift,
                "tray": tray_values[index],
                "output": shift_outputs[index],
            }
            for index, shift in enumerate(("A", "B", "C"))
        ]
        current_shift_table.append(
            {
                "shift": "Total",
                "tray": tray_total,
                "output": plc_int(current, "SHIFT - A,B,C - TOTAL OUTPUT QTY"),
            }
        )
        previous_shift_table = [
            {
                "shift": shift,
                "tray": plc_int(previous, f"SHIFT - {shift} - TRAY QTY"),
                "output": plc_int(previous, f"SHIFT - {shift} - TOTAL OUTPUT QTY"),
            }
            for shift in ("A", "B", "C")
        ]
        previous_shift_table.append(
            {
                "shift": "Total",
                "tray": None,
                "output": plc_int(previous, "SHIFT - A,B,C - TOTAL OUTPUT QTY"),
            }
        )
        production_summary = {
            "total_output": plc_int(current, "SHIFT - A,B,C - TOTAL OUTPUT QTY"),
            "finished_tray": plc_int(current, "FINISHED JOB ON OUTPUT TRAY QTY"),
            "tray_quantity": tray_total,
        }
        shift_chart = {
            "labels": ["Shift A", "Shift B", "Shift C"],
            "values": [value if value is not None else 0 for value in shift_outputs],
        }

        selected_names = [
            name
            for name in machine_options
            if selected_machine == "__all__"
            or name.casefold() == selected_machine.casefold()
        ]
        for machine_name in selected_names:
            busy = _plc_nested_signal(
                _plc_nested_value(status_data, f"{machine_name} - BUSY")
            )
            error = _plc_nested_signal(
                _plc_nested_value(status_data, f"{machine_name} - ERROR")
            )
            estop = _plc_nested_signal(
                _plc_nested_value(status_data, f"{machine_name} - ESTOP")
            )
            completed = _plc_nested_signal(
                _plc_nested_value(status_data, f"{machine_name} - JOB COMPLETED")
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
            running_value = _plc_nested_value(
                running_data, f"{machine_name} - RUNNING TIMER"
            )
            loading_key = (
                next(
                    (
                        key
                        for key in loading_data
                        if str(key)
                        .strip()
                        .casefold()
                        .startswith(machine_name.casefold())
                    ),
                    None,
                )
                if isinstance(loading_data, dict)
                else None
            )
            loading_value = (
                _plc_nested_value(loading_data, loading_key) if loading_key else None
            )
            machine_cards.append(
                {
                    "machine_name": machine_name,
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
                {"machine_name": machine_name, "cycle_time": None}
            )

        cobot_operations = {}
        for machine_name in selected_names:
            loading_key = (
                next(
                    (
                        key
                        for key in loading_data
                        if str(key)
                        .strip()
                        .casefold()
                        .startswith(machine_name.casefold())
                    ),
                    None,
                )
                if isinstance(loading_data, dict)
                else None
            )
            value = (
                _plc_nested_value(loading_data, loading_key) if loading_key else None
            )
            cobot_operations[f"machine_{machine_name}"] = {
                "label": f"{machine_name} Machine Loading/Unloading",
                "value": _plc_timer_seconds(value),
            }
        for key, label in (
            ("job_pick_op10", "JOB PICK TO OP 10 BEFORE LOADING"),
            ("op10_op20", "OP 10 UNLOADING TO OP20 BEFORE LOADING"),
            ("op20_home", "OP20 UNLOADING TO COBOT HOME POSITION"),
        ):
            cobot_operations[key] = {
                "label": label.title(),
                "value": _plc_timer_seconds(_plc_nested_value(loading_data, label)),
            }

        tray_plan_data = nested_data.get("TRAY COUNTERS") or {}
        active_bits = nested_data.get("SHIFT ACTIVE BITS") or {}
        cobot_signals = nested_data.get("COBOT READY / ERROR SIGNAL") or {}
        plc_signals = {
            "tray_plan": _plc_nested_signal(
                _plc_nested_value(tray_plan_data, "TRAY PLAN")
            ),
            "shift_active": _plc_nested_signal(_plc_nested_value(active_bits, "1")),
            "cobot_auto": _plc_nested_signal(
                _plc_nested_value(cobot_signals, "COBOT IN AUTO MODE")
            ),
            "cobot_error": _plc_nested_signal(
                _plc_nested_value(cobot_signals, "COBOT IN ERROR MODE")
            ),
        }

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

    payload = {
        "production_date": production_date,
        "end_date": end_date or production_date,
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
            "average": None,
            "data_available": False,
            "operations": cobot_operations,
        },
        "machine_cycle_rows": machine_cycle_rows,
        "plc_signals": plc_signals,
        "total_production": machine["production_count"] if machine else 0,
        "average_cycle_time": average_cycle_time,
        "total_runtime": machine["run_time_seconds"] if machine else 0,
        "total_idle": machine["idle_time_seconds"] if machine else 0,
        "cycle_trend": cycle_trend,
        "hourly_counts": hourly_counts,
        "hourly_labels": hourly_labels,
        "shift_options": shift_options or [],
        "selected_shift": str(shift_filter or "all"),
        "source": machine["source"] if machine else "",
        "plc_ip": machine["plc_ip"] if machine else "",
        "last_update": nested_last_update
        or (
            datetime.fromisoformat(machine["snapshot_time"]).strftime(
                "%d-%b-%Y %H:%M:%S"
            )
            if machine
            else ""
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


def _plc_nested_value(section, key):
    """Return a PLC value only when a wrapped reading has Good status."""
    if not isinstance(section, dict):
        return None
    expected = re.sub(r"[^A-Z0-9]", "", str(key).upper())
    reading = next(
        (
            value
            for name, value in section.items()
            if re.sub(r"[^A-Z0-9]", "", str(name).upper()) == expected
        ),
        None,
    )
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
        for key in section:
            match = re.match(r"^(.+?)\s+-\s+", str(key or "").strip())
            if match:
                names.add(match.group(1).strip())
    loading = data.get("Cobot - Loading and unloading Time")
    if isinstance(loading, dict):
        for key in loading:
            match = re.match(
                r"^(.+?)\s+-\s+Machine$", str(key or "").strip(), re.IGNORECASE
            )
            if match:
                names.add(match.group(1).strip())
    if not names:
        machine_name = str(document.get("machine_name") or "").strip()
        names.update(name.strip() for name in machine_name)
    return sorted(names, key=str.casefold)


def _load_plc_snapshot_dashboard(
    plant_code,
    production_date,
    selected_machine=None,
    end_date=None,
    shift_filter="all",
):
    """Fetch PLC snapshots and apply configured shift-aligned business windows."""
    selected_day = datetime.strptime(production_date, "%Y-%m-%d").date()
    selected_end_day = (
        datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else selected_day
    )
    selected_end_day = max(selected_end_day, selected_day)
    db = get_db_connection_machine(plant_code)
    shifts = _configured_working_shifts(db, plant_code)
    shift_options = [{"value": "all", "label": "All Shifts"}]
    shift_options.extend(
        {
            "value": str(shift["display_order"]),
            "label": (f'{shift["name"]} ({shift["start_time"]}–{shift["end_time"]})'),
        }
        for shift in shifts
    )
    requested_shift = str(shift_filter or "all").strip().casefold()
    if requested_shift in ("all", "fullday"):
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

    business_windows = []
    current_day = selected_day
    while current_day <= selected_end_day:
        day_text = current_day.strftime("%Y-%m-%d")
        full_start_naive, full_end_naive = _shift_window_bounds("all", day_text, shifts)
        if selected_shift == "all":
            chart_start_naive, chart_end_naive = (
                full_start_naive,
                full_end_naive,
            )
        else:
            chart_start_naive, chart_end_naive = _shift_window_bounds(
                selected_shift, day_text, shifts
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
                "bucket_edges": _plc_hour_bucket_edges(chart_start, chart_end),
            }
        )
        current_day += timedelta(days=1)

    query_start = business_windows[0]["full_start"]
    query_end = business_windows[-1]["full_end"]
    query_start_text = query_start.strftime("%Y-%m-%dT%H:%M:%S")
    query_end_text = query_end.strftime("%Y-%m-%dT%H:%M:%S")
    query = {
        "$or": [
            {
                "timestamp_ist": {
                    "$gte": query_start_text,
                    "$lt": query_end_text,
                }
            },
        ]
    }
    projection = {
        "_id": 1,
        "timestamp_ist": 1,
        "machine_name": 1,
        "data": 1,
        "source": 1,
        "plc_ip": 1,
        "machines": 1,
    }
    # logger.info(
    #     "PLC SNAPSHOT DEBUG | Plant=%s | Start=%s | End=%s | Shift=%s",
    #     plant_code,
    #     production_date,
    #     selected_end_day,
    #     selected_shift,
    # )

    # logger.info(
    #     "PLC SNAPSHOT DEBUG | Mongo Query=%s",
    #     query,
    # )

    snapshots = list(db["plc_monitoring"].find(query, projection))

    # print("plc_snapshot_dashboard | Records Found=%s", snapshots)

    # logger.info(
    #     "PLC SNAPSHOT DEBUG | Records Found=%s",
    #     len(snapshots),
    # )

    # if snapshots:
    #     logger.info(
    #         "PLC SNAPSHOT DEBUG | Latest Record=%s",
    #         snapshots[-1].get("timestamp_ist") or snapshots[-1].get("timestamp"),
    #     )
    # else:
    #     logger.warning("PLC SNAPSHOT DEBUG | No records found in selected time window.")
    shift_config = {
        "filter": selected_shift,
        "business_windows": business_windows,
        "options": shift_options,
    }
    return _plc_snapshot_dashboard_payload(
        snapshots,
        production_date,
        selected_machine,
        selected_end_day.strftime("%Y-%m-%d"),
        shift_config,
    )


@mongo_login_required
def plc_snapshot_dashboard(request):
    """Show PLC snapshot production metrics for the selected business date."""
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return redirect("signin")

    production_date = _validated_production_date(request.GET.get("date"))
    end_date_param = request.GET.get("end_date")
    end_date = _validated_production_date(end_date_param) if end_date_param else None
    shift_filter = request.GET.get("shift", "all")
    try:
        payload = _load_plc_snapshot_dashboard(
            plant_code,
            production_date,
            request.GET.get("machine"),
            end_date,
            shift_filter,
        )
    except Exception:
        # logger.exception("PLC snapshot dashboard query failed for plant %s", plant_code)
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

    try:
        payload = _load_plc_snapshot_dashboard(
            plant_code,
            production_date,
            request.GET.get("machine"),
            end_date,
            request.GET.get("shift", "all"),
        )
    except Exception:
        # logger.exception("PLC snapshot API query failed for plant %s", plant_code)
        response = JsonResponse(
            {"success": False, "error": "Could not load PLC snapshot data."},
            status=503,
        )
    else:
        payload["refreshed_at"] = datetime.now(PLANT_TIMEZONE).isoformat()
        response = JsonResponse({"success": True, "dashboard": payload})
    response["Cache-Control"] = "no-store"
    return response
