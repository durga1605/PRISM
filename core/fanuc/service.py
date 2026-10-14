"""Business logic orchestration for the FANUC monitoring dashboard."""

from collections import defaultdict
from datetime import timedelta

from django.conf import settings

from core.fanuc.repository import (
    get_downtime_events,
    get_fanuc_machines,
    get_live_machine_metrics,
    get_production_metrics,
)
from core.fanuc.utils.format import format_duration
from core.fanuc.utils.production_day import get_production_day_window
from core.fanuc.utils.shift import get_shift_windows
from core.fanuc.utils.timezone import get_ist_now, parse_iso


def _resolve_plant_code(plant_code=None):
    """Return effective plant code for FANUC queries."""
    if plant_code:
        return plant_code
    return getattr(settings, "FANUC_MTLINK_PLANT_CODE", "041")


def _parse_shift_window(shift):
    """Parse shift dict to (name, start_dt, end_dt, display_order)."""
    start_dt = parse_iso(shift.get("start"))
    end_dt = parse_iso(shift.get("end"))
    return (
        shift.get("name", ""),
        start_dt,
        end_dt,
        shift.get("display_order", 0),
    )


def _split_interval_to_shifts(event_start, event_end, shift_windows):
    """Yield (shift_name, overlap_seconds) tuples."""
    for name, shift_start, shift_end, _ in shift_windows:
        if shift_start is None or shift_end is None:
            continue
        overlap_start = max(event_start, shift_start)
        overlap_end = min(event_end, shift_end)
        if overlap_start < overlap_end:
            yield name, (overlap_end - overlap_start).total_seconds()


def _distribute_break(shift_windows, total_break_seconds):
    """Distribute break seconds evenly across shifts.

    Returns dict: shift_name -> break_seconds.
    """
    active = [s for s in shift_windows if s[1] is not None and s[2] is not None]
    if not active:
        return {}
    per_shift = total_break_seconds / len(active)
    return {name: per_shift for name, _, _, _ in active}


def _build_hourly_buckets(start_ist, end_ist):
    """Return list of (hour_start, hour_end) tuples for the production day."""
    buckets = []
    cursor = start_ist
    while cursor < end_ist:
        next_hour = cursor.replace(minute=0, second=0, microsecond=0) + timedelta(
            hours=1
        )
        bucket_end = min(next_hour, end_ist)
        buckets.append((cursor, bucket_end))
        cursor = bucket_end
    return buckets


def build_dashboard_payload(
    plant_code=None,
    cell_filter=None,
    reference_dt=None,
    machine_filter=None,
    shift_filter=None,
    customer_filter=None,
):
    """Build the full dashboard payload."""
    plant_code = _resolve_plant_code(plant_code)
    if reference_dt is None:
        reference_dt = get_ist_now()

    print("FANUC service build_dashboard_payload start plant_code=%s", plant_code)
    machines = get_fanuc_machines(
        plant_code,
        cell_filter=cell_filter,
        customer_filter=customer_filter,
    )
    if machine_filter:
        machines = [m for m in machines if m["machine_name"] == machine_filter]
    print("FANUC service build_dashboard_payload machines=%d", len(machines))
    fanuc_machines = [
        machine
        for machine in machines
        if str(machine.get("category") or "fanuc").strip().lower() == "fanuc"
    ]
    live_machines = [machine for machine in machines if machine not in fanuc_machines]
    machine_names = [m["machine_name"] for m in fanuc_machines]
    live_machine_names = [m["machine_name"] for m in live_machines]

    start_ist, end_ist = get_production_day_window(reference_dt, plant_code)
    daily_window_start, daily_window_end = start_ist, end_ist
    print(
        "FANUC service build_dashboard_payload production_window=%s -> %s",
        start_ist,
        end_ist,
    )
    production_date = start_ist.date() if start_ist else None
    shift_windows = get_shift_windows(production_date, plant_code)
    print("FANUC service build_dashboard_payload shifts=%d", len(shift_windows))
    all_parsed_shifts = [_parse_shift_window(s) for s in shift_windows]
    valid_shifts = [
        shift
        for shift in all_parsed_shifts
        if shift[1] is not None and shift[2] is not None
    ]
    if shift_filter:
        parsed_shifts = [shift for shift in valid_shifts if shift[0] == shift_filter]
        if not parsed_shifts:
            raise ValueError(f"Unknown FANUC shift: {shift_filter}")
    else:
        parsed_shifts = valid_shifts

    if parsed_shifts:
        start_ist = min(shift[1] for shift in parsed_shifts)
        end_ist = max(shift[2] for shift in parsed_shifts)
    else:
        start_ist, end_ist = get_production_day_window(reference_dt, plant_code)
    if shift_filter and parsed_shifts:
        production_start_ist = min(shift[1] for shift in parsed_shifts)
        production_end_ist = max(shift[2] for shift in parsed_shifts)
    else:
        production_start_ist = daily_window_start
        production_end_ist = daily_window_end

    now_ist = get_ist_now()
    if daily_window_start <= now_ist < daily_window_end:
        end_ist = min(end_ist, now_ist)
        production_end_ist = min(production_end_ist, now_ist)
    elif now_ist < daily_window_start:
        end_ist = start_ist
        production_end_ist = production_start_ist
    if end_ist < start_ist:
        end_ist = start_ist

    parsed_shifts = [
        (name, shift_start, min(shift_end, end_ist), display_order)
        for name, shift_start, shift_end, display_order in parsed_shifts
        if shift_start < end_ist and shift_start < shift_end
    ]
    production_shift_rows = parsed_shifts
    production_shift_windows = [
        (name, shift_start, shift_end)
        for name, shift_start, shift_end, _ in production_shift_rows
    ]
    scheduled_working_seconds = sum(
        max(0.0, (shift_end - shift_start).total_seconds())
        for _, shift_start, shift_end, _ in parsed_shifts
    )
    if not valid_shifts and start_ist is not None and end_ist is not None:
        scheduled_working_seconds = max(0.0, (end_ist - start_ist).total_seconds())
    planned_break_seconds = 0.0

    hourly_buckets = _build_hourly_buckets(production_start_ist, production_end_ist)
    downtime_events = get_downtime_events(plant_code, machine_names, start_ist, end_ist)
    print(
        "FANUC service build_dashboard_payload downtime_events=%d", len(downtime_events)
    )
    runtime_events, counts, hourly_counts, shift_production_counts = (
        get_production_metrics(
            plant_code,
            machine_names,
            production_start_ist,
            production_end_ist,
            hourly_buckets,
            production_shift_windows,
            runtime_end_ist=end_ist,
        )
    )
    live_metrics = get_live_machine_metrics(
        plant_code,
        live_machines,
        production_start_ist,
        production_end_ist,
        production_shift_windows,
    )
    for name in live_machine_names:
        metric = live_metrics.get(name, {})
        counts[name] = int(metric.get("parts") or 0)
        for event_time in metric.get("production_events", []):
            for index, (hour_start, hour_end) in enumerate(hourly_buckets):
                if hour_start <= event_time < hour_end:
                    hourly_counts[index] += 1
                    break
            for shift_name, shift_start, shift_end in production_shift_windows:
                if shift_start <= event_time < shift_end:
                    shift_production_counts[shift_name] = (
                        shift_production_counts.get(shift_name, 0) + 1
                    )
                    break
    print(
        "FANUC service build_dashboard_payload runtime_events=%d", len(runtime_events)
    )
    print("FANUC service build_dashboard_payload production_counts=%d", len(counts))

    machine_runtime_map = defaultdict(float)
    machine_downtime_map = defaultdict(float)
    machine_status_map = {}

    for event in runtime_events:
        machine_runtime_map[event["machine"]] += event["duration_seconds"]
        if event["machine"] not in machine_status_map:
            machine_status_map[event["machine"]] = "OPERATE"

    for event in downtime_events:
        machine_downtime_map[event["machine"]] += event["duration_seconds"]
        if event["machine"] not in machine_status_map:
            machine_status_map[event["machine"]] = event.get("value", "NO DATA")

    for name, metric in live_metrics.items():
        if metric.get("runtime_seconds") or metric.get("parts"):
            machine_status_map[name] = "OPERATE"

    machine_statuses = []
    for m in machines:
        name = m["machine_name"]
        runtime_secs = machine_runtime_map.get(name, 0.0)
        downtime_secs = machine_downtime_map.get(name, 0.0)
        live_metric = live_metrics.get(name)
        if live_metric is not None:
            runtime_secs = live_metric.get("runtime_seconds", runtime_secs)
            downtime_secs = live_metric.get("downtime_seconds", downtime_secs)
        current_status = machine_status_map.get(name, "NO DATA")

        machine_statuses.append(
            {
                "machine_name": name,
                "cell_id": m.get("cell_id", ""),
                "status": current_status,
                "scheduled_working_seconds": scheduled_working_seconds,
                "runtime_seconds": runtime_secs,
                "downtime_seconds": downtime_secs,
                "idle_seconds": 0.0,
                "parts": counts.get(name, 0),
            }
        )

    # Downtime aggregation
    shift_downtime = defaultdict(lambda: defaultdict(float))
    machine_downtime = defaultdict(float)
    reason_downtime = defaultdict(float)

    for event in downtime_events:
        event_start = event["start"]
        event_end = event["end"] or event_start
        reason = event.get("value", "UNKNOWN")

        for shift_name, overlap_secs in _split_interval_to_shifts(
            event_start, event_end, parsed_shifts
        ):
            shift_downtime[event["machine"]][shift_name] += overlap_secs
            machine_downtime[event["machine"]] += overlap_secs
            reason_downtime[reason] += overlap_secs

    for name, metric in live_metrics.items():
        machine_downtime[name] += metric.get("downtime_seconds", 0)
        for reason, seconds in metric.get("downtime_by_reason", {}).items():
            reason_downtime[reason] += seconds
        for shift_name, seconds in metric.get("downtime_by_shift", {}).items():
            shift_downtime[name][shift_name] += seconds

    # Runtime aggregation
    shift_runtime = defaultdict(lambda: defaultdict(float))
    machine_runtime = defaultdict(float)

    for event in runtime_events:
        event_start = event["start"]
        event_end = event["end"] or event_start

        for shift_name, overlap_secs in _split_interval_to_shifts(
            event_start, event_end, parsed_shifts
        ):
            shift_runtime[event["machine"]][shift_name] += overlap_secs
            machine_runtime[event["machine"]] += overlap_secs

    for name, metric in live_metrics.items():
        machine_runtime[name] += metric.get("runtime_seconds", 0)
        for shift_name, seconds in metric.get("runtime_by_shift", {}).items():
            shift_runtime[name][shift_name] += seconds

    # Apply calculated runtime/downtime to machines
    for item in machine_statuses:
        name = item["machine_name"]
        item["runtime_seconds"] = machine_runtime.get(name, item["runtime_seconds"])
        item["downtime_seconds"] = machine_downtime.get(name, item["downtime_seconds"])
        item["idle_seconds"] = max(
            0.0,
            scheduled_working_seconds
            - item["runtime_seconds"]
            - item["downtime_seconds"],
        )

    # Shift summary
    shift_summary = []
    for name, shift_start, shift_end, display_order in parsed_shifts:
        if shift_start is None or shift_end is None or shift_start >= shift_end:
            continue
        elapsed = (shift_end - shift_start).total_seconds()
        break_secs = 0.0
        scheduled = elapsed

        shift_runtime_total = 0.0
        shift_downtime_total = 0.0
        for item in machine_statuses:
            shift_runtime_total += shift_runtime.get(item["machine_name"], {}).get(
                name, 0.0
            )
            shift_downtime_total += shift_downtime.get(item["machine_name"], {}).get(
                name, 0.0
            )

        shift_idle = max(0.0, scheduled - shift_runtime_total - shift_downtime_total)

        shift_summary.append(
            {
                "name": name,
                "display_order": display_order,
                "start": shift_start.isoformat(),
                "end": shift_end.isoformat(),
                "elapsed_seconds": elapsed,
                "break_seconds": break_secs,
                "scheduled_working_seconds": scheduled,
                "runtime_seconds": shift_runtime_total,
                "downtime_seconds": shift_downtime_total,
                "idle_seconds": shift_idle,
            }
        )

    # Hourly production
    hourly_production = []
    for (hour_start, hour_end), quantity in zip(hourly_buckets, hourly_counts):
        hourly_production.append(
            {
                "hour": hour_start.strftime("%H:%M"),
                "start": hour_start.isoformat(),
                "end": hour_end.isoformat(),
                "quantity": quantity,
            }
        )

    shift_production = [
        {
            "name": name,
            "display_order": display_order,
            "production_quantity": shift_production_counts.get(name, 0),
        }
        for name, _, _, display_order in production_shift_rows
    ]
    kpi_production_count = sum(counts.values())
    shift_production_count = sum(
        item["production_quantity"] for item in shift_production
    )
    hourly_production_count = sum(item["quantity"] for item in hourly_production)
    machine_count_log = {name: counts[name] for name in sorted(counts)}
    hourly_count_log = {item["hour"]: item["quantity"] for item in hourly_production}
    shift_count_log = {
        item["name"]: item["production_quantity"] for item in shift_production
    }
    print(
        "FANUC production audit "
        f"date={production_date} window={production_start_ist}..{production_end_ist} "
        f"activity_end={end_ist} shift_filter={shift_filter or 'All'} "
        f"KPI={kpi_production_count} shift_total={shift_production_count} "
        f"kpi_minus_shift={kpi_production_count - shift_production_count} "
        f"hourly_total={hourly_production_count} "
        f"kpi_minus_hourly={kpi_production_count - hourly_production_count} "
        f"machine_counts={machine_count_log} "
        f"hourly_counts={hourly_count_log} shift_counts={shift_count_log}"
    )

    # Downtime by reason
    downtime_by_reason = []
    for reason, secs in sorted(
        reason_downtime.items(), key=lambda x: x[1], reverse=True
    ):
        downtime_by_reason.append(
            {
                "reason": reason,
                "duration_seconds": secs,
                "duration": format_duration(secs),
            }
        )

    total_runtime = sum(item["runtime_seconds"] for item in machine_statuses)
    total_downtime = sum(item["downtime_seconds"] for item in machine_statuses)
    total_idle = sum(item["idle_seconds"] for item in machine_statuses)
    total_parts = sum(item["parts"] for item in machine_statuses)
    running_machines = sum(
        1 for item in machine_statuses if item["status"] == "OPERATE"
    )

    return {
        "production_date": production_date.isoformat() if production_date else "",
        "timezone": "Asia/Kolkata",
        "summary": {
            "total_machines": len(machine_statuses),
            "scheduled_working_seconds": scheduled_working_seconds,
            "planned_break_seconds": planned_break_seconds,
            "runtime_seconds": total_runtime,
            "downtime_seconds": total_downtime,
            "idle_seconds": total_idle,
            "production_quantity": total_parts,
            "running_machines": running_machines,
        },
        "machines": machine_statuses,
        "hourly_production": hourly_production,
        "shift_summary": shift_summary,
        "shift_production": shift_production,
        "downtime_by_reason": downtime_by_reason,
    }
