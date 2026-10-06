"""MongoDB data access layer for the FANUC monitoring dashboard."""

import re
from datetime import timedelta

from django.conf import settings

from core.fanuc.constants import (
    DEFAULT_FANUC_CATEGORY,
    DOWNTIME_STATUSES,
    EVENT_COLLECTION,
    MACHINE_COLLECTION,
    PRODUCTION_COLLECTION,
)
from core.fanuc.utils.timezone import parse_iso
from core.mongo_connection import get_db_connection_machine


def _get_db(plant_code):
    """Return MongoDB database handle for the given plant code."""
    return get_db_connection_machine(plant_code)


def _resolve_plant_code(plant_code=None):
    """Return effective plant code, falling back to FANUC collector default."""
    if plant_code:
        return plant_code
    return getattr(settings, "FANUC_MTLINK_PLANT_CODE", "041")


def get_fanuc_machines(plant_code, cell_filter=None, customer_filter=None):
    """Return list of FANUC machines from PMS_machine_info."""
    print("FANUC repo get_fanuc_machines start plant_code=%s", plant_code)
    db = _get_db(plant_code)
    query = {"category": DEFAULT_FANUC_CATEGORY}
    if cell_filter:
        query["cell_id"] = cell_filter
    if customer_filter:
        customer_cells = get_fanuc_cells_for_customer(plant_code, customer_filter)
        if not customer_cells:
            return []
        if cell_filter:
            if cell_filter not in customer_cells:
                return []
        else:
            query["cell_id"] = {"$in": customer_cells}

    projection = {
        "machine_name": 1,
        "machine_id": 1,
        "machine_type": 1,
        "status": 1,
        "cell_id": 1,
        "category": 1,
        "enabled": 1,
        "_id": 0,
    }

    try:
        docs = list(
            db[MACHINE_COLLECTION].find(query, projection).sort("machine_name", 1)
        )
    except Exception:
        print("FANUC repo get_fanuc_machines EXCEPTION")
        return []
    print("FANUC repo get_fanuc_machines docs=%d", len(docs))

    result = []
    for doc in docs:
        name = str(doc.get("machine_name") or doc.get("machine_id") or "").strip()
        if not name:
            continue
        enabled_raw = doc.get("enabled")
        if isinstance(enabled_raw, bool):
            enabled = enabled_raw
        else:
            enabled = bool(enabled_raw)

        result.append(
            {
                "machine_name": name,
                "machine_type": str(doc.get("machine_type") or ""),
                "status": str(doc.get("status") or ""),
                "cell_id": str(doc.get("cell_id") or ""),
                "category": str(doc.get("category") or DEFAULT_FANUC_CATEGORY),
                "enabled": enabled,
            }
        )
    return result


def get_all_cells(plant_code, customer_filter=None):
    """Return sorted list of distinct cell_ids for FANUC machines."""
    db = _get_db(plant_code)
    try:
        cells = db[MACHINE_COLLECTION].distinct(
            "cell_id", {"category": DEFAULT_FANUC_CATEGORY}
        )
    except Exception:
        return []
    all_cells = sorted(str(c) for c in cells if c)
    if customer_filter:
        allowed_cells = set(get_fanuc_cells_for_customer(plant_code, customer_filter))
        return [cell for cell in all_cells if cell in allowed_cells]
    return all_cells


def get_fanuc_cells_for_customer(plant_code, customer_name):
    """Resolve customer/project scope to FANUC cell IDs in machine metadata."""
    customer = str(customer_name or "").strip().upper()
    if not customer:
        return []

    db = _get_db(plant_code)
    documents = db[MACHINE_COLLECTION].find(
        {"category": DEFAULT_FANUC_CATEGORY},
        {"cell_id": 1, "cell_name": 1, "_id": 0},
    )
    matching_cells = set()
    for document in documents:
        cell_id = str(document.get("cell_id") or "").strip()
        cell_name = str(document.get("cell_name") or "").strip()
        normalized_id = cell_id.upper()
        project_name = normalized_id.split("-", 1)[0]
        project_name = re.sub(r"CELL.*$", "", project_name)
        project_name = re.sub(r"\d+$", "", project_name) or normalized_id

        if cell_id and (
            normalized_id == customer
            or cell_name.upper() == customer
            or project_name == customer
        ):
            matching_cells.add(cell_id)
    return sorted(matching_cells)


def get_latest_events(plant_code, machines):
    """Return latest runtime/downtime event per machine.

    Returns dict:
        machine_name -> {
            "status": str,
            "value": str,
            "duration_seconds": float,
            "start": str,
            "end": str,
        }

    No time-window restriction: used for current live status.
    """
    print("FANUC repo get_latest_events start machines=%d", len(machines))
    if not machines:
        print("FANUC repo get_latest_events no machines")
        return {}

    db = _get_db(plant_code)
    machine_names = sorted({str(m).strip() for m in machines if str(m).strip()})
    if not machine_names:
        print("FANUC repo get_latest_events no machine_names")
        return {}

    docs = list(
        db[EVENT_COLLECTION].find({"machine": {"$in": machine_names}}).sort("start", -1)
    )
    print("FANUC repo get_latest_events docs=%d", len(docs))

    latest = {}
    for doc in docs:
        machine = str(doc.get("machine") or "").strip()
        if not machine or machine in latest:
            continue
        latest[machine] = {
            "status": str(doc.get("status") or "").upper(),
            "value": str(doc.get("value") or "").upper(),
            "duration_seconds": float(doc.get("duration_seconds") or 0),
            "start": doc.get("start"),
            "end": doc.get("end"),
        }
    return latest


def get_production_counts(plant_code, machines, start_ist, end_ist):
    """Count valid MTLink production records per machine in the requested window."""
    print("FANUC repo get_production_counts start machines=%d", len(machines))
    if not machines or start_ist is None or end_ist is None:
        print("FANUC repo get_production_counts empty input")
        return {}

    db = _get_db(plant_code)
    machine_names = sorted({str(m).strip() for m in machines if str(m).strip()})
    if not machine_names:
        print("FANUC repo get_production_counts no machine_names")
        return {}

    start_iso = (start_ist - timedelta(hours=1)).isoformat()
    end_iso = end_ist.isoformat()

    docs = list(
        db[PRODUCTION_COLLECTION].find(
            {
                "machine": {"$in": machine_names},
                "start": {"$gte": start_iso, "$lt": end_iso},
                "value": {"$gt": 0},
            },
            {"machine": 1, "source": 1, "value": 1, "start": 1, "_id": 0},
        )
    )
    print("FANUC repo get_production_counts docs=%d", len(docs))

    selected_events = _select_mtlink_cycle_events(docs, machine_names)
    counts = {machine: 0 for machine in machine_names}
    for doc in docs:
        machine = str(doc.get("machine") or "").strip()
        start = parse_iso(doc.get("start"))
        if (
            machine not in selected_events
            or start is None
            or not start_ist <= start < end_ist
        ):
            continue
        start_key = start.replace(microsecond=0).isoformat()
        if selected_events[machine].get(start_key) is not doc:
            continue
        value = doc.get("value")
        try:
            if float(value) > 0:
                counts[machine] += 1
        except (TypeError, ValueError):
            continue
    return counts


def _select_mtlink_cycle_events(docs, machines):
    """Prefer PartCounter rows, falling back to PartsNum_path1 per machine."""
    grouped = {
        machine: {"PartCounter": {}, "PartsNum_path1": {}} for machine in machines
    }
    for doc in docs:
        machine = str(doc.get("machine") or "").strip()
        if machine not in grouped:
            continue
        try:
            if float(doc.get("value")) <= 0:
                continue
        except (TypeError, ValueError):
            continue
        start = parse_iso(doc.get("start"))
        if start is None:
            continue
        source = str(doc.get("source") or "PartCounter").strip()
        if source not in grouped[machine]:
            source = "PartCounter"
        start_key = start.replace(microsecond=0).isoformat()
        grouped[machine][source].setdefault(start_key, doc)

    return {
        machine: sources["PartCounter"] or sources["PartsNum_path1"]
        for machine, sources in grouped.items()
    }


def _count_selected_mtlink_events(docs, selected_events, machines, start_ist, end_ist):
    counts = {machine: 0 for machine in machines}
    for doc in docs:
        machine = str(doc.get("machine") or "").strip()
        start = parse_iso(doc.get("start"))
        if (
            machine not in selected_events
            or start is None
            or not start_ist <= start < end_ist
        ):
            continue
        start_key = start.replace(microsecond=0).isoformat()
        if selected_events[machine].get(start_key) is not doc:
            continue
        try:
            if float(doc.get("value")) > 0:
                counts[machine] += 1
        except (TypeError, ValueError):
            continue
    return counts


def _build_runtime_events(selected_events, start_ist, end_ist):
    result = []
    for machine, events in selected_events.items():
        for doc in events.values():
            start_dt = parse_iso(doc.get("start"))
            end_dt = parse_iso(doc.get("end"))
            if start_dt is None or start_dt >= end_ist:
                continue
            if end_dt is None:
                end_dt = end_ist
            cycle_start = max(start_dt, start_ist)
            cycle_end = min(end_dt, end_ist)
            duration = (cycle_end - cycle_start).total_seconds()
            if duration <= 0 or duration > 3600:
                continue

            result.append(
                {
                    "event_key": doc.get("event_key") or "",
                    "machine": machine,
                    "value": "OPERATE",
                    "start": cycle_start,
                    "end": cycle_end,
                    "duration_seconds": duration,
                }
            )
    return result


def get_production_metrics(plant_code, machines, start_ist, end_ist, hourly_buckets):
    """Read MTLink cycles once and derive runtime, counts, and hourly production."""
    machine_names = sorted(
        {str(machine).strip() for machine in machines if str(machine).strip()}
    )
    if not machine_names or start_ist is None or end_ist is None:
        return (
            [],
            {machine: 0 for machine in machine_names},
            [0 for _ in hourly_buckets],
        )

    db = _get_db(plant_code)
    query_start = start_ist - timedelta(hours=1)
    docs = list(
        db[PRODUCTION_COLLECTION]
        .find(
            {
                "machine": {"$in": machine_names},
                "start": {"$gte": query_start.isoformat(), "$lt": end_ist.isoformat()},
                "value": {"$gt": 0},
            },
            {
                "machine": 1,
                "source": 1,
                "value": 1,
                "start": 1,
                "end": 1,
                "_id": 0,
            },
        )
        .sort("start", 1)
    )
    selected_events = _select_mtlink_cycle_events(docs, machine_names)
    counts = _count_selected_mtlink_events(
        docs, selected_events, machine_names, start_ist, end_ist
    )
    hourly_counts = []
    for hour_start, hour_end in hourly_buckets:
        hour_query_start = hour_start - timedelta(hours=1)
        hour_docs = [
            doc
            for doc in docs
            if hour_query_start.isoformat()
            <= str(doc.get("start") or "")
            < hour_end.isoformat()
        ]
        hour_selected = _select_mtlink_cycle_events(hour_docs, machine_names)
        hour_counts = _count_selected_mtlink_events(
            hour_docs, hour_selected, machine_names, hour_start, hour_end
        )
        hourly_counts.append(sum(hour_counts.values()))

    return (
        _build_runtime_events(selected_events, start_ist, end_ist),
        counts,
        hourly_counts,
    )


def get_downtime_events(plant_code, machines, start_ist, end_ist):
    """Return downtime events for FANUC machines within the production day window."""
    print("FANUC repo get_downtime_events start machines=%d", len(machines))
    if not machines or start_ist is None or end_ist is None:
        print("FANUC repo get_downtime_events empty input")
        return []

    db = _get_db(plant_code)
    machine_names = sorted({str(m).strip() for m in machines if str(m).strip()})
    if not machine_names:
        print("FANUC repo get_downtime_events no machine_names")
        return []

    start_iso = start_ist.isoformat()
    end_iso = end_ist.isoformat()

    try:
        docs = list(
            db[EVENT_COLLECTION]
            .find(
                {
                    "machine": {"$in": machine_names},
                    "start": {"$gte": start_iso, "$lt": end_iso},
                    "value": {"$in": list(DOWNTIME_STATUSES)},
                },
                {
                    "event_key": 1,
                    "machine": 1,
                    "value": 1,
                    "start": 1,
                    "end": 1,
                    "duration_seconds": 1,
                    "_id": 0,
                },
            )
            .sort("start", 1)
        )
    except Exception:
        print("FANUC repo get_downtime_events EXCEPTION")
        return []
    print("FANUC repo get_downtime_events docs=%d", len(docs))

    seen_keys = set()
    result = []
    for doc in docs:
        event_key = str(doc.get("event_key") or "").strip()
        if not event_key or event_key in seen_keys:
            continue
        seen_keys.add(event_key)

        start_dt = parse_iso(doc.get("start"))
        end_dt = parse_iso(doc.get("end"))
        if start_dt is None:
            continue
        if end_dt is None:
            end_dt = end_ist
        clipped_start = max(start_dt, start_ist)
        clipped_end = min(end_dt, end_ist)

        duration = (clipped_end - clipped_start).total_seconds()
        if duration <= 0:
            continue

        result.append(
            {
                "event_key": event_key,
                "machine": str(doc.get("machine") or "").strip(),
                "value": str(doc.get("value") or "").upper(),
                "start": clipped_start,
                "end": clipped_end,
                "duration_seconds": duration,
            }
        )

    return result


def get_runtime_events(plant_code, machines, start_ist, end_ist):
    """Return runtime derived from MTLink machine-cycle start and end times."""
    print("FANUC repo get_runtime_events start machines=%d", len(machines))
    if not machines or start_ist is None or end_ist is None:
        print("FANUC repo get_runtime_events empty input")
        return []

    db = _get_db(plant_code)
    machine_names = sorted({str(m).strip() for m in machines if str(m).strip()})
    if not machine_names:
        print("FANUC repo get_runtime_events no machine_names")
        return []

    start_iso = (start_ist - timedelta(hours=1)).isoformat()
    end_iso = end_ist.isoformat()

    try:
        docs = list(
            db[PRODUCTION_COLLECTION]
            .find(
                {
                    "machine": {"$in": machine_names},
                    "start": {"$gte": start_iso, "$lt": end_iso},
                    "value": {"$gt": 0},
                },
                {
                    "machine": 1,
                    "source": 1,
                    "value": 1,
                    "start": 1,
                    "end": 1,
                    "_id": 0,
                },
            )
            .sort("start", 1)
        )
    except Exception:
        print("FANUC repo get_runtime_events EXCEPTION")
        return []
    print("FANUC repo get_runtime_events docs=%d", len(docs))

    selected_events = _select_mtlink_cycle_events(docs, machine_names)
    result = []
    for machine, events in selected_events.items():
        for doc in events.values():
            start_dt = parse_iso(doc.get("start"))
            end_dt = parse_iso(doc.get("end"))
            if start_dt is None or start_dt >= end_ist:
                continue
            if end_dt is None:
                end_dt = end_ist
            cycle_start = max(start_dt, start_ist)
            cycle_end = min(end_dt, end_ist)
            duration = (cycle_end - cycle_start).total_seconds()
            if duration <= 0 or duration > 3600:
                continue

            result.append(
                {
                    "event_key": doc.get("event_key") or "",
                    "machine": machine,
                    "value": "OPERATE",
                    "start": cycle_start,
                    "end": cycle_end,
                    "duration_seconds": duration,
                }
            )

    return result
