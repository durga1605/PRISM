"""MBD collection cycle-time helpers (machine dashboard + OEE tasks)."""

# Machines whose total cycle time = sum of all station cycle times (seconds)
MBD_MULTI_STATION_SUM_MACHINES = frozenset({"KM-BN-01"})


def mbd_value_to_seconds(value):
    """Convert MBD numeric value (milliseconds) to seconds."""
    try:
        return float(value) / 1000.0 if value else 0.0
    except (TypeError, ValueError):
        return 0.0


def mbd_station_index_from_tag(tag):
    """Parse station number from tag e.g. 'MACHINE CYCLE TIME STATION 2' -> 2."""
    if not tag.startswith("MACHINE CYCLE TIME STATION"):
        return 0
    try:
        return int(tag.rsplit(" ", 1)[-1])
    except (ValueError, IndexError):
        return 0


def mbd_aggregate_cycle_time_seconds(value, part_count=0):
    """Cycle time from aggregate 'MACHINE CYCLE TIME' tag (ms), per-part average."""
    try:
        raw_ms = float(value) if value else 0
        cycle_time_min = (raw_ms / 1000) / 60
        if part_count > 0:
            cycle_time_min = cycle_time_min / part_count
        return int(round(cycle_time_min * 60))
    except (TypeError, ValueError):
        return 0


def finalize_mbd_cycle_time(source, data):
    """
    Set data['cycle_time'] (seconds).
    KM-BN-01: sum of station 1+2+3 (ms -> sec each).
    Others: use aggregate tag if present, else average of stations.
    """
    stations = data.get("station_cycle_seconds") or {}

    if source in MBD_MULTI_STATION_SUM_MACHINES and stations:
        data["cycle_time"] = int(round(sum(stations[idx] for idx in sorted(stations))))
        return

    if "cycle_time" in data:
        return

    if stations:
        vals = [stations[idx] for idx in sorted(stations)]
        data["cycle_time"] = int(round(sum(vals) / len(vals)))
    else:
        data["cycle_time"] = 0
