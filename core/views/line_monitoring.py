"""Line Monitoring dashboard — project/line selection and line monitoring."""

import hashlib
import logging
import math
import re
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.mbd_cycle_utils import (
    normalize_machine_cycle_seconds,
    parse_hhmmss_to_seconds,
)
from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability
from core.utility.machine_plan import get_cycle_setup_plan_qty_map
from core.utility.shift_utils import ShiftConfigurationError, get_configured_shifts
from core.views.mainviews import mongo_login_required

LINE_COLLECTION = "PMS_line_master"
MACHINE_COLLECTION = "PMS_machine_info"
OEE_CELL_COLLECTION = "PMS_oee_cell"
PARTNO_COLLECTION = "PMS_partno"
logger = logging.getLogger(__name__)
PLANT_TIMEZONE = ZoneInfo(settings.TIME_ZONE)


def _plant_code_or_signin(request):
    """Return the session plant code, redirecting to sign-in when missing."""
    plant_code = request.session.get("plant_code", "")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return None
    return plant_code


def _line_cards(db):
    """Saved production line names, read live from PMS_line_master."""
    return sorted(
        {
            (doc.get("line_name") or "").strip()
            for doc in db[LINE_COLLECTION].find({}, {"_id": 0, "line_name": 1})
            if (doc.get("line_name") or "").strip()
        }
    )


def _coerce_bool(value):
    """Normalize Mongo stored value to a real Python bool (missing -> True)."""
    if value is True:
        return True
    if value in (False,):
        return False
    return str(value).strip().lower() in ("true", "1", "yes", "on")


def _norm_machine_key(name):
    return str(name or "").strip().upper()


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


def _resolve_canonical_machine(alias_map, raw_id, machines):
    if not raw_id:
        return None
    if raw_id in machines:
        return raw_id
    for key in _machine_match_keys(raw_id):
        if key in alias_map:
            return alias_map[key]
    return alias_map.get(_norm_machine_key(raw_id))


def _build_machine_alias_map(db, machines):
    """Map machine_name / machine_id / cell_id variants to canonical machine_name."""
    machines = [m for m in (machines or []) if m]
    alias = {}
    for m in machines:
        for key in _machine_match_keys(m):
            alias[key] = m
        alias[_norm_machine_key(m)] = m
    if not machines:
        return alias
    try:
        for doc in db[MACHINE_COLLECTION].find(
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
        pass
    return alias


def _safe_int(value, default=0):
    """Coerce a Mongo value (int, float or numeric string) to an int."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    text = str(value).strip()
    if not text:
        return default
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return default


def _parse_cycle_seconds(raw, plant_code=None):
    """Parse a PMS_oee_cell ``cycleTime`` into seconds.

    ``MM:SS`` / ``HH:MM:SS`` strings use the shared project parser; bare
    numbers follow the per-plant rule of ``normalize_machine_cycle_seconds``.
    """
    if raw is None:
        return 0
    text = str(raw).strip()
    if not text:
        return 0
    if ":" in text:
        return parse_hhmmss_to_seconds(text)
    return normalize_machine_cycle_seconds(text, plant_code=plant_code)


def _machine_id_variants(machine_names, additional_identifiers=None):
    """Every spelling of a machine identifier we may meet in a trace row.

    ``PMS_machine_info.machine_name`` (e.g. ``KM-TU-16``) and the trace
    ``machine_id`` can use a configured internal ID; older rows also use the
    separator-less form (``KMTU16``). Preserve non-string configured IDs too.
    """
    variants = set()
    raw_identifiers = []
    for name in [*(machine_names or []), *(additional_identifiers or [])]:
        if name is not None and not isinstance(name, str):
            raw_identifiers.append(name)
        raw = str(name or "").strip()
        if not raw:
            continue
        variants.add(raw)
        variants.add(raw.upper())
        variants.add(re.sub(r"[^A-Za-z0-9]", "", raw.upper()))
    return sorted(variants) + sorted(raw_identifiers, key=str)


def _production_event_key(doc):
    """Prefer a stable trace reference, falling back to Mongo's document id."""
    for field in ("reference_id", "reference", "_id"):
        value = doc.get(field)
        if value is not None and value != "":
            return value
    return None


def _timestamp_sort_value(value):
    """Comparable timestamp value for choosing the latest event snapshot."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return float("-inf")
    else:
        return float("-inf")

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=PLANT_TIMEZONE)
    return parsed.astimezone(timezone.utc).timestamp()


def _dedup_production_docs(docs):
    """Keep the newest eligible snapshot for each trace event."""
    latest = {}
    unkeyed = []
    for index, doc in enumerate(docs):
        event_key = _production_event_key(doc)
        if event_key is None:
            unkeyed.append((index, doc))
            continue
        try:
            hash(event_key)
        except TypeError:
            event_key = str(event_key)

        previous = latest.get(event_key)
        if (
            previous is None
            or _timestamp_sort_value(doc.get("timestamp")) >= previous[0]
        ):
            latest[event_key] = (_timestamp_sort_value(doc.get("timestamp")), doc)
    return [item[1] for item in latest.values()] + [item[1] for item in unkeyed]


def _eligible_trace_doc(doc):
    """The trace writer uses flags 0/1 for production rows; absent is legacy-active."""
    flag = doc.get("flag")
    return flag is None or flag in (0, 1, "0", "1")


def _machines_for_line(db, line_name):
    """Fetch machines whose Line assignment matches the given line name."""
    try:
        # Try new structure first (line field)
        docs = list(
            db[MACHINE_COLLECTION].find(
                {"line": line_name},
                {
                    "_id": 0,
                    "serial_number": 1,
                    "machine_id": 1,
                    "machine_name": 1,
                    "cell_id": 1,
                    "machine_type": 1,
                    "cell_name": 1,
                    "status": 1,
                    "enabled": 1,
                    "cycle_time": 1,
                    "part_count": 1,
                    "category": 1,
                },
            )
        )
        if docs:
            pass
        else:
            # Fallback to legacy structure (line stored in serial_number)
            docs = list(
                db[MACHINE_COLLECTION].find(
                    {"serial_number": line_name},
                    {
                        "_id": 0,
                        "serial_number": 1,
                        "machine_id": 1,
                        "machine_name": 1,
                        "cell_id": 1,
                        "machine_type": 1,
                        "cell_name": 1,
                        "status": 1,
                        "enabled": 1,
                        "cycle_time": 1,
                        "part_count": 1,
                        "category": 1,
                    },
                )
            )
    except Exception:
        return []

    machines = []
    seen = set()
    for doc in docs:
        machine_name = (doc.get("machine_name") or "").strip() or (
            doc.get("serial_number") or line_name
        )
        if machine_name in seen:
            # The same machine is linked to a line more than once.
            continue
        seen.add(machine_name)
        machines.append(
            {
                "id": doc.get("serial_number") or doc.get("machine_id") or "",
                "serial_number": doc.get("serial_number") or "",
                "machine_id": doc.get("machine_id") or "",
                "machine_name": machine_name,
                "machine_type": doc.get("machine_type") or "",
                "cell_id": doc.get("cell_id") or doc.get("cell_name") or "",
                "status": doc.get("status") or "",
                "enabled": _coerce_bool(doc.get("enabled", True)),
                "cycle_time": doc.get("cycle_time") or 0,
                "part_count": doc.get("part_count") or 0,
                "category": str(doc.get("category") or "").strip().lower(),
            }
        )
    return machines


def _part_number_lookup(db, part_names=None, part_numbers_by_name=None):
    """Map ``PMS_partno`` _id (as string) to its part number."""
    lookup = {}
    name_candidates = {}
    try:
        for doc in db[PARTNO_COLLECTION].find({}, {"part_number": 1, "part_name": 1}):
            number = (doc.get("part_number") or "").strip()
            name = (doc.get("part_name") or "").strip()
            if number:
                lookup[str(doc.get("_id"))] = number
                if name:
                    name_candidates.setdefault(name.casefold(), set()).add(number)
                if name and part_names is not None:
                    part_names[number] = name
            if name and part_names is not None:
                part_names[name] = name
    except Exception:
        pass
    if part_numbers_by_name is not None:
        part_numbers_by_name.update(
            {
                name: next(iter(numbers))
                for name, numbers in name_candidates.items()
                if len(numbers) == 1
            }
        )
    return lookup


def _build_oee_cycle_maps(db, machine_names, plant_code=None, part_names=None):
    """Cycle and plan-time configuration from PMS_oee_cell.

    ``PMS_oee_cell`` stores the cycle time inside
    ``processes[].process[].machines[]`` (``machineName`` / ``cycleTime`` /
    ``setupTime``),
    grouped per part (``part_name`` / ``partno_id``).

    A machine can have part-specific times, so maps are returned for:

      parts              : {part key -> {machine name -> cycle seconds}}
      part_plan_seconds   : {part key -> {machine name -> cycle + setup seconds}}
      machines           : {machine name -> fastest configured cycle seconds}
      machine_plan_seconds: {machine name -> fastest cycle + setup seconds}

    Cycle maps remain separate for compatibility. Target calculations use
    plan-time maps.
    """
    result = {
        "parts": {},
        "part_plan_seconds": {},
        "part_machines": {},
        "machines": {},
        "machine_plan_seconds": {},
        "part_numbers": {},
        "part_numbers_by_name": {},
    }
    if not machine_names:
        return result

    alias_map = _build_machine_alias_map(db, machine_names)
    part_numbers_by_name = {}
    part_numbers = _part_number_lookup(db, part_names, part_numbers_by_name)
    result["part_numbers"] = part_numbers
    result["part_numbers_by_name"] = part_numbers_by_name
    part_cycle_candidates = {}
    part_plan_candidates = {}

    try:
        docs = list(db[OEE_CELL_COLLECTION].find({}, {"_id": 0}))
    except Exception:
        return result

    for doc in docs:
        part_keys = set()
        part_name = doc.get("part_name")
        if isinstance(part_name, str) and part_name.strip():
            part_keys.add(part_name.strip())
        partno_id = doc.get("partno_id")
        if partno_id:
            number = part_numbers.get(str(partno_id))
            if number:
                part_keys.add(number)

        for cell in doc.get("processes", []) or []:
            for proc in cell.get("process", []) or []:
                for entry in proc.get("machines", []) or []:
                    raw_machine = (entry.get("machineName") or "").strip()
                    if not raw_machine:
                        continue
                    canonical = _resolve_canonical_machine(
                        alias_map, raw_machine, machine_names
                    )
                    if not canonical:
                        continue
                    process_status = str(entry.get("processStatus") or "").strip()
                    if process_status.casefold() == "active":
                        for part_key in part_keys:
                            result["part_machines"].setdefault(part_key, set()).add(
                                canonical
                            )
                    cycle_raw = str(entry.get("cycleTime") or "").strip()
                    if not cycle_raw:
                        continue
                    seconds = _parse_cycle_seconds(cycle_raw, plant_code=plant_code)
                    if seconds <= 0:
                        continue
                    setup_raw = str(entry.get("setupTime") or "").strip()
                    setup_seconds = (
                        _parse_cycle_seconds(setup_raw, plant_code=plant_code)
                        if setup_raw
                        else 0
                    )
                    plan_seconds = seconds + setup_seconds
                    if process_status.casefold() == "active":
                        for part_key in part_keys:
                            part_cycle_candidates.setdefault(part_key, {}).setdefault(
                                canonical, set()
                            ).add(seconds)
                            part_plan_candidates.setdefault(part_key, {}).setdefault(
                                canonical, set()
                            ).add(plan_seconds)
                    current = result["machines"].get(canonical)
                    if current is None or seconds < current:
                        result["machines"][canonical] = seconds
                    current_plan = result["machine_plan_seconds"].get(canonical)
                    if current_plan is None or plan_seconds < current_plan:
                        result["machine_plan_seconds"][canonical] = plan_seconds

    for part_key, machine_candidates in part_cycle_candidates.items():
        for machine_name, cycle_candidates in machine_candidates.items():
            if len(cycle_candidates) == 1:
                result["parts"].setdefault(part_key, {})[machine_name] = next(
                    iter(cycle_candidates)
                )
            else:
                logger.warning(
                    "Ambiguous active PMS_oee_cell cycle times for part %s and "
                    "machine %s: %s seconds",
                    part_key,
                    machine_name,
                    sorted(cycle_candidates),
                )
    for part_key, machine_candidates in part_plan_candidates.items():
        for machine_name, plan_candidates in machine_candidates.items():
            if len(plan_candidates) == 1:
                result["part_plan_seconds"].setdefault(part_key, {})[machine_name] = (
                    next(iter(plan_candidates))
                )
            else:
                logger.warning(
                    "Ambiguous active PMS_oee_cell plan times for part %s and "
                    "machine %s: %s seconds",
                    part_key,
                    machine_name,
                    sorted(plan_candidates),
                )
    return result


def _configured_working_shifts(db, plant_code):
    """Load and validate the three working shifts without seeding defaults."""
    shifts = get_configured_shifts(plant_code, db=db)
    working_shifts = [
        shift
        for shift in shifts
        if str(shift.get("shift_type") or "Working Shift").strip().casefold()
        == "working shift"
    ]
    if len(working_shifts) != 3:
        raise ShiftConfigurationError(
            "PMS_shift_config must contain exactly three active working shifts; "
            f"found {len(working_shifts)}."
        )
    names = [shift["name"].strip().casefold() for shift in working_shifts]
    orders = [shift["display_order"] for shift in working_shifts]
    if len(set(names)) != 3 or len(set(orders)) != 3:
        raise ShiftConfigurationError(
            "PMS_shift_config active working shifts must have unique names and "
            "display_order values."
        )

    validation_windows = _shift_windows_for_date("2000-01-01", working_shifts)
    production_day_end = validation_windows[0][0] + timedelta(days=1)
    if (
        any(
            previous_end > next_start
            for (_, previous_end), (next_start, _) in zip(
                validation_windows, validation_windows[1:]
            )
        )
        or validation_windows[-1][1] > production_day_end
    ):
        raise ShiftConfigurationError(
            "PMS_shift_config working shift windows must not overlap or extend "
            "beyond one production day."
        )
    return working_shifts


def _shift_windows_for_date(date_str, shifts):
    """Build naive plant-wall-clock windows from ordered shift config."""
    if date_str:
        selected_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    else:
        selected_date = datetime.now(PLANT_TIMEZONE).date()

    if not shifts:
        raise ShiftConfigurationError("No configured working shifts are available.")

    first_start = datetime.strptime(shifts[0]["start_time"], "%H:%M").time()
    windows = []
    for shift in shifts:
        start_time = datetime.strptime(shift["start_time"], "%H:%M").time()
        end_time = datetime.strptime(shift["end_time"], "%H:%M").time()
        start_date = selected_date + timedelta(days=start_time < first_start)
        start = datetime.combine(start_date, start_time)
        end_date = start_date + timedelta(days=end_time <= start_time)
        end = datetime.combine(end_date, end_time)
        windows.append((start, end))
    return windows


def _shift_window_bounds(shift_filter, date_str, shifts=None):
    """Return configured shift bounds; naive values match local MES timestamps."""
    windows = _shift_windows_for_date(date_str, shifts)
    if shift_filter in ("all", "fullday"):
        return windows[0][0], windows[-1][1]
    try:
        shift_id = int(shift_filter)
    except (TypeError, ValueError) as exc:
        raise ShiftConfigurationError(
            f"Unknown shift filter: {shift_filter!r}."
        ) from exc
    for index, shift in enumerate(shifts or [], start=1):
        configured_id = shift.get("display_order", index)
        if configured_id == shift_id:
            return windows[index - 1]
    raise ShiftConfigurationError(
        f"Shift filter {shift_filter!r} has no matching configured shift."
    )


def _unplanned_downtime_minutes(
    db, machines, production_date, shift_filter, shifts, plant_code
):
    """Sum downtime entries for each machine's selected production shift."""
    machine_names = [
        str(machine.get("machine_name") or "").strip()
        for machine in machines
        if str(machine.get("machine_name") or "").strip()
    ]
    totals = {name: None for name in machine_names}
    if not machine_names or db is None:
        return totals

    shift_windows = _shift_windows_for_date(production_date, shifts)
    if shift_filter in ("all", "fullday"):
        selected_shifts = list(enumerate(shifts))
    else:
        selected_id = int(shift_filter)
        selected_shifts = [
            (index, shift)
            for index, shift in enumerate(shifts)
            if shift.get("display_order", index + 1) == selected_id
        ]

    expected_dates = {}
    for index, shift in selected_shifts:
        expected_dates[str(shift.get("name") or "").strip().casefold()] = shift_windows[
            index
        ][0].strftime("%Y-%m-%d")
    date_values = sorted(set(expected_dates.values()))
    if not date_values:
        return totals

    try:
        docs = list(
            db["PMS_unplanneddowntime"].find(
                {
                    "process_name": {"$in": machine_names},
                    "date": {"$in": date_values},
                },
                {
                    "process_name": 1,
                    "date": 1,
                    "shift": 1,
                    "unplanned_downtime": 1,
                },
            )
        )
    except Exception as exc:
        log_traceability(
            f"Line Monitoring unplanned downtime query failed: {exc}",
            plant_code=plant_code,
        )
        return totals

    machine_names_by_key = {name.casefold(): name for name in machine_names}
    for machine_name in machine_names:
        totals[machine_name] = 0

    for doc in docs:
        machine_name = machine_names_by_key.get(
            str(doc.get("process_name") or "").strip().casefold()
        )
        document_date = str(doc.get("date") or "").strip()
        if not machine_name:
            continue

        for entry in doc.get("unplanned_downtime") or []:
            if not isinstance(entry, dict):
                continue
            shift_name = str(entry.get("shift") or doc.get("shift") or "")
            expected_date = expected_dates.get(shift_name.strip().casefold())
            if not expected_date or document_date != expected_date:
                continue
            try:
                minutes = int(entry.get("minutes"))
            except (TypeError, ValueError):
                continue
            if minutes >= 0:
                totals[machine_name] += minutes

    return totals


def _shift_number(label):
    """'Shift 1' / '1' -> 1, 2 or 3 (0 when unknown)."""
    text = str(label or "").strip().lower()
    if not text:
        return 0
    if text.startswith("shift"):
        text = text[5:].strip()
    try:
        number = int(text)
    except (TypeError, ValueError):
        return 0
    return number if number in (1, 2, 3) else 0


def _shift_number_for_wall_time(hour, minute, shifts=None):
    """Return configured shift order for a wall time."""
    minutes = hour * 60 + minute
    if shifts:
        for index, shift in enumerate(shifts, start=1):
            start = datetime.strptime(shift["start_time"], "%H:%M")
            end = datetime.strptime(shift["end_time"], "%H:%M")
            start_minutes = start.hour * 60 + start.minute
            end_minutes = end.hour * 60 + end.minute
            if end_minutes <= start_minutes:
                if minutes >= start_minutes or minutes < end_minutes:
                    return index
            elif start_minutes <= minutes < end_minutes:
                return index
        return 0

    return 0


_TIMESTAMP_CONVENTION_CACHE = {}


def _timestamp_convention(db, trace_collection, plant_code=None, shifts=None):
    """Detect how the MES stores timestamps in the given trace collection.

    The MES writes the ``shift`` label itself, so the stored timestamps can
    be validated against it: the reading (raw wall clock vs. UTC converted
    to IST) that agrees with the stored shift for the majority of the rows is
    the convention that plant uses.

    Returns ``"local"`` (stored values are local plant wall-clock time) or
    ``"utc"`` (stored values are true UTC).  The result is cached per plant
    and collection so the check runs once per process.
    """
    shift_signature = tuple(
        (shift.get("name"), shift.get("start_time"), shift.get("end_time"))
        for shift in shifts or []
    )
    cache_key = (plant_code or "", trace_collection, shift_signature)
    if cache_key in _TIMESTAMP_CONVENTION_CACHE:
        return _TIMESTAMP_CONVENTION_CACHE[cache_key]

    local_hits = 0
    utc_hits = 0
    try:
        cursor = (
            db[trace_collection]
            .find(
                {"timestamp": {"$type": "date"}, "shift": {"$exists": True}},
                {"timestamp": 1, "shift": 1},
            )
            .limit(500)
        )
        for doc in cursor:
            timestamp = doc.get("timestamp")
            stored_label = str(doc.get("shift") or "").strip().casefold()
            stored_shift = next(
                (
                    index
                    for index, shift in enumerate(shifts or [], start=1)
                    if str(shift.get("name") or "").strip().casefold() == stored_label
                ),
                _shift_number(doc.get("shift")),
            )
            if not timestamp or not stored_shift:
                continue
            if (
                _shift_number_for_wall_time(timestamp.hour, timestamp.minute, shifts)
                == stored_shift
            ):
                local_hits += 1
            converted = timestamp.astimezone(PLANT_TIMEZONE)
            if (
                _shift_number_for_wall_time(converted.hour, converted.minute, shifts)
                == stored_shift
            ):
                utc_hits += 1
    except Exception:
        pass

    if local_hits + utc_hits == 0:
        # No shift labels to validate against (the work order entry table
        # does not carry them).  The MES writer stores the plant's local
        # wall-clock time, which is the convention verified on the trace
        # collections, so it is used as the default.
        convention = "local"
    else:
        convention = "local" if local_hits > utc_hits else "utc"
    _TIMESTAMP_CONVENTION_CACHE[cache_key] = convention
    return convention


def _to_wall_clock(timestamp, convention):
    """Convert a stored timestamp into the plant's local wall-clock value."""
    if timestamp is None:
        return None
    if convention == "local":
        return timestamp.replace(tzinfo=None)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(PLANT_TIMEZONE).replace(tzinfo=None)


def _latest_machine_activity(docs, convention):
    latest_by_machine = {}
    for doc in docs:
        machine_name = doc.get("_canonical_machine")
        timestamp = _to_wall_clock(doc.get("timestamp"), convention)
        if (
            machine_name
            and timestamp
            and (
                machine_name not in latest_by_machine
                or timestamp > latest_by_machine[machine_name]
            )
        ):
            latest_by_machine[machine_name] = timestamp
    return latest_by_machine


def _machine_activity_is_stale(last_activity, now, live_status_window):
    return (
        live_status_window
        and last_activity is not None
        and now - last_activity > timedelta(minutes=30)
    )


def _trace_collection_name(plant_code):
    """Return the correct trace collection name for the plant."""
    return "work_order_entry" if plant_code == "034" else "PCB_Trace"


def _get_production_data(
    db,
    trace_collection,
    machine_names,
    start_bound,
    end_bound,
    projection=None,
    additional_machine_identifiers=None,
):
    """Fetch production rows from the trace collection for the given window.

    Trace rows are matched on ``machine_id`` / ``machine_name``; configured
    internal IDs and display-name spellings are sent to MongoDB so stored
    identifiers resolve to their configured machine. Each row is one
    production entry (one work order / material lot at one machine).
    """
    if not machine_names:
        return []

    alias_map = _build_machine_alias_map(db, machine_names)
    variants = _machine_id_variants(machine_names, additional_machine_identifiers)
    match = {
        "timestamp": {"$gte": start_bound, "$lt": end_bound},
        "flag": {"$in": [0, 1, None, "0", "1"]},
        "$or": [
            {"machine_id": {"$in": variants}},
            {"machine_name": {"$in": variants}},
        ],
    }

    try:
        docs = list(db[trace_collection].find(match, projection))
    except Exception as exc:
        log_traceability(
            f"Line Monitoring trace query failed for {trace_collection}: {exc}"
        )
        return []

    resolved = []
    for doc in _dedup_production_docs(
        [item for item in docs if _eligible_trace_doc(item)]
    ):
        raw_id = doc.get("machine_id") or doc.get("machine_name") or ""
        canonical = _resolve_canonical_machine(alias_map, raw_id, machine_names)
        if canonical:
            doc["_canonical_machine"] = canonical
            resolved.append(doc)
    return resolved


def _parse_source_datetime(value):
    """Parse a source timestamp as plant wall time when it has no timezone."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None

    ist = PLANT_TIMEZONE
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=ist)
    return parsed.astimezone(ist)


def _source_counter_delta(baseline, values):
    """Counter delta with reset handling; a baseline is required for a window."""
    if baseline is None or not values:
        return None
    total = 0
    previous = baseline
    for value in values:
        total += value - previous if value >= previous else value
        previous = value
    return max(0, total)


def _source_window_elapsed_seconds(start_ist, end_ist):
    now = datetime.now(PLANT_TIMEZONE)
    return max(0, int((min(end_ist, now) - start_ist).total_seconds()))


def _source_machine_aliases(machines):
    aliases = {}
    values = set()
    for machine in machines:
        canonical = machine.get("machine_name") or ""
        for field in ("machine_name", "machine_id", "serial_number", "cell_id"):
            value = str(machine.get(field) or "").strip()
            if not value:
                continue
            values.update(_machine_id_variants([value]))
            for key in _machine_match_keys(value):
                aliases[key] = canonical
            aliases[_norm_machine_key(value)] = canonical
    return sorted(values), aliases


def _mtlink_machine_metrics(db, machines, start_ist, end_ist, plant_code):
    """Use completed mtlink_data events, with count as quantity and value as counter."""
    canonical_names = [m["machine_name"] for m in machines]
    aliases, alias_map = _source_machine_aliases(machines)
    result = {}
    try:
        if "mtlink_data" not in db.list_collection_names():
            log_traceability(
                "Line Monitoring mtlink_data collection is missing.",
                plant_code=plant_code,
            )
            return result

        start_utc = start_ist.astimezone(timezone.utc)
        end_utc = end_ist.astimezone(timezone.utc)
        lower_bounds = [
            {"$gte": start_ist.isoformat(), "$lt": end_ist.isoformat()},
            {
                "$gte": start_utc.isoformat().replace("+00:00", "Z"),
                "$lt": end_utc.isoformat().replace("+00:00", "Z"),
            },
            {
                "$gte": start_ist.replace(tzinfo=None),
                "$lt": end_ist.replace(tzinfo=None),
            },
            {"$gte": start_ist, "$lt": end_ist},
            {"$gte": start_utc, "$lt": end_utc},
        ]
        query = {
            "machine": {"$in": aliases},
            "$or": [{"start": bounds} for bounds in lower_bounds]
            + [{"end": bounds} for bounds in lower_bounds],
        }
        docs = list(
            db["mtlink_data"].find(
                query,
                {
                    "machine": 1,
                    "source": 1,
                    "count": 1,
                    "value": 1,
                    "status": 1,
                    "event_key": 1,
                    "start": 1,
                    "end": 1,
                    "updated_at": 1,
                },
            )
        )
        counter_start = start_ist - timedelta(days=1)
        counter_bounds = [
            {
                "$gte": counter_start.isoformat(),
                "$lt": end_ist.isoformat(),
            },
            {
                "$gte": counter_start.astimezone(timezone.utc)
                .isoformat()
                .replace("+00:00", "Z"),
                "$lt": end_utc.isoformat().replace("+00:00", "Z"),
            },
            {
                "$gte": counter_start.replace(tzinfo=None),
                "$lt": end_ist.replace(tzinfo=None),
            },
            {"$gte": counter_start, "$lt": end_ist},
            {
                "$gte": counter_start.strftime("%Y-%m-%d %H:%M:%S"),
                "$lt": end_ist.strftime("%Y-%m-%d %H:%M:%S"),
            },
        ]
        counter_docs = list(
            db["mtlink_data"].find(
                {
                    "machine_name": {"$in": aliases},
                    "$or": [{"timestamp": bounds} for bounds in counter_bounds],
                },
                {
                    "machine_name": 1,
                    "timestamp": 1,
                    "total_part_count": 1,
                    "updated_at": 1,
                },
            )
        )
    except Exception as exc:
        log_traceability(
            f"Line Monitoring mtlink_data query failed: {exc}",
            plant_code=plant_code,
        )
        return result

    rows_by_machine = {name: {} for name in canonical_names}
    count_rows_by_machine = {name: {} for name in canonical_names}
    for doc in docs:
        if str(doc.get("status") or "").strip().lower() != "completed":
            continue
        raw_machine = str(doc.get("machine") or "").strip()
        canonical = _resolve_canonical_machine(alias_map, raw_machine, canonical_names)
        start = _parse_source_datetime(doc.get("start"))
        end = _parse_source_datetime(doc.get("end"))
        if (
            not canonical
            or start is None
            or doc.get("source") not in ("PartCounter", "PartsNum_path1")
        ):
            continue

        key = doc.get("event_key") or doc.get("_id")
        if key is None:
            key = (doc.get("source"), start.isoformat())
        if start_ist <= start < end_ist:
            metric_source_rows = rows_by_machine[canonical].setdefault(
                doc.get("source"), {}
            )
            metric_previous = metric_source_rows.get(key)
            metric_snapshot_time = _timestamp_sort_value(
                doc.get("updated_at") or doc.get("end") or doc.get("start")
            )
            if (
                metric_previous is None
                or metric_snapshot_time
                >= _timestamp_sort_value(
                    metric_previous.get("updated_at")
                    or metric_previous.get("end")
                    or metric_previous.get("start")
                )
            ):
                metric_source_rows[key] = doc

        production_time = end if end and end >= start else start
        if not (start_ist <= production_time < end_ist):
            continue
        source_rows = count_rows_by_machine[canonical].setdefault(doc.get("source"), {})
        previous = source_rows.get(key)
        snapshot_time = _timestamp_sort_value(
            doc.get("updated_at") or doc.get("end") or doc.get("start")
        )
        if previous is None or snapshot_time >= _timestamp_sort_value(
            previous.get("updated_at") or previous.get("end") or previous.get("start")
        ):
            source_rows[key] = doc

    counter_rows = {name: {} for name in canonical_names}
    for doc in counter_docs:
        canonical = _resolve_canonical_machine(
            alias_map, doc.get("machine_name"), canonical_names
        )
        timestamp = _parse_source_datetime(doc.get("timestamp"))
        try:
            value = float(doc.get("total_part_count"))
        except (TypeError, ValueError):
            continue
        if (
            not canonical
            or timestamp is None
            or timestamp < start_ist - timedelta(days=1)
            or timestamp >= end_ist
            or not math.isfinite(value)
            or value < 0
        ):
            continue
        previous = counter_rows[canonical].get(timestamp)
        if previous is None or _timestamp_sort_value(
            doc.get("updated_at")
        ) >= _timestamp_sort_value(previous[1]):
            counter_rows[canonical][timestamp] = (value, doc.get("updated_at"))

    for machine_name, source_rows in rows_by_machine.items():
        selected_source = "PartCounter"
        count_source_rows = count_rows_by_machine[machine_name]
        if not source_rows.get(selected_source) and not count_source_rows.get(
            selected_source
        ):
            selected_source = "PartsNum_path1"
        records = list(source_rows.get(selected_source, {}).values())
        count_records = list(count_source_rows.get(selected_source, {}).values())
        records.sort(key=lambda doc: _timestamp_sort_value(doc.get("start")))
        actual = 0
        has_count = False
        for doc in count_records:
            quantity = doc.get("count")
            try:
                quantity = float(quantity)
            except (TypeError, ValueError):
                continue
            if math.isfinite(quantity) and quantity >= 0:
                actual += int(quantity)
                has_count = True

        if not records and not count_records:
            samples = sorted(counter_rows[machine_name].items())
            before = [row for row in samples if row[0] < start_ist]
            inside = [row for row in samples if start_ist <= row[0] < end_ist]
            if not before or not inside:
                continue
            counter_values = [row[1][0] for row in inside]
            actual = _source_counter_delta(before[-1][1][0], counter_values)
            result[machine_name] = {
                "actual": int(actual) if actual is not None else None,
                "part_count": int(counter_values[-1]),
                "cycle_seconds": 0,
                "runtime_seconds": 0,
                "source": "mtlink_data",
            }
            continue
        if not records:
            result[machine_name] = {
                "actual": actual if has_count else None,
                "part_count": None,
                "cycle_seconds": 0,
                "runtime_seconds": None,
                "source": "mtlink_data",
            }
            continue

        part_count = None
        cycle_values = []
        runtime_intervals = set()
        for doc in records:
            start = _parse_source_datetime(doc.get("start"))
            end = _parse_source_datetime(doc.get("end"))
            if start and end and start < end:
                runtime_intervals.add((start, end))

            quantity = doc.get("count")
            try:
                quantity = float(quantity)
            except (TypeError, ValueError):
                quantity = None
            if quantity is not None and math.isfinite(quantity) and quantity >= 0:
                try:
                    part_count = int(float(doc.get("value")))
                except (TypeError, ValueError):
                    pass

                if start and end and start < end:
                    cycle_seconds = (end - start).total_seconds()
                    if 1 <= cycle_seconds <= 3600 and quantity > 0:
                        cycle_values.append(cycle_seconds)

        runtime_seconds = int(
            round(
                math.fsum(
                    (end - start).total_seconds() for start, end in runtime_intervals
                )
            )
        )

        result[machine_name] = {
            "actual": (
                actual if has_count or (records and not count_records) else None
            ),
            "part_count": part_count,
            "cycle_seconds": (
                int(round(sum(cycle_values) / len(cycle_values))) if cycle_values else 0
            ),
            "runtime_seconds": runtime_seconds,
            "source": "mtlink_data",
        }
        print(
            f"Line Monitoring mtlink_data metrics for {machine_name}: {result[machine_name]}"
        )
    return result


def _mbd_machine_metrics(db, machines, start_ist, end_ist, plant_code):
    """Read MBD tag snapshots and derive selected-window counter deltas."""
    from core.mbd_cycle_utils import (
        finalize_mbd_cycle_time,
        mbd_aggregate_cycle_time_seconds,
        mbd_station_index_from_tag,
        mbd_value_to_seconds,
    )

    result = {}
    if not machines:
        return result

    tags = (
        "TOTAL PART COUNT",
        "OK PART COUNT",
        "NOT OK PART COUNT",
        "OVER ALL RUN TIME",
        "MACHINE DOWN TIME",
        "MACHINE CYCLE TIME",
        "MACHINE CYCLE TIME STATION 1",
        "MACHINE CYCLE TIME STATION 2",
        "MACHINE CYCLE TIME STATION 3",
    )
    ist = PLANT_TIMEZONE
    start_utc = start_ist.astimezone(timezone.utc)
    end_utc = end_ist.astimezone(timezone.utc)
    try:
        if "Mbd" not in db.list_collection_names():
            log_traceability(
                "Line Monitoring Mbd collection is missing.",
                plant_code=plant_code,
            )
            return result
        docs = list(
            db["Mbd"].find(
                {
                    "source": {"$in": [m["machine_name"] for m in machines]},
                    "tag": {"$in": list(tags)},
                    "timestamp": {
                        "$gte": start_utc - timedelta(days=1),
                        "$lt": end_utc,
                    },
                },
                {"source": 1, "tag": 1, "timestamp": 1, "value": 1},
            )
        )
    except Exception as exc:
        log_traceability(
            f"Line Monitoring Mbd query failed: {exc}",
            plant_code=plant_code,
        )
        return result

    by_machine_tag = {}
    for doc in docs:
        timestamp = _parse_source_datetime(doc.get("timestamp"))
        machine_name = str(doc.get("source") or "").strip()
        tag = str(doc.get("tag") or "").strip().upper()
        if not timestamp or not machine_name or not tag:
            continue
        by_machine_tag.setdefault((machine_name, tag), []).append(
            (timestamp, doc.get("value"))
        )

    counter_tags = {
        "TOTAL PART COUNT",
        "OK PART COUNT",
        "NOT OK PART COUNT",
        "OVER ALL RUN TIME",
        "MACHINE DOWN TIME",
    }
    for machine in machines:
        machine_name = machine["machine_name"]
        values_by_tag = {}
        deltas = {}
        for tag in tags:
            values = sorted(
                by_machine_tag.get((machine_name, tag), []), key=lambda r: r[0]
            )
            before = [row for row in values if row[0] < start_ist]
            inside = [row for row in values if start_ist <= row[0] < end_ist]
            if not inside:
                continue
            values_by_tag[tag] = inside[-1][1]
            if tag not in counter_tags:
                continue
            baseline = None
            for _, raw_baseline in reversed(before):
                try:
                    candidate = float(raw_baseline)
                    if math.isfinite(candidate) and candidate >= 0:
                        baseline = candidate
                        break
                except (TypeError, ValueError):
                    continue
            series = []
            for row in inside:
                try:
                    value = float(row[1])
                except (TypeError, ValueError):
                    continue
                if math.isfinite(value) and value >= 0:
                    series.append(value)
            if series:
                deltas[tag] = _source_counter_delta(baseline, series)

        actual = deltas.get("TOTAL PART COUNT")
        if actual is None:
            good = deltas.get("OK PART COUNT")
            rejected = deltas.get("NOT OK PART COUNT")
            if good is not None and rejected is not None:
                actual = good + rejected

        cycle_data = {"station_cycle_seconds": {}}
        if values_by_tag.get("MACHINE CYCLE TIME") not in (None, ""):
            cycle_data["cycle_time"] = mbd_aggregate_cycle_time_seconds(
                values_by_tag["MACHINE CYCLE TIME"], plant_code=plant_code
            )
        for tag, value in values_by_tag.items():
            if tag.startswith("MACHINE CYCLE TIME STATION"):
                station = mbd_station_index_from_tag(tag)
                if station:
                    cycle_data["station_cycle_seconds"][station] = mbd_value_to_seconds(
                        value
                    )
        finalize_mbd_cycle_time(machine_name, cycle_data)

        # This is the machine-level runtime counter; station cycle and downtime
        # counters are separate metrics and must not be added to it.
        runtime_ms = deltas.get("OVER ALL RUN TIME")
        runtime_seconds = (
            int(round(runtime_ms / 1000.0)) if runtime_ms is not None else None
        )
        max_runtime = _source_window_elapsed_seconds(start_ist, end_ist)
        if runtime_seconds is not None and runtime_seconds > max_runtime:
            runtime_seconds = None

        part_count = None
        try:
            raw_count = values_by_tag.get("TOTAL PART COUNT")
            if raw_count not in (None, ""):
                part_count = int(float(raw_count))
        except (TypeError, ValueError):
            pass

        if values_by_tag:
            result[machine_name] = {
                "actual": int(actual) if actual is not None else None,
                "part_count": part_count,
                "cycle_seconds": int(cycle_data.get("cycle_time") or 0),
                "runtime_seconds": runtime_seconds,
                "source": "Mbd",
            }
    return result


def _focas_machine_metrics(db, machines, start_ist, end_ist, plant_code):
    """Read FOCAS cycle records and cumulative counters for the selected window."""
    result = {}
    if not machines:
        return result

    lower = start_ist - timedelta(days=1)
    start_text = lower.strftime("%Y-%m-%d %H:%M:%S")
    end_text = end_ist.strftime("%Y-%m-%d %H:%M:%S")
    start_iso = lower.strftime("%Y-%m-%dT%H:%M:%S")
    end_iso = end_ist.strftime("%Y-%m-%dT%H:%M:%S")
    date_matches = []
    for field in ("timestamp", "cycle_start", "cycle_stop"):
        date_matches.extend(
            [
                {field: {"$gte": start_text, "$lt": end_text}},
                {field: {"$gte": start_iso, "$lt": end_iso}},
            ]
        )

    try:
        if "machine_data" not in db.list_collection_names():
            log_traceability(
                "Line Monitoring machine_data collection is missing.",
                plant_code=plant_code,
            )
            return result
        docs = list(
            db["machine_data"].find(
                {
                    "machine_name": {"$in": [m["machine_name"] for m in machines]},
                    "$or": date_matches,
                },
                {
                    "machine_name": 1,
                    "timestamp": 1,
                    "cycle_start": 1,
                    "cycle_stop": 1,
                    "machine_cycle_time": 1,
                    "cycle_time_sec": 1,
                    "total_part_count": 1,
                    "overall_run_time": 1,
                    "overall_run_time_sec": 1,
                },
            )
        )
    except Exception as exc:
        log_traceability(
            f"Line Monitoring machine_data query failed: {exc}",
            plant_code=plant_code,
        )
        return result

    rows_by_machine = {m["machine_name"]: [] for m in machines}
    for doc in docs:
        machine_name = str(doc.get("machine_name") or "").strip()
        timestamp = _parse_source_datetime(
            doc.get("cycle_start") or doc.get("timestamp")
        )
        if (
            machine_name not in rows_by_machine
            or timestamp is None
            or not (lower <= timestamp < end_ist)
        ):
            continue
        rows_by_machine[machine_name].append((timestamp, doc))

    max_runtime = _source_window_elapsed_seconds(start_ist, end_ist)
    for machine_name, rows in rows_by_machine.items():
        rows.sort(key=lambda row: row[0])
        before = [row for row in rows if row[0] < start_ist]
        inside = [row for row in rows if start_ist <= row[0] < end_ist]
        if not inside:
            continue

        latest_doc = inside[-1][1]
        part_count = None
        try:
            raw_count = latest_doc.get("total_part_count")
            if raw_count not in (None, ""):
                part_count = int(float(raw_count))
        except (TypeError, ValueError):
            pass

        cycle_events = {}
        cycle_values = []
        for _, doc in inside:
            cycle_start = _parse_source_datetime(doc.get("cycle_start"))
            cycle_stop = _parse_source_datetime(doc.get("cycle_stop"))
            if not cycle_start or not cycle_stop or cycle_stop <= cycle_start:
                continue
            if not (start_ist <= cycle_start < end_ist):
                continue
            duration = (cycle_stop - cycle_start).total_seconds()
            if not (1 <= duration <= 3600):
                continue
            cycle_events[(cycle_start, cycle_stop)] = (doc, duration)

        cycle_durations = [item[1] for item in cycle_events.values()]
        for doc, _duration in cycle_events.values():
            raw_cycle = doc.get("machine_cycle_time")
            if raw_cycle not in (None, ""):
                cycle_seconds = normalize_machine_cycle_seconds(raw_cycle)
            else:
                cycle_seconds = 0
            if cycle_seconds <= 0:
                cycle_seconds = int(round(_duration))
            if cycle_seconds > 0:
                cycle_values.append(cycle_seconds)

        if cycle_events:
            actual = len(cycle_events)
        else:
            baseline = None
            if before:
                try:
                    baseline = float(before[-1][1].get("total_part_count"))
                except (TypeError, ValueError):
                    pass
            try:
                counter_values = [
                    float(doc.get("total_part_count"))
                    for _, doc in inside
                    if doc.get("total_part_count") not in (None, "")
                ]
            except (TypeError, ValueError):
                counter_values = []
            actual = _source_counter_delta(baseline, counter_values)
        runtime_seconds = (
            int(round(math.fsum(cycle_durations))) if cycle_durations else None
        )
        if runtime_seconds is not None and runtime_seconds > max_runtime:
            runtime_seconds = None

        result[machine_name] = {
            "actual": int(actual) if actual is not None else None,
            "part_count": part_count,
            "cycle_seconds": (
                int(round(sum(cycle_values) / len(cycle_values))) if cycle_values else 0
            ),
            "runtime_seconds": runtime_seconds,
            "source": "machine_data",
        }
        print(
            f"Line Monitoring machine_data metrics for {machine_name}: {result[machine_name]}"
        )
    return result


def _normalize_machine_category(value):
    category = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    return "fanuc_focas" if category == "fanuc_focus" else category


def _category_machine_metrics(db, machines, start_ist, end_ist, plant_code):
    """Fetch only the source belonging to each verified machine category."""
    grouped = {"fanuc": [], "mbd": [], "fanuc_focas": []}
    for machine in machines:
        category = _normalize_machine_category(machine.get("category"))
        if category in grouped:
            grouped[category].append(machine)

    result = {}
    result.update(
        _mtlink_machine_metrics(db, grouped["fanuc"], start_ist, end_ist, plant_code)
    )
    result.update(
        _mbd_machine_metrics(db, grouped["mbd"], start_ist, end_ist, plant_code)
    )
    result.update(
        _focas_machine_metrics(
            db, grouped["fanuc_focas"], start_ist, end_ist, plant_code
        )
    )
    return result


def _trace_part_number(doc):
    """Return a Trace row's configured part number, falling back to part_name."""
    value = (
        doc.get("_canonical_part_number")
        if "_canonical_part_number" in doc
        else doc.get("part_name")
    )
    return str(value or "").strip()


def _filter_trace_docs(docs, work_order=None, part_number=None):
    """Apply the optional work-order / part-number filters."""
    work_order = (work_order or "").strip()
    part_number = (part_number or "").strip()
    if not work_order and not part_number:
        return list(docs)

    filtered = []
    for doc in docs:
        if work_order and str(doc.get("work_order") or "").strip() != work_order:
            continue
        if part_number and _trace_part_number(doc) != part_number:
            continue
        filtered.append(doc)
    return filtered


def _rad_trace_summary_actual(
    db,
    trace_collection,
    start_bound,
    end_bound,
    part_numbers_by_id,
    part_numbers_by_name,
    work_order=None,
    part_number=None,
):
    """Sum eligible trace counts for configured RAD machines in the selected window."""
    rad_machines = _machines_for_line(db, "RAD")
    rad_machine_names = [
        machine["machine_name"]
        for machine in rad_machines
        if machine.get("machine_name")
    ]
    rad_machine_identifiers = [
        machine["machine_id"] for machine in rad_machines if machine.get("machine_id")
    ]
    rad_docs = _get_production_data(
        db,
        trace_collection,
        rad_machine_names,
        start_bound,
        end_bound,
        additional_machine_identifiers=rad_machine_identifiers,
    )
    rad_machine_name_keys = {
        str(machine.get("machine_name") or "").strip().casefold()
        for machine in rad_machines
    }

    for doc in rad_docs:
        partno_id = str(doc.get("partno_id") or "")
        trace_part_name = str(doc.get("part_name") or "").strip()
        direct_part_number = next(
            (
                str(doc.get(field) or "").strip()
                for field in ("part_number", "part_no", "partno")
                if str(doc.get(field) or "").strip()
            ),
            "",
        )
        doc["_canonical_part_number"] = (
            part_numbers_by_id.get(partno_id)
            or direct_part_number
            or part_numbers_by_name.get(trace_part_name.casefold())
            or (
                trace_part_name
                if trace_part_name.casefold() not in rad_machine_name_keys
                else ""
            )
        )

    filtered_rad_docs = _filter_trace_docs(rad_docs, work_order, part_number)
    return sum(_safe_int(doc.get("work_order_count")) for doc in filtered_rad_docs)


def _format_time_hhmm(dt):
    """Format a datetime as HH:MM string."""
    if not dt:
        return ""
    return dt.strftime("%H:%M")


def _format_duration(seconds):
    """Format seconds as HH:MM string."""
    if not seconds:
        return "00:00"
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    return f"{h:02d}:{m:02d}"


def _format_duration_hms(seconds):
    if seconds is None:
        return "—"
    total_seconds = max(0, int(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, second_count = divmod(remainder, 60)
    return f"{hours:02d} h {minutes:02d} m {second_count:02d} s"


@mongo_login_required
def line_monitoring_project_select(request):
    """Project/line picker page: choose a saved production line to monitor."""
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return redirect("signin")

    selected_customer = (request.session.get("selected_customer_name") or "").strip()
    if not selected_customer:
        messages.info(request, "Please select a customer first.")
        return redirect("customer_select")

    db = get_db_connection_machine(plant_code)
    line_cards = _line_cards(db)
    if not line_cards:
        messages.warning(request, "No production lines configured yet.")

    return render(
        request,
        "LineMonitoring/line_select.html",
        {
            "line_cards": line_cards,
            "selected_customer_name": selected_customer,
        },
    )


@mongo_login_required
def line_monitoring(request):
    """Monitoring page for the selected production line."""
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return redirect("signin")

    line_name = (request.GET.get("line") or "").strip()
    if not line_name:
        return redirect("line_monitoring_project_select")

    db = get_db_connection_machine(plant_code)
    line_doc = db[LINE_COLLECTION].find_one({"line_name": line_name})
    if not line_doc:
        messages.error(request, f"Line '{line_name}' was not found.")
        return redirect("line_monitoring_project_select")

    if line_name:
        request.session["selected_line_name"] = line_name

    selected_customer = (request.session.get("selected_customer_name") or "").strip()

    machines = _machines_for_line(db, line_name)

    return render(
        request,
        "LineMonitoring/line_monitoring.html",
        {
            "line_name": line_name,
            "line_machine_count": len(machines),
            "machines": machines,
            "selected_customer_name": selected_customer,
        },
    )


def _validated_production_date(raw):
    """Return a valid Y-m-d production date; defaults to today (IST)."""
    value = (raw or "").strip()
    if value:
        try:
            datetime.strptime(value, "%Y-%m-%d")
            return value
        except ValueError:
            pass
    return datetime.now(PLANT_TIMEZONE).strftime("%Y-%m-%d")


def _validated_shift(raw):
    """Return a shift ID or full-shift filter; defaults to 'all'."""
    value = (raw or "").strip().lower()
    return value if value in ("all", "fullday") or value.isdigit() else "all"


def _shift_working_seconds(shift_filter, shifts=None):
    """Working seconds available for planned production based on configured shifts."""
    windows = _shift_windows_for_date(None, shifts)
    break_seconds = 30 * 60
    if shift_filter in ("all", "fullday"):
        return max(
            0,
            sum(int((end - start).total_seconds()) for start, end in windows)
            - break_seconds * len(windows),
        )
    shift_id = int(shift_filter)
    for index, shift in enumerate(shifts or [], start=1):
        if shift.get("display_order", index) == shift_id:
            start, end = windows[index - 1]
            return max(0, int((end - start).total_seconds()) - break_seconds)
    raise ShiftConfigurationError(
        f"Shift filter {shift_filter!r} has no matching configured shift."
    )


def _build_production_dashboard_payload(
    db,
    plant_code,
    line_name,
    production_date,
    shift_filter,
    work_order=None,
    part_number=None,
    cycle_data=None,
):
    """Build the Production Monitor payload from MongoDB.

    Used by the JSON dashboard API so every live and historical refresh uses
    the same figures, boundaries, and business rules.
    """
    now = datetime.now(PLANT_TIMEZONE).replace(tzinfo=None)
    shifts = _configured_working_shifts(db, plant_code)
    production_day = datetime.strptime(production_date, "%Y-%m-%d").date()
    configured_windows = _shift_windows_for_date(production_date, shifts)
    shift_options = [
        {
            "value": str(shift.get("display_order", index)),
            "name": shift["name"],
            "start_time": shift["start_time"],
            "end_time": shift["end_time"],
            "start_day_offset": (
                configured_windows[index - 1][0].date() - production_day
            ).days,
            "end_day_offset": (
                configured_windows[index - 1][1].date() - production_day
            ).days,
            "label": (
                f"{shift['name']} " f"({shift['start_time']} - {shift['end_time']})"
            ),
        }
        for index, shift in enumerate(shifts, start=1)
    ]
    full_shift_start, full_shift_end = (
        configured_windows[0][0],
        configured_windows[-1][1],
    )

    # --- Machines assigned to this line ---
    machines = _machines_for_line(db, line_name)
    machine_names = [m["machine_name"] for m in machines if m.get("machine_name")]

    # --- Cycle-time configuration from PMS_oee_cell ---
    if cycle_data is None:
        part_names = {}
        cycle_maps = _build_oee_cycle_maps(
            db, machine_names, plant_code=plant_code, part_names=part_names
        )
    else:
        cycle_maps, part_names = cycle_data
    part_cycles = cycle_maps["parts"]
    part_plan_seconds = cycle_maps.get("part_plan_seconds", part_cycles)
    machine_plan_seconds = cycle_maps.get(
        "machine_plan_seconds", cycle_maps["machines"]
    )

    working_seconds = _shift_working_seconds(shift_filter, shifts)
    planned_qty_by_machine = get_cycle_setup_plan_qty_map(
        db,
        machine_names,
        plant_code,
        shifts=shifts,
        production_seconds=working_seconds,
    )

    # --- Selected window (plant wall clock) ---
    start_ist, end_ist = _shift_window_bounds(shift_filter, production_date, shifts)

    # --- Unplanned downtime for the selected production date and shift ---
    unplanned_downtime_minutes = _unplanned_downtime_minutes(
        db, machines, production_date, shift_filter, shifts, plant_code
    )

    # --- Trace production data ---
    trace_collection_name = _trace_collection_name(plant_code)
    convention = _timestamp_convention(db, trace_collection_name, plant_code, shifts)
    if convention == "local":
        # Stored values are the local wall clock, so the naive bounds match.
        start_bound = start_ist
        end_bound = end_ist
    else:
        start_bound = start_ist.replace(tzinfo=PLANT_TIMEZONE).astimezone(timezone.utc)
        end_bound = end_ist.replace(tzinfo=PLANT_TIMEZONE).astimezone(timezone.utc)

    window_docs = _get_production_data(
        db, trace_collection_name, machine_names, start_bound, end_bound
    )
    machine_last_activity = _latest_machine_activity(window_docs, convention)
    live_status_window = start_ist <= now < end_ist
    part_numbers_by_id = cycle_maps.get("part_numbers", {})
    part_numbers_by_name = cycle_maps.get("part_numbers_by_name", {})
    available_work_orders = set()
    available_parts = set()
    machine_name_keys = {
        str(machine.get("machine_name") or "").strip().casefold()
        for machine in machines
    }
    for doc in window_docs:
        order = str(doc.get("work_order") or "").strip()
        partno_id = str(doc.get("partno_id") or "")
        trace_part_name = str(doc.get("part_name") or "").strip()
        direct_part_number = next(
            (
                str(doc.get(field) or "").strip()
                for field in ("part_number", "part_no", "partno")
                if str(doc.get(field) or "").strip()
            ),
            "",
        )
        doc["_canonical_part_number"] = (
            part_numbers_by_id.get(partno_id)
            or direct_part_number
            or part_numbers_by_name.get(trace_part_name.casefold())
            or (
                trace_part_name
                if trace_part_name.casefold() not in machine_name_keys
                else ""
            )
        )
        part_name = _trace_part_number(doc)
        if order:
            available_work_orders.add(order)
        if part_name:
            available_parts.add(part_name)

    if part_number not in available_parts:
        part_number = ""
    docs = _filter_trace_docs(window_docs, work_order, part_number)

    # --- Hourly buckets covering the selected window ---
    bucket_start = start_ist.replace(minute=0, second=0, microsecond=0)
    chart_end = end_ist
    current_hour_index = None
    if start_ist <= now < end_ist:
        current_hour_start = now.replace(minute=0, second=0, microsecond=0)
        chart_end = min(end_ist, current_hour_start + timedelta(hours=1))
        current_hour_index = int(
            (current_hour_start - bucket_start).total_seconds() // 3600
        )
    bucket_count = max(
        1, int(math.ceil((chart_end - bucket_start).total_seconds() / 3600.0))
    )
    hourly_labels = []
    for index in range(bucket_count):
        hour = (bucket_start + timedelta(hours=index)).hour
        hourly_labels.append(f"{hour:02d}-{(hour + 1) % 24:02d}")
    hourly_units = [0] * bucket_count
    hourly_operators = [0] * bucket_count
    hourly_operator_ids = [set() for _ in range(bucket_count)]

    # --- Per-machine aggregation ---
    machine_production = {}
    operator_state = {}
    work_order_state = {}
    part_state = {}
    part_work_order_state = {}

    for doc in docs:
        machine_name = doc.get("_canonical_machine")
        if not machine_name:
            continue
        timestamp = _to_wall_clock(doc.get("timestamp"), convention)
        produced = _safe_int(doc.get("work_order_count"))
        part_name = _trace_part_number(doc)
        order = str(doc.get("work_order") or "").strip()
        operator_id = str(doc.get("operator_id") or "").strip()

        entry = machine_production.setdefault(
            machine_name,
            {
                "produced": 0,
                "ok": 0,
                "rejected": 0,
                "rework": 0,
                "wo_qty": 0,
                "entries": 0,
                "operators": set(),
                "work_orders": set(),
                "parts": set(),
                "first_timestamp": None,
                "last_timestamp": None,
            },
        )
        entry["produced"] += produced
        entry["ok"] += _safe_int(doc.get("ok_qty"))
        entry["rejected"] += _safe_int(doc.get("rejected_count"))
        entry["rework"] += _safe_int(doc.get("rework_count"))
        entry["entries"] += 1
        wo_qty = _safe_int(doc.get("wo_qty"))
        if wo_qty > entry["wo_qty"]:
            entry["wo_qty"] = wo_qty
        if order:
            entry["work_orders"].add(order)
        if part_name:
            entry["parts"].add(part_name)
        if operator_id:
            entry["operators"].add(operator_id)

        if timestamp:
            if entry["first_timestamp"] is None or timestamp < entry["first_timestamp"]:
                entry["first_timestamp"] = timestamp
            if entry["last_timestamp"] is None or timestamp > entry["last_timestamp"]:
                entry["last_timestamp"] = timestamp

            bucket_index = int((timestamp - bucket_start).total_seconds() // 3600)
            if 0 <= bucket_index < bucket_count:
                if operator_id:
                    hourly_operator_ids[bucket_index].add(operator_id)

        if operator_id:
            op = operator_state.setdefault(
                operator_id,
                {
                    "machines": set(),
                    "produced": 0,
                    "entries": 0,
                    "first_timestamp": None,
                    "last_timestamp": None,
                },
            )
            op["machines"].add(machine_name)
            op["produced"] += produced
            op["entries"] += 1
            if timestamp:
                if op["first_timestamp"] is None or timestamp < op["first_timestamp"]:
                    op["first_timestamp"] = timestamp
                if op["last_timestamp"] is None or timestamp > op["last_timestamp"]:
                    op["last_timestamp"] = timestamp

        if order:
            wo = work_order_state.setdefault(
                order,
                {
                    "machines": set(),
                    "parts": set(),
                    "lot_qty": 0,
                    "wo_qty": 0,
                    "produced": 0,
                    "entries": 0,
                },
            )
            wo["machines"].add(machine_name)
            if part_name:
                wo["parts"].add(part_name)
            # Every machine of the chain reports the same lot quantity, so
            # the work order quantity is the largest single entry (== wo_qty)
            # and never the sum over the machines of the chain.
            if produced > wo["lot_qty"]:
                wo["lot_qty"] = produced
            if wo_qty > wo["wo_qty"]:
                wo["wo_qty"] = wo_qty
            wo["produced"] += produced
            wo["entries"] += 1

        part = part_state.setdefault(
            part_name,
            {"produced": 0, "machines": set(), "work_orders": set()},
        )
        part["produced"] += produced
        part["machines"].add(machine_name)
        if order:
            part["work_orders"].add(order)

        part_work_order = part_work_order_state.setdefault(
            (part_name, order),
            {
                "produced": 0,
                "machines": set(),
                "wo_qty": 0,
            },
        )
        part_work_order["produced"] += produced
        part_work_order["machines"].add(machine_name)
        part_work_order["wo_qty"] = max(
            part_work_order["wo_qty"], _safe_int(doc.get("wo_qty"))
        )

    # Count unique operators with production records in each selected hour.
    operator_data_available = any(hourly_operator_ids)
    hourly_operators = [len(operator_ids) for operator_ids in hourly_operator_ids]
    hourly_data_available = False

    # --- Machine targets from the shared cycle-plus-setup plan configuration ---
    machine_targets = {}
    for machine in machines:
        machine_name = machine["machine_name"]
        plan_seconds = machine_plan_seconds.get(machine_name) or 0
        machine_targets[machine_name] = {
            "cycle_seconds": plan_seconds,
            "target": planned_qty_by_machine.get(machine_name) or None,
        }

    def configured_cycle_for_card(machine_name, production):
        """Resolve an unambiguous active cycle time for this machine's parts."""
        machine_parts = (
            {part_number.strip()}
            if part_number and part_number.strip()
            else production.get("parts", set())
        )
        if not machine_parts:
            return 0

        configured_cycles = []
        missing_parts = []
        for part_name in machine_parts:
            cycle_seconds = part_cycles.get(part_name, {}).get(machine_name)
            if cycle_seconds:
                configured_cycles.append(cycle_seconds)
            else:
                missing_parts.append(part_name)

        if missing_parts:
            logger.warning(
                "No active PMS_oee_cell cycleTime mapping for machine %s and "
                "production part(s) %s",
                machine_name,
                ", ".join(sorted(missing_parts)),
            )
            return 0

        unique_cycles = set(configured_cycles)
        if len(unique_cycles) != 1:
            logger.warning(
                "Cannot choose one PMS_oee_cell cycleTime for machine %s across "
                "production parts %s with cycle times %s seconds",
                machine_name,
                ", ".join(sorted(machine_parts)),
                sorted(unique_cycles),
            )
            return 0
        return next(iter(unique_cycles))

    source_metrics = _category_machine_metrics(
        db,
        machines,
        start_ist.replace(tzinfo=PLANT_TIMEZONE),
        end_ist.replace(tzinfo=PLANT_TIMEZONE),
        plant_code,
    )
    machine_card_actuals = {}
    for machine in machines:
        machine_name = machine["machine_name"]
        source_info = source_metrics.get(machine_name, {})
        category = _normalize_machine_category(machine.get("category"))
        if category not in ("fanuc", "mbd", "fanuc_focas"):
            machine_card_actuals[machine_name] = machine_production.get(
                machine_name, {}
            ).get("produced", 0)
        else:
            machine_card_actuals[machine_name] = source_info.get("actual")

    total_target = 0
    target_known = False
    for info in machine_targets.values():
        if info["target"]:
            total_target += info["target"]
            target_known = True

    total_production = sum(
        actual for actual in machine_card_actuals.values() if actual is not None
    )

    machine_running_status = {}
    for machine in machines:
        machine_name = machine["machine_name"]
        last_activity = machine_last_activity.get(machine_name)
        stale_activity = _machine_activity_is_stale(
            last_activity, now, live_status_window
        )
        actual = machine_card_actuals.get(machine_name)
        if actual is None:
            actual = machine_production.get(machine_name, {}).get("produced", 0)
        machine_running_status[machine_name] = (
            (actual or 0) > 0
        ) and not stale_activity

    # --- Machine status derived from real production activity ---
    stopped = sum(
        1
        for machine in machines
        if not machine.get("enabled", True)
        or (machine.get("status") or "").strip().lower() not in ("", "active")
    )
    running = sum(
        1
        for machine in machines
        if machine.get("enabled", True)
        and (machine.get("status") or "").strip().lower() in ("", "active")
        and machine_running_status[machine["machine_name"]]
    )
    idle = max(0, len(machines) - running - stopped)
    achievement = None
    ring_offset = None
    if target_known and total_target:
        achievement = round((total_production / total_target) * 100, 1)
        ring_offset = round(100 - achievement, 1)

    # --- Machine cards for the production flow ---
    current_hour_units = {}
    for doc in docs:
        machine_name = doc.get("_canonical_machine")
        timestamp = _to_wall_clock(doc.get("timestamp"), convention)
        if not machine_name or not timestamp:
            continue
        if timestamp.hour != now.hour:
            continue
        current_hour_units[machine_name] = current_hour_units.get(
            machine_name, 0
        ) + _safe_int(doc.get("work_order_count"))

    machine_cards = []
    for index, machine in enumerate(machines):
        machine_name = machine["machine_name"]
        production = machine_production.get(machine_name, {})
        info = machine_targets.get(machine_name, {"cycle_seconds": 0, "target": None})
        source_info = source_metrics.get(machine_name, {})
        cycle_seconds = configured_cycle_for_card(machine_name, production)
        target = info["target"]
        produced = production.get("produced", 0)
        category = _normalize_machine_category(machine.get("category"))
        card_actual = machine_card_actuals[machine_name]
        runtime_seconds = source_info.get("runtime_seconds")
        category_has_metrics = category in ("fanuc", "mbd", "fanuc_focas")
        card_part_count = (
            source_info.get("part_count") if category_has_metrics else None
        )
        displayed_actual = card_actual
        if runtime_seconds is None:
            runtime_display = "—"
        elif category == "mbd":
            runtime_display = f"{runtime_seconds / 60:.1f} min"
        else:
            runtime_display = f"{runtime_seconds / 3600:.1f} h"

        machine_is_disabled = not machine.get("enabled", True) or (
            machine.get("status") or ""
        ).strip().lower() not in ("", "active")
        if machine_is_disabled:
            status = "Stopped"
            status_class = "stopped"
        elif machine_running_status[machine_name]:
            status = "Running"
            status_class = "running"
        else:
            status = "Idle"
            status_class = "idle"

        last_activity = machine_last_activity.get(machine_name)
        idle_seconds = (
            (now - last_activity).total_seconds()
            if status == "Idle" and live_status_window and last_activity
            else None
        )
        unplanned_minutes = unplanned_downtime_minutes.get(machine_name)

        card_achievement = None
        if target and displayed_actual is not None:
            card_achievement = round((displayed_actual / target) * 100, 1)
        card_achievement_scale = (
            min(max(card_achievement, 0), 100) / 100
            if card_achievement is not None
            else 0
        )

        machine_cards.append(
            {
                "key": f"machine-{index}",
                "machine_name": machine_name,
                "machine_type": machine.get("machine_type") or "",
                "status": status,
                "status_class": status_class,
                "work_order": ", ".join(sorted(production.get("work_orders", set())))
                or "—",
                "part_no": ", ".join(sorted(production.get("parts", set()))) or "—",
                "operators": len(production.get("operators", set())) or 0,
                "operator_ids": sorted(production.get("operators", set())),
                "today_production": displayed_actual,
                "current_hour": current_hour_units.get(machine_name),
                "cycle_time": (f"{cycle_seconds / 60:.2f}" if cycle_seconds else "—"),
                "cycle_time_seconds": cycle_seconds,
                "target": target,
                "runtime": runtime_display,
                "runtime_seconds": runtime_seconds,
                "idle_time_display": _format_duration_hms(idle_seconds),
                "unplanned_downtime_minutes": unplanned_minutes,
                "unplanned_downtime_display": _format_duration_hms(
                    unplanned_minutes * 60 if unplanned_minutes is not None else None
                ),
                "part_count": card_part_count,
                "actual_source": (
                    source_info.get("source") if category_has_metrics else "trace"
                ),
                "achievement": card_achievement,
                "achievement_scale": card_achievement_scale,
                "achievement_width": card_achievement_scale * 100,
            }
        )

    # --- Part-wise production ---
    part_wise = []
    for index, ((part_no, order), data) in enumerate(
        sorted(
            part_work_order_state.items(),
            key=lambda item: -item[1]["produced"],
        ),
        1,
    ):
        cycle_targets = [
            int(working_seconds // plan_seconds)
            for machine_name in data["machines"]
            if (plan_seconds := part_plan_seconds.get(part_no, {}).get(machine_name))
        ]
        part_target = min(cycle_targets) if cycle_targets else None
        if not part_target:
            part_target = data["wo_qty"] or None
        part_wise.append(
            {
                "no": index,
                "part_no": part_no or "—",
                "name": part_names.get(part_no) or "—",
                "wo": order or "—",
                "quantity": data["produced"],
                "target": part_target,
                "achievement": (
                    round((data["produced"] / part_target) * 100, 1)
                    if part_target is not None
                    else None
                ),
            }
        )

    part_targets = {}
    for row in part_wise:
        target = part_targets.setdefault(
            row["part_no"], {"total": 0, "available": True}
        )
        if row["target"] is None:
            target["available"] = False
        else:
            target["total"] += row["target"]

    trace_total_target = None
    if part_wise and all(row["target"] is not None for row in part_wise):
        candidate_target = sum(row["target"] for row in part_wise)
        if candidate_target > 0:
            trace_total_target = candidate_target

    category_source_machines = [
        machine["machine_name"]
        for machine in machines
        if _normalize_machine_category(machine.get("category"))
        in ("fanuc", "mbd", "fanuc_focas")
    ]
    source_machine_metadata = {}
    source_rows = []
    selected_source_machines = set()
    machine_parts = {}
    for configured_part, configured_machines in cycle_maps.get(
        "part_machines", {}
    ).items():
        part_label = (
            part_numbers_by_name.get(str(configured_part).casefold())
            or str(configured_part).strip()
        )
        for machine_name in configured_machines:
            machine_parts.setdefault(machine_name, set()).add(part_label)

    if category_source_machines:
        from core.views.hourlyreport import _get_hourly_data, _machine_plan_metadata

        source_machine_metadata = _machine_plan_metadata(db, category_source_machines)
        selected_source_machines = set(category_source_machines)
        if work_order:
            selected_source_machines.intersection_update(
                doc.get("_canonical_machine") for doc in docs
            )
        if part_number:
            known_part_labels = {
                label for labels in machine_parts.values() for label in labels
            }
            configured_part_machines = {
                machine_name
                for machine_name, labels in machine_parts.items()
                if part_number in labels
            }
            if part_number not in known_part_labels:
                configured_part_machines = {
                    machine_name
                    for machine_name, metadata in source_machine_metadata.items()
                    if str(metadata.get("part_number") or "").strip() == part_number
                }
            selected_source_machines.intersection_update(configured_part_machines)

        source_rows, _, _ = _get_hourly_data(
            sorted(selected_source_machines),
            start_ist.replace(tzinfo=PLANT_TIMEZONE).astimezone(timezone.utc),
            end_ist.replace(tzinfo=PLANT_TIMEZONE).astimezone(timezone.utc),
            db,
            PLANT_TIMEZONE,
        )
        source_by_hour = {
            row.get("hour"): row for row in source_rows if row.get("hour")
        }
        source_units = []
        for index in range(bucket_count):
            hour_key = (bucket_start + timedelta(hours=index)).strftime(
                "%Y-%m-%d %H:00"
            )
            row = source_by_hour.get(hour_key, {})
            source_units.append(
                sum(_safe_int(row.get(name)) for name in selected_source_machines)
            )
        if source_rows:
            hourly_units = source_units
            hourly_data_available = True
        else:
            hourly_units = [0] * bucket_count
            hourly_data_available = False
    else:
        hourly_units = [0] * bucket_count
        hourly_data_available = False

    trace_total_production = sum(hourly_units) if hourly_data_available else 0

    source_counts_by_part = {}
    for machine_name in selected_source_machines:
        if part_number:
            part_labels = {part_number}
        else:
            part_labels = machine_parts.get(machine_name, set())
            if not part_labels:
                metadata = source_machine_metadata.get(machine_name, {})
                fallback_part = str(metadata.get("part_number") or "").strip()
                if fallback_part:
                    part_labels = {fallback_part}
        if len(part_labels) != 1:
            continue
        part_label = next(iter(part_labels))
        count = sum(_safe_int(row.get(machine_name)) for row in source_rows)
        source_counts_by_part[part_label] = (
            source_counts_by_part.get(part_label, 0) + count
        )

    # --- Production summary (doughnut) ---
    production_summary = []
    colors = ["#06d6a0", "#4cc9f0", "#f72585", "#7209b7", "#4361ee"]
    summary_chart_total = sum(source_counts_by_part.values())
    summary_actual = _rad_trace_summary_actual(
        db,
        trace_collection_name,
        start_bound,
        end_bound,
        part_numbers_by_id,
        part_numbers_by_name,
        work_order=work_order,
        part_number=part_number,
    )
    total_for_share = summary_chart_total or 1
    ranked_source_parts = sorted(
        source_counts_by_part.items(), key=lambda item: -item[1]
    )
    for index, (part_label, produced) in enumerate(ranked_source_parts):
        hue = int((index * 137.508) % 360)
        part_target = part_targets.get(part_label)
        production_summary.append(
            {
                "label": part_label,
                "count": produced,
                "planned": (
                    part_target["total"]
                    if part_target and part_target["available"]
                    else None
                ),
                "share": round((produced / total_for_share) * 100, 1),
                "color": (
                    colors[index] if index < len(colors) else f"hsl({hue}, 72%, 52%)"
                ),
            }
        )

    if (
        trace_total_target is None
        and not work_order
        and not part_number
        and target_known
        and total_target
    ):
        trace_total_target = total_target
    trace_achievement = (
        round((trace_total_production / trace_total_target) * 100, 1)
        if trace_total_target
        else None
    )

    # --- Work order summary ---
    work_order_summary = []
    for index, (order, data) in enumerate(
        sorted(work_order_state.items(), key=lambda item: -item[1]["produced"]), 1
    ):
        # The lot moves through every machine of the chain, so the work
        # order target is the slowest machine of that chain (the bottleneck).
        machine_targets_wo = [
            machine_targets.get(machine_name, {}).get("target") or 0
            for machine_name in data["machines"]
        ]
        machine_targets_wo = [value for value in machine_targets_wo if value]
        target = min(machine_targets_wo) if machine_targets_wo else None
        if not target:
            target = data["wo_qty"] or None
        produced = data["lot_qty"]
        balance = (target - produced) if target else None
        if produced >= target if target else False:
            status = "Complete"
        elif produced > 0:
            status = "In Progress"
        else:
            status = "Pending"
        work_order_summary.append(
            {
                "no": index,
                "wo": order,
                "part_no": ", ".join(sorted(data["parts"])) or "—",
                "machines": len(data["machines"]),
                "produced": produced,
                "target": target,
                "balance": balance,
                "status": status,
                "achievement": (
                    round((produced / target) * 100, 1) if target else None
                ),
            }
        )

    # --- Active operators ---
    active_operators = []
    for index, (operator_id, data) in enumerate(
        sorted(
            operator_state.items(),
            key=lambda item: (
                item[1].get("first_timestamp")
                or datetime.min.replace(tzinfo=timezone.utc)
            ),
        ),
        1,
    ):
        first = data.get("first_timestamp")
        last = data.get("last_timestamp")
        since = _format_time_hhmm(first) if first else "—"
        duration = "—"
        if first and last:
            seconds = int((last - first).total_seconds())
            duration = _format_duration(seconds)
        active_operators.append(
            {
                "no": index,
                "emp_id": operator_id,
                "name": operator_id,
                "machine": ", ".join(sorted(data["machines"])) or "—",
                "since": since,
                "duration": duration,
                "status": "Working" if data["produced"] else "Idle",
            }
        )

    # --- Machine-wise production ---
    machine_wise = []
    for index, machine in enumerate(machines, 1):
        machine_name = machine["machine_name"]
        production = machine_production.get(machine_name, {})
        info = machine_targets.get(machine_name, {"cycle_seconds": 0, "target": None})
        target = info["target"]
        produced = machine_card_actuals.get(machine_name)
        machine_wise.append(
            {
                "no": index,
                "machine": machine_name,
                "wo": ", ".join(sorted(production.get("work_orders", set()))) or "—",
                "part_no": ", ".join(sorted(production.get("parts", set()))) or "—",
                "quantity": produced,
                "target": target,
                "status": (
                    "Running" if produced is not None and produced > 0 else "Idle"
                ),
                "achievement": (
                    round((produced / target) * 100, 1)
                    if target and produced is not None
                    else None
                ),
            }
        )

    period_label = (
        "Today"
        if production_date == now.strftime("%Y-%m-%d")
        else now.strptime(production_date, "%Y-%m-%d").strftime("%d %b %Y")
    )

    return {
        "line_name": line_name,
        "machines": machines,
        "line_machine_count": len(machines),
        "production_date": production_date,
        "period_label": period_label,
        "current_time": now.strftime("%I:%M:%S %p"),
        "shift_filter": shift_filter,
        "shift_options": shift_options,
        "full_shift_start_time": shifts[0]["start_time"],
        "full_shift_end_time": shifts[-1]["end_time"],
        "full_shift_start_day_offset": (full_shift_start.date() - production_day).days,
        "full_shift_end_day_offset": (full_shift_end.date() - production_day).days,
        "window_start": start_ist.strftime("%d %b %Y %H:%M"),
        "window_end": end_ist.strftime("%d %b %Y %H:%M"),
        "work_order_filter": work_order or "",
        "part_filter": part_number or "",
        "total_machines": len(machines),
        "running": running,
        "idle": idle,
        "stopped": stopped,
        "active_operator_count": len(operator_state),
        "total_production": total_production,
        "trace_total_production": trace_total_production,
        "trace_total_target": trace_total_target,
        "trace_achievement": trace_achievement,
        "summary_actual": summary_actual,
        "summary_planned": trace_total_target,
        "summary_achievement": (
            round((summary_actual / trace_total_target) * 100, 1)
            if trace_total_target
            else None
        ),
        "total_target": total_target if target_known else None,
        "achievement": achievement,
        "ring_offset": ring_offset,
        "has_production": bool(docs)
        or trace_total_production > 0
        or any((metric.get("actual") or 0) > 0 for metric in source_metrics.values()),
        "record_count": len(docs),
        "machine_cards": machine_cards,
        "hourly_labels": hourly_labels,
        "hourly_units": hourly_units,
        "hourly_current_index": current_hour_index,
        "hourly_data_available": hourly_data_available,
        "hourly_operators": hourly_operators,
        "hourly_operator_data_available": operator_data_available,
        "part_wise": part_wise,
        "production_summary": production_summary,
        "work_order_summary": work_order_summary,
        "active_operators": active_operators,
        "machine_wise": machine_wise,
        "available_work_orders": sorted(available_work_orders),
        "available_parts": sorted(available_parts),
    }


@mongo_login_required
def line_monitoring_dashboard(request):
    """Production Monitoring Dashboard for a selected line.

    Shows the reference Live Production Monitor layout backed by actual
    MongoDB data from PMS_oee_cell, PMS_machine_info, and PCB_Trace.

    Header filters, KPI cards, machine production flow, hourly chart,
    part-wise table, summary doughnut, work order table, operator table,
    machine-wise table — all populated from live data sources.
    """
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return redirect("signin")

    line_name = (request.GET.get("line") or "").strip()
    if not line_name:
        return redirect("line_monitoring_project_select")

    db = get_db_connection_machine(plant_code)
    line_doc = db[LINE_COLLECTION].find_one({"line_name": line_name})
    if not line_doc:
        messages.error(request, f"Line '{line_name}' was not found.")
        return redirect("line_monitoring_project_select")

    if line_name:
        request.session["selected_line_name"] = line_name

    selected_customer = (request.session.get("selected_customer_name") or "").strip()

    production_date = _validated_production_date(request.GET.get("date"))
    end_date_param = request.GET.get("end_date")
    end_date = _validated_production_date(end_date_param) if end_date_param else None
    requested_shift = _validated_shift(request.GET.get("shift"))
    part_number = (request.GET.get("part") or "").strip()
    now = datetime.now(PLANT_TIMEZONE)
    shifts = []
    shift_options = []
    full_shift_start_time = ""
    full_shift_end_time = ""
    full_shift_start_day_offset = 0
    full_shift_end_day_offset = 0
    shift_filter = requested_shift

    try:
        shifts = _configured_working_shifts(db, plant_code)
    except ShiftConfigurationError as exc:
        logger.error("Line Monitoring shift configuration error: %s", exc)
        shift_filter = "all"
    else:
        production_day = datetime.strptime(production_date, "%Y-%m-%d").date()
        configured_windows = _shift_windows_for_date(production_date, shifts)
        shift_options = [
            {
                "value": str(shift.get("display_order", index)),
                "name": shift["name"],
                "start_time": shift["start_time"],
                "end_time": shift["end_time"],
                "start_day_offset": (
                    configured_windows[index - 1][0].date() - production_day
                ).days,
                "end_day_offset": (
                    configured_windows[index - 1][1].date() - production_day
                ).days,
                "label": (
                    f"{shift['name']} " f"({shift['start_time']} - {shift['end_time']})"
                ),
            }
            for index, shift in enumerate(shifts, start=1)
        ]
        if requested_shift != "all" and requested_shift not in {
            option["value"] for option in shift_options
        }:
            shift_filter = "all"
        full_shift_start_time = shifts[0]["start_time"]
        full_shift_end_time = shifts[-1]["end_time"]
        full_shift_start_day_offset = (
            configured_windows[0][0].date() - production_day
        ).days
        full_shift_end_day_offset = (
            configured_windows[-1][1].date() - production_day
        ).days

    period_label = (
        "Today"
        if production_date == now.strftime("%Y-%m-%d")
        else datetime.strptime(production_date, "%Y-%m-%d").strftime("%d %b %Y")
    )
    payload = {
        "line_name": line_name,
        "line_machine_count": "Loading machines…",
        "production_date": production_date,
        "period_label": period_label,
        "current_time": now.strftime("%I:%M:%S %p"),
        "shift_filter": shift_filter,
        "shift_options": shift_options,
        "full_shift_start_time": full_shift_start_time,
        "full_shift_end_time": full_shift_end_time,
        "full_shift_start_day_offset": full_shift_start_day_offset,
        "full_shift_end_day_offset": full_shift_end_day_offset,
        "part_filter": part_number,
        "total_machines": "—",
        "running": "—",
        "idle": "—",
        "stopped": "—",
        "active_operator_count": "—",
        "total_production": "—",
        "total_target": None,
        "ring_offset": None,
        "achievement": None,
        "machine_cards": [],
        "machine_wise": [],
        "work_order_summary": [],
        "active_operators": [],
        "part_wise": [],
        "production_summary": [],
        "hourly_labels": [],
        "hourly_units": [],
        "hourly_data_available": False,
        "summary_actual": "—",
        "summary_planned": None,
        "summary_achievement": None,
        "has_production": False,
        "available_work_orders": [],
        "available_parts": [],
    }
    payload["selected_customer_name"] = selected_customer

    return render(
        request,
        "LineMonitoring/line_production_dashboard.html",
        payload,
    )


def _production_dashboard_cache_key(
    plant_code,
    line_name,
    production_date,
    shift_filter,
    work_order,
    part_number,
):
    """Return a short cache key for one dashboard filter selection."""
    cache_identity = "\0".join(
        (
            str(plant_code),
            line_name,
            production_date,
            shift_filter,
            work_order,
            part_number,
        )
    )
    digest = hashlib.sha256(cache_identity.encode("utf-8")).hexdigest()
    return f"line-production-dashboard-v2:{digest}"


def _production_dashboard_cycle_cache_key(plant_code, line_name, part_number):
    """Return a stable Redis key for line cycle-time configuration."""
    digest = hashlib.sha256(
        "\0".join((str(plant_code), line_name, part_number)).encode("utf-8")
    ).hexdigest()
    return f"line-production-cycle-maps-v2:{digest}"


def _build_machine_plan_payload(
    db,
    plant_code,
    line_name,
    production_date,
    shift_filter,
    part_number,
    cycle_data=None,
):
    """Build the lightweight machine-plan section without reading trace data."""
    machines = _machines_for_line(db, line_name)
    shifts = _configured_working_shifts(db, plant_code)
    working_seconds = _shift_working_seconds(shift_filter, shifts)
    planned_qty_by_machine = get_cycle_setup_plan_qty_map(
        db,
        [machine["machine_name"] for machine in machines],
        plant_code,
        shifts=shifts,
        production_seconds=working_seconds,
    )
    if cycle_data is None:
        part_names = {}
        cycle_maps = _build_oee_cycle_maps(
            db,
            [machine["machine_name"] for machine in machines],
            plant_code=plant_code,
            part_names=part_names,
        )
        cycle_data = (cycle_maps, part_names)
    else:
        cycle_maps, part_names = cycle_data
    machine_cards = []
    for index, machine in enumerate(machines):
        machine_name = machine["machine_name"]
        cycle_seconds = (
            cycle_maps.get("parts", {}).get(part_number, {}).get(machine_name)
            if part_number
            else None
        ) or cycle_maps.get("machines", {}).get(machine_name)
        plan_seconds = (
            cycle_maps.get("part_plan_seconds", {})
            .get(part_number, {})
            .get(machine_name)
            if part_number
            else None
        ) or cycle_maps.get("machine_plan_seconds", {}).get(machine_name)
        plan_seconds = plan_seconds or cycle_seconds
        machine_is_disabled = not machine.get("enabled", True) or (
            (machine.get("status") or "").strip().lower() not in ("", "active")
        )
        machine_cards.append(
            {
                "key": f"machine-{index}",
                "machine_name": machine_name,
                "status": "Stopped" if machine_is_disabled else "Idle",
                "status_class": "stopped" if machine_is_disabled else "idle",
                "cycle_time_seconds": cycle_seconds,
                "target": (
                    int(working_seconds // plan_seconds)
                    if part_number and plan_seconds
                    else planned_qty_by_machine.get(machine_name) or None
                ),
            }
        )
    return (
        {
            "line_name": line_name,
            "production_date": production_date,
            "shift_filter": shift_filter,
            "work_order_filter": "",
            "part_filter": part_number or "",
            "machine_cards": machine_cards,
        },
        cycle_data,
    )


def _dashboard_section_fields(payload, fields):
    return {field: payload[field] for field in fields}


def _dashboard_kpis_payload(payload):
    return _dashboard_section_fields(
        payload,
        (
            "line_name",
            "production_date",
            "period_label",
            "shift_filter",
            "work_order_filter",
            "part_filter",
            "total_machines",
            "running",
            "idle",
            "stopped",
            "active_operator_count",
            "total_production",
            "total_target",
            "achievement",
            "ring_offset",
            "has_production",
            "window_start",
            "window_end",
            "available_work_orders",
            "available_parts",
        ),
    )


def _dashboard_machine_actuals_payload(payload):
    fields = (
        "machine_name",
        "status",
        "status_class",
        "today_production",
        "current_hour",
        "achievement",
    )
    return {
        "machine_cards": [
            _dashboard_section_fields(card, fields) for card in payload["machine_cards"]
        ]
    }


def _dashboard_machine_runtime_payload(payload):
    return {
        "machine_cards": [
            {
                "machine_name": card["machine_name"],
                "runtime": card.get("runtime"),
                "idle_time_display": card.get("idle_time_display", "—"),
            }
            for card in payload["machine_cards"]
        ]
    }


def _dashboard_machine_downtime_payload(payload):
    return {
        "machine_cards": [
            {
                "machine_name": card["machine_name"],
                "unplanned_downtime_minutes": card.get("unplanned_downtime_minutes"),
                "unplanned_downtime_display": card.get("unplanned_downtime_display")
                or _format_duration_hms(
                    card.get("unplanned_downtime_minutes") * 60
                    if card.get("unplanned_downtime_minutes") is not None
                    else None
                ),
            }
            for card in payload["machine_cards"]
        ]
    }


def _dashboard_hourly_payload(payload):
    return _dashboard_section_fields(
        payload,
        (
            "hourly_labels",
            "hourly_units",
            "hourly_current_index",
            "hourly_data_available",
        ),
    )


def _dashboard_production_summary_payload(payload):
    return _dashboard_section_fields(
        payload,
        (
            "summary_actual",
            "summary_planned",
            "summary_achievement",
            "period_label",
            "production_summary",
            "part_wise",
            "active_operators",
        ),
    )


def _dashboard_work_order_summary_payload(payload):
    return _dashboard_section_fields(payload, ("work_order_summary",))


def _dashboard_machine_wise_payload(payload):
    return _dashboard_section_fields(payload, ("machine_wise",))


def _dashboard_machine_list_payload(payload):
    return {
        "machine_cards": [
            {
                **card,
                "idle_time_display": card.get("idle_time_display", "—"),
                "unplanned_downtime_display": card.get("unplanned_downtime_display")
                or _format_duration_hms(
                    card.get("unplanned_downtime_minutes") * 60
                    if card.get("unplanned_downtime_minutes") is not None
                    else None
                ),
            }
            for card in payload["machine_cards"]
        ]
    }


_PRODUCTION_DASHBOARD_SECTION_BUILDERS = {
    "kpis": _dashboard_kpis_payload,
    "machine-actuals": _dashboard_machine_actuals_payload,
    "machine-downtime": _dashboard_machine_downtime_payload,
    "machine-runtime": _dashboard_machine_runtime_payload,
    "hourly": _dashboard_hourly_payload,
    "production-summary": _dashboard_production_summary_payload,
    "work-order-summary": _dashboard_work_order_summary_payload,
    "machine-wise": _dashboard_machine_wise_payload,
    "machine-list": _dashboard_machine_list_payload,
}


def _build_dashboard_kpis_payload(
    db,
    plant_code,
    line_name,
    production_date,
    shift_filter,
    work_order,
    part_number,
    cycle_data=None,
):
    """Build only the top-line KPI values and filter options."""
    now = datetime.now(PLANT_TIMEZONE).replace(tzinfo=None)
    shifts = _configured_working_shifts(db, plant_code)
    machines = _machines_for_line(db, line_name)
    if cycle_data is None:
        part_names = {}
        cycle_maps = _build_oee_cycle_maps(
            db,
            [machine["machine_name"] for machine in machines],
            plant_code=plant_code,
            part_names=part_names,
        )
        cycle_data = (cycle_maps, part_names)
    else:
        cycle_maps, part_names = cycle_data

    working_seconds = _shift_working_seconds(shift_filter, shifts)
    start_ist, end_ist = _shift_window_bounds(shift_filter, production_date, shifts)
    trace_collection_name = _trace_collection_name(plant_code)
    convention = _timestamp_convention(db, trace_collection_name, plant_code, shifts)
    if convention == "local":
        start_bound, end_bound = start_ist, end_ist
    else:
        start_bound = start_ist.replace(tzinfo=PLANT_TIMEZONE).astimezone(timezone.utc)
        end_bound = end_ist.replace(tzinfo=PLANT_TIMEZONE).astimezone(timezone.utc)

    machine_names = [machine["machine_name"] for machine in machines]
    planned_qty_by_machine = get_cycle_setup_plan_qty_map(
        db,
        machine_names,
        plant_code,
        shifts=shifts,
        production_seconds=working_seconds,
    )
    window_docs = _get_production_data(
        db, trace_collection_name, machine_names, start_bound, end_bound
    )
    machine_last_activity = _latest_machine_activity(window_docs, convention)
    live_status_window = start_ist <= now < end_ist
    part_numbers_by_id = cycle_maps.get("part_numbers", {})
    part_numbers_by_name = cycle_maps.get("part_numbers_by_name", {})
    machine_name_keys = {name.strip().casefold() for name in machine_names}
    available_work_orders = set()
    available_parts = set()
    for doc in window_docs:
        order = str(doc.get("work_order") or "").strip()
        partno_id = str(doc.get("partno_id") or "")
        trace_part_name = str(doc.get("part_name") or "").strip()
        direct_part_number = next(
            (
                str(doc.get(field) or "").strip()
                for field in ("part_number", "part_no", "partno")
                if str(doc.get(field) or "").strip()
            ),
            "",
        )
        doc["_canonical_part_number"] = (
            part_numbers_by_id.get(partno_id)
            or direct_part_number
            or part_numbers_by_name.get(trace_part_name.casefold())
            or (
                trace_part_name
                if trace_part_name.casefold() not in machine_name_keys
                else ""
            )
        )
        normalized_part = _trace_part_number(doc)
        if order:
            available_work_orders.add(order)
        if normalized_part:
            available_parts.add(normalized_part)

    if part_number not in available_parts:
        part_number = ""
    docs = _filter_trace_docs(window_docs, work_order, part_number)
    trace_actuals = {}
    operator_ids = set()
    for doc in docs:
        machine_name = doc.get("_canonical_machine")
        if machine_name:
            trace_actuals[machine_name] = trace_actuals.get(
                machine_name, 0
            ) + _safe_int(doc.get("work_order_count"))
        operator_id = str(doc.get("operator_id") or "").strip()
        if operator_id:
            operator_ids.add(operator_id)

    source_metrics = _category_machine_metrics(
        db,
        machines,
        start_ist.replace(tzinfo=PLANT_TIMEZONE),
        end_ist.replace(tzinfo=PLANT_TIMEZONE),
        plant_code,
    )
    machine_targets = {}
    machine_actuals = {}
    machine_names_with_production = set()
    for machine in machines:
        name = machine["machine_name"]
        machine_targets[name] = planned_qty_by_machine.get(name) or None
        category = _normalize_machine_category(machine.get("category"))
        if category in ("fanuc", "mbd", "fanuc_focas"):
            actual = source_metrics.get(name, {}).get("actual")
        else:
            actual = trace_actuals.get(name, 0)
        machine_actuals[name] = actual
        activity_count = trace_actuals.get(name, 0) if actual is None else actual
        if (activity_count or 0) > 0:
            machine_names_with_production.add(name)

    known_targets = [target for target in machine_targets.values() if target]
    total_target = sum(known_targets) if known_targets else None
    total_production = sum(
        actual for actual in machine_actuals.values() if actual is not None
    )
    stopped = sum(
        1
        for machine in machines
        if not machine.get("enabled", True)
        or (machine.get("status") or "").strip().lower() not in ("", "active")
    )
    running = sum(
        1
        for machine in machines
        if machine.get("enabled", True)
        and (machine.get("status") or "").strip().lower() in ("", "active")
        and machine["machine_name"] in machine_names_with_production
        and not _machine_activity_is_stale(
            machine_last_activity.get(machine["machine_name"]),
            now,
            live_status_window,
        )
    )
    idle = max(0, len(machines) - running - stopped)
    achievement = (
        round((total_production / total_target) * 100, 1) if total_target else None
    )
    period_label = (
        "Today"
        if production_date == now.strftime("%Y-%m-%d")
        else datetime.strptime(production_date, "%Y-%m-%d").strftime("%d %b %Y")
    )

    return {
        "line_name": line_name,
        "production_date": production_date,
        "period_label": period_label,
        "shift_filter": shift_filter,
        "work_order_filter": work_order or "",
        "part_filter": part_number or "",
        "total_machines": len(machines),
        "running": running,
        "idle": idle,
        "stopped": stopped,
        "active_operator_count": len(operator_ids),
        "total_production": total_production,
        "total_target": total_target,
        "achievement": achievement,
        "ring_offset": round(100 - achievement, 1) if achievement is not None else None,
        "has_production": bool(docs)
        or any((metric.get("actual") or 0) > 0 for metric in source_metrics.values()),
        "window_start": start_ist.strftime("%d %b %Y %H:%M"),
        "window_end": end_ist.strftime("%d %b %Y %H:%M"),
        "available_work_orders": sorted(available_work_orders),
        "available_parts": sorted(available_parts),
        "_cycle_data": cycle_data,
    }


def _line_monitoring_dashboard_section_response(request, section):
    """Build one requested dashboard section, reusing a Redis snapshot.

    KPI and machine-plan endpoints are lightweight. The first actuals request
    creates the shared heavy snapshot for the remaining production sections.
    """
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return JsonResponse(
            {"success": False, "error": "Your session has expired."}, status=401
        )

    line_name = (request.GET.get("line") or "").strip()
    if not line_name:
        return JsonResponse(
            {"success": False, "error": "A production line is required."}, status=400
        )

    production_date = _validated_production_date(request.GET.get("date"))
    shift_filter = _validated_shift(request.GET.get("shift"))
    work_order = (request.GET.get("work_order") or "").strip()
    part_number = (request.GET.get("part") or "").strip()

    if section not in {"all", "machine-plan", *_PRODUCTION_DASHBOARD_SECTION_BUILDERS}:
        return JsonResponse(
            {"success": False, "error": "Unknown dashboard section."}, status=404
        )

    cache_key = _production_dashboard_cache_key(
        plant_code,
        line_name,
        production_date,
        shift_filter,
        work_order,
        part_number,
    )
    cycle_cache_key = _production_dashboard_cycle_cache_key(
        plant_code, line_name, part_number
    )

    try:
        if section == "machine-plan":
            db = get_db_connection_machine(plant_code)
            if not db[LINE_COLLECTION].find_one({"line_name": line_name}):
                return JsonResponse(
                    {"success": False, "error": f"Line '{line_name}' was not found."},
                    status=404,
                )
            try:
                cycle_data = cache.get(cycle_cache_key)
            except Exception:
                logger.exception(
                    "Line Monitoring dashboard cycle-map cache read failed "
                    "(plant=%s line=%s)",
                    plant_code,
                    line_name,
                )
                return JsonResponse(
                    {
                        "success": False,
                        "error": "Dashboard Redis cache is unavailable.",
                    },
                    status=503,
                )
            payload, cycle_data = _build_machine_plan_payload(
                db,
                plant_code,
                line_name,
                production_date,
                shift_filter,
                part_number,
                cycle_data=cycle_data,
            )
            if cycle_data is not None:
                try:
                    cache.set(cycle_cache_key, cycle_data, timeout=900)
                except Exception:
                    logger.exception(
                        "Line Monitoring dashboard cycle-map cache write failed "
                        "(plant=%s line=%s)",
                        plant_code,
                        line_name,
                    )
                    return JsonResponse(
                        {
                            "success": False,
                            "error": "Dashboard Redis cache is unavailable.",
                        },
                        status=503,
                    )
        elif section == "kpis":
            db = get_db_connection_machine(plant_code)
            if not db[LINE_COLLECTION].find_one({"line_name": line_name}):
                return JsonResponse(
                    {"success": False, "error": f"Line '{line_name}' was not found."},
                    status=404,
                )
            try:
                cycle_data = cache.get(cycle_cache_key)
            except Exception:
                logger.exception(
                    "Line Monitoring dashboard cycle-map cache read failed "
                    "(plant=%s line=%s)",
                    plant_code,
                    line_name,
                )
                return JsonResponse(
                    {
                        "success": False,
                        "error": "Dashboard Redis cache is unavailable.",
                    },
                    status=503,
                )
            cached_cycle_data = cycle_data
            payload = _build_dashboard_kpis_payload(
                db,
                plant_code,
                line_name,
                production_date,
                shift_filter,
                work_order,
                part_number,
                cycle_data=cycle_data,
            )
            cycle_data = payload.pop("_cycle_data")
            if cycle_data is not None and cached_cycle_data is None:
                try:
                    cache.set(cycle_cache_key, cycle_data, timeout=900)
                except Exception:
                    logger.exception(
                        "Line Monitoring dashboard cycle-map cache write failed "
                        "(plant=%s line=%s)",
                        plant_code,
                        line_name,
                    )
                    return JsonResponse(
                        {
                            "success": False,
                            "error": "Dashboard Redis cache is unavailable.",
                        },
                        status=503,
                    )
        elif section == "all":
            db = get_db_connection_machine(plant_code)
            if not db[LINE_COLLECTION].find_one({"line_name": line_name}):
                return JsonResponse(
                    {"success": False, "error": f"Line '{line_name}' was not found."},
                    status=404,
                )
            payload = _build_production_dashboard_payload(
                db,
                plant_code,
                line_name,
                production_date,
                shift_filter,
                work_order=work_order,
                part_number=part_number,
            )
        else:
            try:
                cached_payload = cache.get(cache_key)
            except Exception:
                logger.exception(
                    "Line Monitoring dashboard cache read failed "
                    "(plant=%s line=%s section=%s)",
                    plant_code,
                    line_name,
                    section,
                )
                return JsonResponse(
                    {
                        "success": False,
                        "error": "Dashboard data cache is unavailable. Please refresh.",
                    },
                    status=503,
                )

            if cached_payload is None and section not in {
                "machine-actuals",
                "machine-list",
            }:
                return JsonResponse(
                    {
                        "success": False,
                        "error": "Dashboard refresh expired. Please refresh the page.",
                    },
                    status=409,
                )

            if cached_payload is None:
                db = get_db_connection_machine(plant_code)
                if not db[LINE_COLLECTION].find_one({"line_name": line_name}):
                    return JsonResponse(
                        {
                            "success": False,
                            "error": f"Line '{line_name}' was not found.",
                        },
                        status=404,
                    )
                try:
                    cycle_data = cache.get(cycle_cache_key)
                except Exception:
                    logger.exception(
                        "Line Monitoring dashboard cycle-map cache read failed "
                        "(plant=%s line=%s)",
                        plant_code,
                        line_name,
                    )
                    return JsonResponse(
                        {
                            "success": False,
                            "error": "Dashboard Redis cache is unavailable.",
                        },
                        status=503,
                    )
                cached_payload = _build_production_dashboard_payload(
                    db,
                    plant_code,
                    line_name,
                    production_date,
                    shift_filter,
                    work_order=work_order,
                    part_number=part_number,
                    cycle_data=cycle_data,
                )
                try:
                    cache.set(cache_key, cached_payload, timeout=30)
                except Exception:
                    logger.exception(
                        "Line Monitoring dashboard cache write failed "
                        "(plant=%s line=%s)",
                        plant_code,
                        line_name,
                    )
                    return JsonResponse(
                        {
                            "success": False,
                            "error": ("Dashboard Redis cache is unavailable."),
                        },
                        status=503,
                    )
            payload = _PRODUCTION_DASHBOARD_SECTION_BUILDERS[section](cached_payload)
    except ShiftConfigurationError as exc:
        logger.error("Line Monitoring shift configuration error: %s", exc)
        return JsonResponse(
            {"success": False, "error": f"Shift configuration error: {exc}"},
            status=503,
        )
    except Exception:
        logger.exception(
            "Line Monitoring dashboard API failed "
            "(plant=%s line=%s date=%s shift=%s section=%s)",
            plant_code,
            line_name,
            production_date,
            shift_filter,
            section,
        )
        return JsonResponse(
            {
                "success": False,
                "error": (
                    "Production dashboard data could not be loaded. "
                    "Check the application logs."
                ),
            },
            status=500,
        )

    return JsonResponse({"success": True, "data": payload})


@mongo_login_required
def line_monitoring_dashboard_kpis_api(request):
    return _line_monitoring_dashboard_section_response(request, "kpis")


@mongo_login_required
def line_monitoring_dashboard_machine_plan_api(request):
    return _line_monitoring_dashboard_section_response(request, "machine-plan")


@mongo_login_required
def line_monitoring_dashboard_machine_actuals_api(request):
    return _line_monitoring_dashboard_section_response(request, "machine-actuals")


@mongo_login_required
def line_monitoring_dashboard_machine_downtime_api(request):
    return _line_monitoring_dashboard_section_response(request, "machine-downtime")


@mongo_login_required
def line_monitoring_dashboard_machine_runtime_api(request):
    return _line_monitoring_dashboard_section_response(request, "machine-runtime")


@mongo_login_required
def line_monitoring_dashboard_hourly_api(request):
    return _line_monitoring_dashboard_section_response(request, "hourly")


@mongo_login_required
def line_monitoring_dashboard_production_summary_api(request):
    return _line_monitoring_dashboard_section_response(request, "production-summary")


@mongo_login_required
def line_monitoring_dashboard_work_order_summary_api(request):
    return _line_monitoring_dashboard_section_response(request, "work-order-summary")


@mongo_login_required
def line_monitoring_dashboard_machine_wise_api(request):
    return _line_monitoring_dashboard_section_response(request, "machine-wise")


@mongo_login_required
def line_monitoring_dashboard_machine_list_api(request):
    return _line_monitoring_dashboard_section_response(request, "machine-list")


@mongo_login_required
def line_monitoring_dashboard_full_api(request):
    return _line_monitoring_dashboard_section_response(request, "all")


_PRODUCTION_DASHBOARD_SECTION_VIEWS = {
    "kpis": line_monitoring_dashboard_kpis_api,
    "machine-plan": line_monitoring_dashboard_machine_plan_api,
    "machine-actuals": line_monitoring_dashboard_machine_actuals_api,
    "machine-downtime": line_monitoring_dashboard_machine_downtime_api,
    "machine-runtime": line_monitoring_dashboard_machine_runtime_api,
    "hourly": line_monitoring_dashboard_hourly_api,
    "production-summary": line_monitoring_dashboard_production_summary_api,
    "work-order-summary": line_monitoring_dashboard_work_order_summary_api,
    "machine-wise": line_monitoring_dashboard_machine_wise_api,
    "machine-list": line_monitoring_dashboard_machine_list_api,
    "all": line_monitoring_dashboard_full_api,
}


def line_monitoring_dashboard_api(request, section="all"):
    """Dispatch legacy and staged requests to their dedicated section views."""
    section = (request.GET.get("section") or section or "all").strip()
    view = _PRODUCTION_DASHBOARD_SECTION_VIEWS.get(section)
    if view is None:
        return JsonResponse(
            {"success": False, "error": "Unknown dashboard section."}, status=404
        )
    return view(request)


def _snapshot_document_datetime(document):
    """Return parsed local timestamp, trying both snapshot timestamp fields."""
    for field in ("timestamp_ist", "timestamp"):
        parsed = _parse_source_datetime(document.get(field))
        if parsed:
            return parsed
    return None


def _snapshot_machine_name(machine_key, metrics):
    """Return stable display name for a nested PLC machine entry."""
    return str(metrics.get("machine_name") or machine_key or "").strip()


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
    for timestamp, machine_name, metrics, _document in machine_rows:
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

    return {
        "production_date": production_date,
        "machine": machine,
        "machine_options": machine_options,
        "selected_machine": selected_machine,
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
        "last_update": (
            datetime.fromisoformat(machine["snapshot_time"]).strftime(
                "%d-%b-%Y %H:%M:%S"
            )
            if machine
            else ""
        ),
        "has_data": machine is not None,
    }


def _snapshot_number(value):
    """Return a finite, non-negative PLC numeric value."""
    if value is None or isinstance(value, bool):
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) and number >= 0 else 0.0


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
            {
                "timestamp": {
                    "$gte": query_start.astimezone(timezone.utc),
                    "$lt": query_end.astimezone(timezone.utc),
                }
            },
        ]
    }
    projection = {
        "_id": 1,
        "timestamp": 1,
        "timestamp_ist": 1,
        "source": 1,
        "plc_ip": 1,
        "machines": 1,
    }
    snapshots = list(db["plc_tag_snapshots"].find(query, projection))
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

    try:
        payload = _load_plc_snapshot_dashboard(
            plant_code,
            production_date,
            request.GET.get("machine"),
            end_date,
            request.GET.get("shift", "all"),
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
