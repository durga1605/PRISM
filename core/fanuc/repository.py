"""MongoDB data access layer for the FANUC monitoring dashboard."""

import re
from datetime import datetime, timedelta, timezone

from django.conf import settings

from core.fanuc.constants import (
    DEFAULT_FANUC_CATEGORY,
    DOWNTIME_STATUSES,
    EVENT_COLLECTION,
    MACHINE_COLLECTION,
    PRODUCTION_COLLECTION,
    SUPPORTED_DASHBOARD_CATEGORIES,
)
from core.fanuc.utils.timezone import IST, parse_iso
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
    """Return supported machine categories from PMS_machine_info."""
    print("FANUC repo get_fanuc_machines start plant_code=%s", plant_code)
    db = _get_db(plant_code)
    query = {"category": {"$in": list(SUPPORTED_DASHBOARD_CATEGORIES)}}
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
                "category": (
                    str(doc.get("category") or DEFAULT_FANUC_CATEGORY)
                    .strip()
                    .lower()
                    .replace("-", "_")
                    .replace(" ", "_")
                ),
                "enabled": enabled,
            }
        )
    return result


def get_all_cells(plant_code, customer_filter=None):
    """Return sorted cell IDs for supported dashboard machines."""
    db = _get_db(plant_code)
    try:
        cells = db[MACHINE_COLLECTION].distinct(
            "cell_id",
            {"category": {"$in": list(SUPPORTED_DASHBOARD_CATEGORIES)}},
        )
    except Exception:
        return []
    all_cells = sorted(str(c) for c in cells if c)
    if customer_filter:
        allowed_cells = set(get_fanuc_cells_for_customer(plant_code, customer_filter))
        return [cell for cell in all_cells if cell in allowed_cells]
    return all_cells


def get_fanuc_cells_for_customer(plant_code, customer_name):
    """Resolve customer/project scope to dashboard machine cell IDs."""
    customer = str(customer_name or "").strip().upper()
    if not customer:
        return []

    db = _get_db(plant_code)
    documents = db[MACHINE_COLLECTION].find(
        {"category": {"$in": list(SUPPORTED_DASHBOARD_CATEGORIES)}},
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


def get_production_metrics(
    plant_code,
    machines,
    start_ist,
    end_ist,
    hourly_buckets,
    shift_windows=None,
    runtime_end_ist=None,
):
    """Read MTLink cycles once and derive runtime, total, hourly, and shift counts."""
    shift_windows = shift_windows or []
    machine_names = sorted(
        {str(machine).strip() for machine in machines if str(machine).strip()}
    )
    if not machine_names or start_ist is None or end_ist is None:
        return (
            [],
            {machine: 0 for machine in machine_names},
            [0 for _ in hourly_buckets],
            {name: 0 for name, _, _ in shift_windows},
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
    runtime_end_ist = runtime_end_ist or end_ist
    counts = {machine: 0 for machine in machine_names}
    hourly_counts = [0 for _ in hourly_buckets]
    shift_counts = {name: 0 for name, _, _ in shift_windows}
    unbucketed_count = 0
    unshifted_count = 0
    unbucketed_records = []
    unshifted_records = []

    for doc in docs:
        machine = str(doc.get("machine") or "").strip()
        start = parse_iso(doc.get("start"))
        if (
            machine not in selected_events
            or start is None
            or selected_events[machine].get(start.replace(microsecond=0).isoformat())
            is not doc
            or not start_ist <= start < end_ist
        ):
            continue

        counts[machine] += 1
        for index, (hour_start, hour_end) in enumerate(hourly_buckets):
            if hour_start <= start < hour_end:
                hourly_counts[index] += 1
                break
        else:
            unbucketed_count += 1
            if len(unbucketed_records) < 200:
                unbucketed_records.append(
                    {
                        "machine": machine,
                        "source": doc.get("source"),
                        "start": start.isoformat(),
                        "value": doc.get("value"),
                    }
                )

        for name, shift_start, shift_end in shift_windows:
            if shift_start <= start < shift_end:
                shift_counts[name] += 1
                break
        else:
            unshifted_count += 1
            if len(unshifted_records) < 200:
                unshifted_records.append(
                    {
                        "machine": machine,
                        "source": doc.get("source"),
                        "start": start.isoformat(),
                        "value": doc.get("value"),
                    }
                )

    print(
        "FANUC production bucket audit "
        f"total={sum(counts.values())} hourly={sum(hourly_counts)} "
        f"unbucketed={unbucketed_count} shifts={sum(shift_counts.values())} "
        f"unshifted={unshifted_count} machine_counts={counts} "
        f"hourly_counts={hourly_counts} shift_counts={shift_counts} "
        f"unbucketed_records={unbucketed_records} "
        f"unshifted_records={unshifted_records} "
        f"omitted_unbucketed={max(0, unbucketed_count - len(unbucketed_records))} "
        f"omitted_unshifted={max(0, unshifted_count - len(unshifted_records))}"
    )

    return (
        _build_runtime_events(selected_events, start_ist, runtime_end_ist),
        counts,
        hourly_counts,
        shift_counts,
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


MBD_RUN_TAG = "OVER ALL RUN TIME"
MBD_DOWN_TAGS = (
    "MACHINE DOWN TIME",
    "MACHINE DOWN TIME STATION 1",
    "MACHINE DOWN TIME STATION 2",
    "MACHINE DOWN TIME STATION 3",
)


def _parse_dashboard_time(value):
    if isinstance(value, datetime):
        parsed = value
    elif value:
        text = str(value).strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=IST)
    return parsed.astimezone(IST)


def _time_query(fields, start_ist, end_ist):
    """Mongo time bounds for BSON dates and common local/ISO strings."""
    start_utc = start_ist.astimezone(timezone.utc)
    end_utc = end_ist.astimezone(timezone.utc)
    start_naive = start_ist.replace(tzinfo=None)
    end_naive = end_ist.replace(tzinfo=None)
    start_utc_naive = start_utc.replace(tzinfo=None)
    end_utc_naive = end_utc.replace(tzinfo=None)
    start_text = start_naive.strftime("%Y-%m-%d %H:%M:%S")
    end_text = end_naive.strftime("%Y-%m-%d %H:%M:%S")
    start_iso = start_naive.strftime("%Y-%m-%dT%H:%M:%S")
    end_iso = end_naive.strftime("%Y-%m-%dT%H:%M:%S")
    clauses = []
    for field in fields:
        clauses.extend(
            [
                {field: {"$gte": start_ist, "$lt": end_ist}},
                {field: {"$gte": start_utc, "$lt": end_utc}},
                {field: {"$gte": start_naive, "$lt": end_naive}},
                {field: {"$gte": start_utc_naive, "$lt": end_utc_naive}},
                {field: {"$gte": start_text, "$lt": end_text}},
                {field: {"$gte": start_iso, "$lt": end_iso}},
            ]
        )
    return {"$or": clauses}


def _cycle_bounds(doc):
    start = _parse_dashboard_time(doc.get("cycle_start_utc")) or _parse_dashboard_time(
        doc.get("cycle_start")
    )
    stop = _parse_dashboard_time(doc.get("cycle_stop_utc")) or _parse_dashboard_time(
        doc.get("cycle_stop")
    )
    if start is None or stop is None or stop <= start:
        return None, None
    return start, stop


def _duration_seconds(value):
    if isinstance(value, str) and ":" in value:
        parts = value.strip().split(":")
        try:
            if len(parts) == 3:
                seconds = (
                    float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
                )
                return max(0, int(round(seconds)))
        except ValueError:
            return 0
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, int(round(number)))


def _counter_delta(rows, start_ist, end_ist):
    """Seconds from a cumulative MBD counter within one shift window."""
    before = None
    in_values = []
    for timestamp, value in rows:
        if timestamp < start_ist:
            before = value
        elif timestamp < end_ist:
            in_values.append(value)
    if not in_values:
        return 0
    if before is None:
        return max(in_values)
    delta = 0
    previous = before
    for current in in_values:
        delta += current - previous if current >= previous else current
        previous = current
    return max(0, delta)


def _mbd_cycle_stop_tag(tag):
    tag = str(tag or "").strip().upper()
    if tag == "CYCLE STOP":
        return 0
    prefix = "CYCLE STOP STATION "
    if tag.startswith(prefix):
        try:
            return int(tag[len(prefix) :])
        except ValueError:
            return 0
    return None


def get_live_machine_metrics(plant_code, machines, start_ist, end_ist, shift_windows):
    """Read MBD/FOCAS dashboard stats from their own collections."""
    if not machines or start_ist is None or end_ist is None:
        return {}

    result = {
        machine["machine_name"]: {
            "runtime_seconds": 0,
            "downtime_seconds": 0,
            "parts": 0,
            "runtime_by_shift": {},
            "downtime_by_shift": {},
            "production_events": [],
            "downtime_by_reason": {},
        }
        for machine in machines
    }
    by_category = {}
    for machine in machines:
        name = machine["machine_name"]
        category = str(machine.get("category") or "mbd").strip().lower()
        by_category.setdefault(category, []).append(name)

    db = _get_db(plant_code)
    windows = shift_windows or [("", start_ist, end_ist)]

    focas_names = by_category.get("fanuc_focas", [])
    if focas_names:
        try:
            cycle_docs = db["machine_data"].find(
                {
                    "$and": [
                        {"machine_name": {"$in": focas_names}},
                        _time_query(
                            ("cycle_start", "cycle_stop", "timestamp"),
                            start_ist - timedelta(hours=1),
                            end_ist,
                        ),
                    ]
                },
                {
                    "machine_name": 1,
                    "cycle_start": 1,
                    "cycle_stop": 1,
                    "cycle_start_utc": 1,
                    "cycle_stop_utc": 1,
                    "overall_run_time": 1,
                    "machine_down_time": 1,
                    "timestamp": 1,
                    "_id": 0,
                },
            )
            for doc in cycle_docs:
                name = str(doc.get("machine_name") or "").strip()
                if name not in result:
                    continue
                cycle_start, cycle_stop = _cycle_bounds(doc)
                if cycle_start is None or cycle_stop is None:
                    continue
                cycle_end = min(cycle_stop, end_ist)
                cycle_begin = max(cycle_start, start_ist)
                if cycle_begin >= cycle_end:
                    continue
                item = result[name]
                if start_ist <= cycle_stop < end_ist:
                    item["parts"] += 1
                    item["production_events"].append(cycle_stop)
                runtime = int((cycle_end - cycle_begin).total_seconds())
                item["runtime_seconds"] += runtime
                for shift_name, shift_start, shift_end in windows:
                    overlap_start = max(cycle_begin, shift_start)
                    overlap_end = min(cycle_end, shift_end)
                    if overlap_start < overlap_end:
                        item["runtime_by_shift"][shift_name] = item[
                            "runtime_by_shift"
                        ].get(shift_name, 0) + int(
                            (overlap_end - overlap_start).total_seconds()
                        )
                downtime = _duration_seconds(doc.get("machine_down_time"))
                if downtime:
                    item["downtime_seconds"] += downtime
                    item["downtime_by_reason"]["MACHINE_DATA"] = (
                        item["downtime_by_reason"].get("MACHINE_DATA", 0) + downtime
                    )
                    shift = next(
                        (
                            shift_name
                            for shift_name, shift_start, shift_end in windows
                            if shift_start <= cycle_stop < shift_end
                        ),
                        None,
                    )
                    if shift is not None:
                        item["downtime_by_shift"][shift] = (
                            item["downtime_by_shift"].get(shift, 0) + downtime
                        )
        except Exception as exc:
            raise RuntimeError(f"machine_data dashboard query failed: {exc}") from exc

    mbd_names = by_category.get("mbd", [])
    if mbd_names:
        query_start = start_ist - timedelta(hours=24)
        tags = [
            MBD_RUN_TAG,
            *MBD_DOWN_TAGS,
            "TOTAL PART COUNT",
            "CYCLE STOP",
            "CYCLE STOP STATION 1",
            "CYCLE STOP STATION 2",
            "CYCLE STOP STATION 3",
        ]
        try:
            docs = list(
                db["Mbd"]
                .find(
                    {
                        "$and": [
                            {"source": {"$in": mbd_names}},
                            {"tag": {"$in": tags}},
                            _time_query(
                                ("timestamp", "cycle_start", "cycle_stop"),
                                query_start,
                                end_ist,
                            ),
                        ]
                    },
                    {
                        "source": 1,
                        "tag": 1,
                        "value": 1,
                        "timestamp": 1,
                        "cycle_start": 1,
                        "cycle_stop": 1,
                        "machine_down_time": 1,
                        "_id": 0,
                    },
                )
                .sort("timestamp", 1)
            )
        except Exception as exc:
            raise RuntimeError(f"Mbd dashboard query failed: {exc}") from exc

        rows_by_machine_tag = {}
        stop_rows = {}
        direct_cycle_machines = set()
        direct_cycle_keys = set()
        for doc in docs:
            name = str(doc.get("source") or "").strip()
            tag = str(doc.get("tag") or "").strip().upper()
            if name not in result:
                continue
            cycle_start, cycle_stop = _cycle_bounds(doc)
            timestamp = _parse_dashboard_time(doc.get("timestamp")) or cycle_stop
            if timestamp is None:
                continue
            if (
                cycle_start is not None
                and cycle_start < end_ist
                and cycle_stop > start_ist
            ):
                cycle_key = (name, cycle_start, cycle_stop)
                if cycle_key not in direct_cycle_keys:
                    direct_cycle_keys.add(cycle_key)
                    item = result[name]
                    clipped_start = max(cycle_start, start_ist)
                    clipped_stop = min(cycle_stop, end_ist)
                    if clipped_start < clipped_stop:
                        duration = int((clipped_stop - clipped_start).total_seconds())
                        if start_ist <= cycle_stop < end_ist:
                            item["parts"] += 1
                            item["production_events"].append(cycle_stop)
                        item["runtime_seconds"] += duration
                        direct_cycle_machines.add(name)
                        downtime = _duration_seconds(doc.get("machine_down_time"))
                        if downtime:
                            item["downtime_seconds"] += downtime
                            item["downtime_by_reason"]["MBD_TAGS"] = (
                                item["downtime_by_reason"].get("MBD_TAGS", 0) + downtime
                            )
                            downtime_shift = next(
                                (
                                    shift_name
                                    for shift_name, shift_start, shift_end in windows
                                    if shift_start <= cycle_stop < shift_end
                                ),
                                None,
                            )
                            if downtime_shift is not None:
                                item["downtime_by_shift"][downtime_shift] = (
                                    item["downtime_by_shift"].get(downtime_shift, 0)
                                    + downtime
                                )
                        for shift_name, shift_start, shift_end in windows:
                            overlap_start = max(clipped_start, shift_start)
                            overlap_end = min(clipped_stop, shift_end)
                            if overlap_start < overlap_end:
                                item["runtime_by_shift"][shift_name] = item[
                                    "runtime_by_shift"
                                ].get(shift_name, 0) + int(
                                    (overlap_end - overlap_start).total_seconds()
                                )
            stop_station = _mbd_cycle_stop_tag(tag)
            if stop_station is not None:
                stop_rows.setdefault(name, []).append(
                    (timestamp, stop_station, doc.get("value"))
                )
            try:
                value = float(doc.get("value"))
            except (TypeError, ValueError):
                continue
            rows_by_machine_tag.setdefault((name, tag), []).append((timestamp, value))

        for name in mbd_names:
            item = result[name]
            stop_events = stop_rows.get(name, [])
            if name in direct_cycle_machines:
                stop_events = []
            stop_stations = [
                station for _, station, _ in stop_events if station is not None
            ]
            selected_station = max(stop_stations) if stop_stations else None
            if selected_station is None:
                selected_station = 0
            previous = False
            for timestamp, station, raw_value in sorted(
                stop_events, key=lambda row: (row[0], row[1])
            ):
                if station != selected_station:
                    continue
                is_stopped = str(raw_value).strip().lower() in (
                    "true",
                    "1",
                    "on",
                )
                if is_stopped and not previous and start_ist <= timestamp < end_ist:
                    item["parts"] += 1
                    item["production_events"].append(timestamp)
                previous = is_stopped

            for shift_name, shift_start, shift_end in windows:
                run_rows = rows_by_machine_tag.get((name, MBD_RUN_TAG), [])
                run_milliseconds = _counter_delta(run_rows, shift_start, shift_end)
                runtime = (
                    item["runtime_by_shift"].get(shift_name, 0)
                    if name in direct_cycle_machines
                    else int(round(run_milliseconds / 1000))
                )
                down_station_tags = [
                    f"MACHINE DOWN TIME STATION {station}" for station in (1, 2, 3)
                ]
                station_values = [
                    _counter_delta(
                        rows_by_machine_tag.get((name, tag), []),
                        shift_start,
                        shift_end,
                    )
                    for tag in down_station_tags
                ]
                generic_down = _counter_delta(
                    rows_by_machine_tag.get((name, "MACHINE DOWN TIME"), []),
                    shift_start,
                    shift_end,
                )
                downtime = int(
                    round(
                        (sum(station_values) if any(station_values) else generic_down)
                        / 1000
                    )
                )
                if name not in direct_cycle_machines:
                    item["runtime_by_shift"][shift_name] = runtime
                item["downtime_by_shift"][shift_name] = (
                    item["downtime_by_shift"].get(shift_name, 0) + downtime
                )
                if name not in direct_cycle_machines:
                    item["runtime_seconds"] += runtime
                item["downtime_seconds"] += downtime

            if item["runtime_seconds"] or item["downtime_seconds"]:
                item["downtime_by_reason"]["MBD_TAGS"] = item["downtime_seconds"]

            if not stop_events and name not in direct_cycle_machines:
                count_rows = rows_by_machine_tag.get((name, "TOTAL PART COUNT"), [])
                for shift_name, shift_start, shift_end in windows:
                    count = _counter_delta(count_rows, shift_start, shift_end)
                    if count <= 0:
                        continue
                    item["parts"] += int(count)
                    count_times = [
                        timestamp
                        for timestamp, _ in count_rows
                        if shift_start <= timestamp < shift_end
                    ]
                    if count_times:
                        item["production_events"].extend(
                            [max(count_times)] * int(count)
                        )

    for item in result.values():
        item["downtime_by_reason"] = {
            reason: seconds
            for reason, seconds in item["downtime_by_reason"].items()
            if seconds > 0
        }
    return result
