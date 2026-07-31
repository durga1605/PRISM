"""MBD collection cycle-time helpers (machine dashboard + OEE tasks)."""

from datetime import datetime

# Machines whose total cycle time = sum of all station cycle times (seconds)
MBD_MULTI_STATION_SUM_MACHINES = frozenset({"KM-BN-01"})

# Values in (0, MAX] are treated as minutes (K-Palayam / some machine_data feeds).
CYCLE_MINUTES_MAX = 60.0
# Values >= this are treated as milliseconds (tag-based MBD).
CYCLE_MS_THRESHOLD = 1000.0


def parse_hhmmss_to_seconds(value):
    """Parse 'HH:MM:SS' / 'MM:SS' / plain number → integer seconds."""
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return normalize_machine_cycle_seconds(value)
    text = str(value).strip()
    if not text:
        return 0
    if ":" in text:
        parts = text.split(":")
        try:
            if len(parts) == 3:
                hours, minutes, seconds = (float(p) for p in parts)
                return max(0, int(round(hours * 3600 + minutes * 60 + seconds)))
            if len(parts) == 2:
                minutes, seconds = (float(p) for p in parts)
                return max(0, int(round(minutes * 60 + seconds)))
        except (TypeError, ValueError):
            return 0
    return normalize_machine_cycle_seconds(text)


def normalize_machine_cycle_seconds(value, part_count=0):
    """
    Convert machine cycle time to seconds (per part).

    Handles:
    - HH:MM:SS strings (via parse_hhmmss_to_seconds caller)
    - Small numbers (≤60): minutes → seconds (K-Palayam machine_data)
    - Large numbers (≥1000): milliseconds → seconds (tag-based MBD raw)
    - Otherwise: already seconds
    """
    if value is None:
        return 0
    if isinstance(value, str) and ":" in value:
        return parse_hhmmss_to_seconds(value)

    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0

    if num <= 0:
        return 0

    if num >= CYCLE_MS_THRESHOLD:
        seconds = num / 1000.0
    elif num <= CYCLE_MINUTES_MAX:
        seconds = num * 60.0
    else:
        seconds = num

    if part_count and part_count > 1:
        seconds = seconds / float(part_count)

    return max(0, int(round(seconds)))


def _coerce_doc_datetime(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(text[:19], fmt)
            except ValueError:
                continue
    return None


def cycle_window_seconds(doc):
    """Seconds from cycle_start → cycle_stop when both timestamps are valid."""
    if not isinstance(doc, dict):
        return 0
    start = None
    stop = None
    for start_key, stop_key in (
        ("cycle_start_utc", "cycle_Stop_utc"),
        ("cycle_start_utc", "cycle_stop_utc"),
        ("cycle_start", "cycle_stop"),
    ):
        start = _coerce_doc_datetime(doc.get(start_key))
        stop = _coerce_doc_datetime(doc.get(stop_key))
        if start and stop:
            break
    if not start or not stop or stop <= start:
        return 0
    delta = int((stop - start).total_seconds())
    if 1 <= delta <= 3600:
        return delta
    return 0


def structured_doc_cycle_seconds(doc):
    """
    Per-part cycle time from structured Mbd / machine_data document.

    Prefers cycle_start→cycle_stop window; else machine_cycle_time field.
    """
    window = cycle_window_seconds(doc)
    if window > 0:
        return window

    raw = doc.get("machine_cycle_time")
    if raw is None or raw == "":
        return 0

    part_count = 0
    try:
        part_count = int(doc.get("total_part_count") or 0)
    except (TypeError, ValueError):
        part_count = 0

    # machine_cycle_time on these docs is per-part (HH:MM:SS), not shift total.
    return normalize_machine_cycle_seconds(raw, part_count=0)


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
