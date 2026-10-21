"""Hourly machine part count report — category-routed, no external API."""

import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from bson import ObjectId
from django.contrib import messages
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.utility.shift_utils import get_shift_windows_for_report_date
from core.views.mainviews import mongo_login_required

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)

_CAT_FANUC = "fanuc"
_CAT_MBD = "mbd"
_CAT_FANUC_FOCAS = "fanuc_focas"


def _norm_category(raw):
    return str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")


def _hour_key_in_range(hour_key, min_hour, end_ist):
    if not hour_key or hour_key < min_hour:
        return False
    try:
        hour_start = datetime.strptime(hour_key, "%Y-%m-%d %H:00").replace(
            tzinfo=end_ist.tzinfo
        )
    except ValueError:
        return False
    return hour_start < end_ist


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


def _map_has_counts(hour_map):
    return bool(hour_map) and any(v for v in hour_map.values())


def _merge_hour_maps(*maps):
    out = {}
    for mp in maps:
        for hour, val in (mp or {}).items():
            try:
                n = int(val or 0)
            except (TypeError, ValueError):
                n = 0
            if n <= 0:
                continue
            out[hour] = n
    return out


def _count_counter_values(values):
    """
    Convert counter snapshots to produced count.
    Handles reset (value drop) by segmenting stream.
    """
    if not values:
        return 0
    segments = []
    cur = [values[0]]
    for idx in range(1, len(values)):
        if values[idx] < values[idx - 1]:
            segments.append(cur)
            cur = [values[idx]]
        else:
            cur.append(values[idx])
    segments.append(cur)

    total = 0
    for seg in segments:
        if len(seg) == 1:
            total += 1
        else:
            total += seg[-1] - seg[0] + 1
    return max(0, total)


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


def _get_machine_categories(db, machines):
    """Return {machine_name: normalised_category} from PMS_machine_info."""
    cats = {}
    try:
        for doc in db["PMS_machine_info"].find(
            {"machine_name": {"$in": list(machines)}},
            {"machine_name": 1, "category": 1},
        ):
            name = str(doc.get("machine_name") or "").strip()
            if name:
                cats[name] = _norm_category(doc.get("category"))
    except Exception:
        logger.debug("machine category load failed", exc_info=True)
    return cats


def _build_alias_map(db, machines):
    alias = {}
    for m in machines:
        alias[m] = m
        alias[_norm_machine_key(m)] = m
        alias[_normalize_machine_code(m)] = m
    try:
        for doc in db["PMS_machine_info"].find(
            {"machine_name": {"$in": list(machines)}},
            {"machine_name": 1, "machine_id": 1, "cell_id": 1},
        ):
            canon = doc.get("machine_name")
            if not canon:
                continue
            for field in ("machine_name", "machine_id", "cell_id"):
                val = doc.get(field)
                if not val:
                    continue
                alias[str(val)] = canon
                alias[_norm_machine_key(val)] = canon
                alias[_normalize_machine_code(val)] = canon
    except Exception:
        logger.debug("alias map build failed", exc_info=True)
    return alias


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
    Match docs whose cycle_start OR cycle_stop falls within the window.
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
    for field in ("cycle_start", "cycle_stop"):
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
    """
    mbd category: Mbd collection uses {source, tag, value, timestamp}.
    Filter tag == 'TOTAL PART COUNT', bucket by timestamp IST hour.
    Use counter-diff per hour to derive produced qty.
    """
    start_ist = start_utc.astimezone(ist)
    end_ist = end_utc.astimezone(ist)
    min_hour = start_ist.strftime("%Y-%m-%d %H:00")
    result = {m: {} for m in machines}
    hourly_values = {m: {} for m in machines}
    names = _source_names_for_query(alias, machines)

    start_naive = start_ist.replace(tzinfo=None)
    end_naive = end_ist.replace(tzinfo=None)
    start_str = start_naive.strftime("%Y-%m-%d %H:%M:%S")
    end_str = end_naive.strftime("%Y-%m-%d %H:%M:%S")

    try:
        for doc in (
            db["Mbd"]
            .find(
                {
                    "source": {"$in": names},
                    "tag": "TOTAL PART COUNT",
                    "$or": [
                        {"timestamp": {"$gte": start_ist, "$lt": end_ist}},
                        {"timestamp": {"$gte": start_naive, "$lt": end_naive}},
                        {"timestamp": {"$gte": start_str, "$lt": end_str}},
                    ],
                },
                {"source": 1, "value": 1, "timestamp": 1},
            )
            .sort("timestamp", 1)
            .limit(200000)
            .max_time_ms(15000)
        ):
            m = _canon_machine(alias, doc.get("source"))
            if not m or m not in hourly_values:
                continue
            dt = _as_ist_wall(doc.get("timestamp"), ist)
            if dt is None or dt < start_ist or dt >= end_ist:
                continue
            v = _parse_part_value(doc.get("value"))
            if v is None or v < 0:
                continue
            hk = dt.strftime("%Y-%m-%d %H:00")
            if not _hour_key_in_range(hk, min_hour, end_ist):
                continue
            hourly_values[m].setdefault(hk, []).append((dt, v))
    except Exception:
        logger.debug("Mbd hourly query failed", exc_info=True)
        return result

    for m in machines:
        hour_map = {}
        for hk, entries in hourly_values[m].items():
            if not entries:
                continue
            entries.sort(key=lambda item: item[0])
            part_count = _count_counter_values([val for _, val in entries])
            if part_count > 0:
                hour_map[hk] = part_count
        result[m] = hour_map
    return result


def _get_hourly_from_machine_data(machines, start_utc, end_utc, ist, db, alias):
    """
    fanuc_focas category: count each machine_data cycle doc as 1 part.
    Bucket by cycle_start (prefer) or cycle_stop IST hour.
    Handles datetime and ISO-string stored IST timestamps.
    """
    start_ist = start_utc.astimezone(ist)
    end_ist = end_utc.astimezone(ist)
    min_hour = start_ist.strftime("%Y-%m-%d %H:00")
    result = {m: {} for m in machines}
    counts = {m: {} for m in machines}
    names = _source_names_for_query(alias, machines)
    cycle_q = _cycle_time_query(start_ist, end_ist)

    try:
        for doc in (
            db["machine_data"]
            .find(
                {
                    "$and": [
                        cycle_q,
                        {"machine_name": {"$in": names}},
                        {
                            "$or": [
                                {"cycle_start": {"$exists": True, "$nin": [None, ""]}},
                                {"cycle_stop": {"$exists": True, "$nin": [None, ""]}},
                            ]
                        },
                    ]
                },
                {"machine_name": 1, "cycle_start": 1, "cycle_stop": 1},
            )
            .limit(200000)
            .max_time_ms(15000)
        ):
            m = _canon_machine(alias, doc.get("machine_name"))
            if not m or m not in counts:
                continue
            ts_raw = doc.get("cycle_start") or doc.get("cycle_stop")
            dt = _as_ist_wall(ts_raw, ist)
            if dt is None or dt < start_ist or dt >= end_ist:
                continue
            hk = dt.strftime("%Y-%m-%d %H:00")
            if not _hour_key_in_range(hk, min_hour, end_ist):
                continue
            counts[m][hk] = counts[m].get(hk, 0) + 1
    except Exception:
        logger.debug("machine_data hourly cycle query failed", exc_info=True)

    for m in machines:
        result[m] = {hk: v for hk, v in counts[m].items() if v}
    return result


def _get_hourly_from_mtlink_data(machines, start_utc, end_utc, ist, db):
    """
    fanuc category: mtlink_data by start datetime IST hour.
    Use `value` as counter snapshots; derive produced qty per hour.
    """
    result = {m: {} for m in machines}
    machine_set = set(machines)
    hourly_values = {m: {} for m in machines}
    start_ist = start_utc.astimezone(ist)
    end_ist = end_utc.astimezone(ist)
    min_hour = start_ist.strftime("%Y-%m-%d %H:00")
    start_ist_iso = start_ist.isoformat()
    end_ist_iso = end_ist.isoformat()
    start_utc_iso = (
        start_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    )
    end_utc_iso = end_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    try:
        cursor = (
            db["mtlink_data"]
            .find(
                {
                    "machine": {"$in": list(machine_set)},
                    "$or": [
                        {"start": {"$gte": start_ist_iso, "$lt": end_ist_iso}},
                        {"start": {"$gte": start_utc_iso, "$lt": end_utc_iso}},
                    ],
                },
                {"machine": 1, "start": 1, "value": 1, "source": 1},
            )
            .sort("start", 1)
            .limit(200000)
            .max_time_ms(15000)
        )
        for doc in cursor:
            m = doc.get("machine")
            if m not in machine_set:
                continue
            dt = _as_ist_wall(doc.get("start"), ist)
            if dt is None or dt < start_ist or dt >= end_ist:
                continue
            v = _parse_part_value(doc.get("value"))
            if v is None or v <= 0:
                continue
            hk = dt.strftime("%Y-%m-%d %H:00")
            if not _hour_key_in_range(hk, min_hour, end_ist):
                continue
            hourly_values[m].setdefault(hk, []).append((dt, v))
    except Exception:
        logger.debug("mtlink_data hourly query failed", exc_info=True)
        return result

    for m in machines:
        hour_map = {}
        for hk, entries in hourly_values[m].items():
            if not entries:
                continue
            entries.sort(key=lambda item: item[0])
            part_count = _count_counter_values([val for _, val in entries])
            if part_count > 0:
                hour_map[hk] = part_count
        result[m] = hour_map
    return result


def _get_hourly_data(machines, start_utc, end_utc, db, ist):
    """
    Route each machine to its collection based on PMS_machine_info.category:
      fanuc       → mtlink_data  (start datetime)
      mbd         → Mbd          (cycle_start / cycle_stop)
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
        f"hourly:v12:{','.join(sorted(pms_machines))}:"
        f"{start_utc.isoformat()}:{end_utc.isoformat()}"
    )
    try:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
    except Exception:
        pass

    alias = _build_alias_map(db, pms_machines)
    cats = _get_machine_categories(db, pms_machines)

    fanuc_machines = [m for m in pms_machines if cats.get(m) == _CAT_FANUC]
    mbd_machines = [m for m in pms_machines if cats.get(m) == _CAT_MBD]
    focas_machines = [m for m in pms_machines if cats.get(m) == _CAT_FANUC_FOCAS]
    # Unrecognised category → default to mbd collection
    known = set(fanuc_machines) | set(mbd_machines) | set(focas_machines)
    mbd_machines += [m for m in pms_machines if m not in known]

    fanuc_result = (
        _get_hourly_from_mtlink_data(fanuc_machines, start_utc, end_utc, ist, db)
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
        return _machines_by_cell_ids(db, cells)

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
            "default_machine": default_machine,
            "default_start": default_start,
            "default_end": default_end,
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
