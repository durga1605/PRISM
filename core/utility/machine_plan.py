"""Machine plan quantity from configured cycle/setup times and shift hours."""

import logging

from django.core.cache import cache

from core.mbd_cycle_utils import parse_hhmmss_to_seconds
from core.utility.shift_utils import get_active_shifts

logger = logging.getLogger(__name__)
BREAK_SECONDS_PER_SHIFT = 30 * 60

CYCLE_SETUP_PLAN_CACHE_VERSION_PREFIX = "plc-cycle-plan-version:"


def get_cycle_setup_plan_cache_version(plant_code):
    """Return a cache-busting version for cycle/setup plan lookups per plant."""
    key = f"{CYCLE_SETUP_PLAN_CACHE_VERSION_PREFIX}{plant_code}"
    version = cache.get(key)
    if version is None:
        version = 0
        cache.set(key, version, timeout=None)
    return version


def invalidate_cycle_setup_plan_cache(plant_code):
    """Bump the cycle/setup plan cache version for a plant, invalidating cached plans."""
    key = f"{CYCLE_SETUP_PLAN_CACHE_VERSION_PREFIX}{plant_code}"
    version = cache.get(key)
    if version is None:
        version = 0
    cache.set(key, version + 1, timeout=None)


def _shift_duration_minutes(shift):
    start = str(shift.get("start_time") or "").split(":")
    end = str(shift.get("end_time") or "").split(":")
    if len(start) != 2 or len(end) != 2:
        return 0
    try:
        start_minutes = int(start[0]) * 60 + int(start[1])
        end_minutes = int(end[0]) * 60 + int(end[1])
    except ValueError:
        return 0
    duration = end_minutes - start_minutes
    return duration + 24 * 60 if duration <= 0 else duration


def _net_production_seconds(shifts):
    gross_minutes = sum(_shift_duration_minutes(shift) for shift in shifts)
    break_minutes = BREAK_SECONDS_PER_SHIFT // 60 * len(shifts)
    return max(0, gross_minutes - break_minutes) * 60


def _machine_entries(document):
    yield document
    for cell in document.get("processes", []) or []:
        for process in cell.get("process", []) or []:
            yield from process.get("machines", []) or []


def _entry_machine_name(entry):
    return entry.get("machine_name") or entry.get("machineName")


def _entry_created_order(entry):
    created = entry.get("createdAt") or entry.get("created_at")
    if hasattr(created, "timestamp"):
        try:
            return created.timestamp()
        except (OverflowError, OSError, ValueError):
            return 0
    return 0


def _duration_seconds(value):
    if value in (None, ""):
        return 0
    parts = str(value).strip().split(":")
    if len(parts) not in (2, 3):
        return None
    try:
        numbers = [float(part) for part in parts]
    except ValueError:
        return None
    if any(number < 0 for number in numbers):
        return None
    if len(numbers) == 2 and numbers[1] >= 60:
        return None
    if len(numbers) == 3 and (numbers[1] >= 60 or numbers[2] >= 60):
        return None
    return parse_hhmmss_to_seconds(value)


def _machine_cycle_setup_seconds(db, machines):
    wanted = {str(machine).strip().casefold() for machine in machines if machine}
    found = {}
    documents = db["PMS_oee_cell"].find(
        {},
        {
            "processes.process.machines.machineName": 1,
            "processes.process.machines.processStatus": 1,
            "processes.process.machines.cycleTime": 1,
            "processes.process.machines.setupTime": 1,
            "processes.process.machines.createdAt": 1,
        },
    )
    for document in documents:
        for entry in _machine_entries(document):
            name = str(_entry_machine_name(entry) or "").strip()
            if (
                name.casefold() not in wanted
                or str(entry.get("processStatus") or "").strip().casefold() != "active"
            ):
                continue
            cycle_seconds = _duration_seconds(entry.get("cycleTime"))
            setup_seconds = _duration_seconds(entry.get("setupTime"))
            if cycle_seconds is None or cycle_seconds <= 0 or setup_seconds is None:
                continue
            created_order = _entry_created_order(entry)
            current = found.get(name)
            if current is None or created_order > current[0]:
                found[name] = (
                    created_order,
                    cycle_seconds + setup_seconds,
                )
    return {name.casefold(): values[1] for name, values in found.items()}


def get_cycle_setup_plan_qty_map(
    db, machines, plant_code, shifts=None, production_seconds=None
):
    """Return production seconds divided by each machine's cycle plus setup.

    ``production_seconds`` overrides the net shift duration when the caller
    has already calculated the selected shift's available production time.
    """
    machines = list(dict.fromkeys(machine for machine in machines or [] if machine))
    if not machines:
        return {}
    if not shifts:
        shifts = get_active_shifts(plant_code, db=db)

    net_seconds = (
        max(0, int(production_seconds))
        if production_seconds is not None
        else _net_production_seconds(shifts)
    )
    cycle_setup_seconds = _machine_cycle_setup_seconds(db, machines)
    missing = sorted(
        machine for machine in machines if machine.casefold() not in cycle_setup_seconds
    )
    if missing:
        logger.warning(
            "No valid cycle/setup time for %d machine(s): %s",
            len(missing),
            ", ".join(missing[:10]),
        )

    return {
        machine: (
            int(net_seconds // cycle_setup_seconds[machine.casefold()])
            if net_seconds and machine.casefold() in cycle_setup_seconds
            else 0
        )
        for machine in machines
    }
