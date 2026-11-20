"""Package/module `core.views.oeereport`."""

import logging
import re
from datetime import datetime
from datetime import time as dtime
from datetime import timedelta, timezone
from time import perf_counter
from zoneinfo import ZoneInfo

from bson import ObjectId
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.oee_report_source import (
    _sum_actual_counts,
    fetch_fanuc_shift_records,
    fetch_live_shift_records,
    merge_and_cap,
)
from core.utility.log import log_traceability
from core.utility.shift_utils import (
    _parse_time,
    get_active_shifts,
    get_shift_dropdown_options,
)
from core.views.line_monitoring import _build_oee_cycle_maps, _shift_working_seconds
from core.views.machinedashboard import (
    build_machine_alias_map,
    get_daily_planned_qty_map,
)
from core.views.oeedailyreport import (
    _get_oee_source_groups,
    _get_project_scoped_machines,
)


def get_plant_shift_options(plant_code, db=None):
    """Return shift dropdown options for a plant (wrapper used by tests)."""

    return get_shift_dropdown_options(plant_code, db=db)


ist = ZoneInfo("Asia/Kolkata")

MAX_ROWS = 5000

logger = logging.getLogger(__name__)


def _normalize_trace_value(value):
    """Normalize MongoDB lookup values."""

    return str(value or "").strip().upper()


def _get_part_names_from_pcb_trace(db, work_orders, machines=None, plant_code=None):
    """

    Fetch Part Names from PCB_Trace.

    Primary mapping:

        work_order + machine_id -> part_name

    Secondary mapping:

        work_order + machine_name -> part_name

    Safe fallback:

        work_order -> part_name

        Only when work_order has exactly one unique part name.

    """

    trace_collection = (
        "work_order_entry" if str(plant_code or "") == "034" else "PCB_Trace"
    )

    part_name_map = {}

    work_order_part_map = {}

    try:

        normalized_work_orders = {
            _normalize_trace_value(value)
            for value in (work_orders or [])
            if _normalize_trace_value(value)
        }

        if not normalized_work_orders:

            return {}

        query = {"work_order": {"$in": list(normalized_work_orders)}}

        projection = {
            "_id": 0,
            "work_order": 1,
            "machine_id": 1,
            "machine_name": 1,
            "part_name": 1,
            "material_code": 1,
        }

        fetched_count = 0

        for doc in db[trace_collection].find(query, projection):

            fetched_count += 1

            work_order = _normalize_trace_value(doc.get("work_order"))

            machine_id = _normalize_trace_value(doc.get("machine_id"))

            machine_name = _normalize_trace_value(doc.get("machine_name"))

            part_name = str(doc.get("part_name") or "").strip()

            if not work_order or not part_name:

                continue

            # Work order + machine ID

            if machine_id:

                part_name_map[(work_order, machine_id)] = part_name

            # Work order + machine name

            if machine_name:

                part_name_map[(work_order, machine_name)] = part_name

            # Collect unique part names for each work order

            work_order_part_map.setdefault(work_order, set()).add(part_name)

        # Safe work-order-only fallback

        for work_order, part_names in work_order_part_map.items():

            if len(part_names) == 1:

                part_name_map[(work_order, "")] = next(iter(part_names))

        return part_name_map

    except Exception as exc:

        log_traceability(f"Part Name lookup failed: {exc}", plant_code=plant_code)

        return {}


def _enrich_raw_rows_with_part_names(db, raw_rows, plant_code=None):
    """

    Attach part_name to OEE production records.

    IMPORTANT:

    This must execute BEFORE merge_and_cap().

    """

    if not raw_rows:

        return raw_rows

    work_orders = set()

    machines = set()

    # Collect work orders and machine identifiers

    for row in raw_rows:

        work_order = row.get("work_order")

        machine = row.get("machine")

        if work_order:

            work_orders.add(str(work_order).strip())

        if machine:

            machines.add(str(machine).strip())

    # Fetch Part Name mapping

    part_name_map = _get_part_names_from_pcb_trace(
        db, work_orders, machines, plant_code=plant_code
    )

    # Attach part_name to every OEE record

    for row in raw_rows:

        work_order = _normalize_trace_value(row.get("work_order"))

        machine = _normalize_trace_value(row.get("machine"))

        part_name = ""

        if work_order:

            # Primary matching

            part_name = part_name_map.get((work_order, machine), "")

            # Safe fallback

            if not part_name:

                part_name = part_name_map.get((work_order, ""), "")

        row["part_name"] = part_name

    return raw_rows


def _get_all_lines(db):
    """Return unique line names from PMS_machine_info.cell_id."""

    try:

        return sorted(
            [line for line in db["PMS_machine_info"].distinct("cell_id") if line]
        )

    except Exception:

        return []


def _get_machines_by_line(db, line=None):
    """Return machine names, optionally filtered by cell_id."""

    query = {}

    if line:

        query["cell_id"] = line

    try:

        return sorted(db["PMS_machine_info"].distinct("machine_name", query))

    except Exception:

        return []


def _get_machine_line_map(db, machines=None):
    """Return {machine_name: cell_id} for all machines."""

    try:

        query = {} if machines is None else {"machine_name": {"$in": list(machines)}}

        rows = db["PMS_machine_info"].find(
            {
                "$and": [
                    query,
                    {"machine_name": {"$nin": [None, ""]}},
                ]
            },
            {"machine_name": 1, "cell_id": 1, "_id": 0},
        )

        return {
            str(r.get("machine_name", "")).strip(): r.get("cell_id", "") for r in rows
        }

    except Exception:

        return {}


def _normalize_machine_key(value):
    """Normalize machine identifiers for reliable cross-collection matching."""
    return "".join(char for char in str(value or "").upper() if char.isalnum())


def _report_date_key(value):

    text = str(value or "")[:10]

    try:

        return datetime.strptime(text, "%Y-%m-%d").strftime("%Y-%m-%d")

    except ValueError:

        return text


def _previous_report_date(date_str):

    try:

        date = datetime.strptime(date_str, "%Y-%m-%d").date()

    except ValueError:

        return date_str

    return (date - timedelta(days=1)).strftime("%Y-%m-%d")


def _part_count_business_date(row):

    source_date = _report_date_key(row.get("date", "") or row.get("created_at", ""))

    if row.get("shift") == "Shift 3":

        return _previous_report_date(source_date)

    return source_date


def _filter_part_count_rows_by_business_date(rows, start_date, end_date):

    return [
        row for row in rows if start_date <= _part_count_business_date(row) <= end_date
    ]


def _get_daily_planning_targets(db, dates, machines, plant_code=None):
    """Return daily targets using same source and fallback as OEE Daily."""

    targets = {}

    machines = list(machines)

    if not machines:

        return targets

    alias_map = build_machine_alias_map(db, machines)

    plan_doc_cache = {}

    for date in dates:

        planned = get_daily_planned_qty_map(
            db,
            machines,
            date,
            plant_code=plant_code,
            alias_map=alias_map,
            plan_doc_cache=plan_doc_cache,
        )

        for machine in machines:

            value = planned.get(machine, 0) or 0

            try:

                value = float(value)

            except (TypeError, ValueError):

                value = 0

            targets[(date, _normalize_machine_key(machine))] = (
                int(value) if value.is_integer() else value
            )

    return targets


def _get_part_count_cycle_times(db, machines, plant_code=None):
    """Return normalized active PMS_oee_cell cycle times by part and machine."""

    cycle_maps = _build_oee_cycle_maps(db, machines, plant_code=plant_code)

    normalized = {}

    for part_number, machine_cycles in cycle_maps.get("parts", {}).items():

        part_key = _normalize_trace_value(part_number)

        if not part_key:

            continue

        normalized.setdefault(part_key, {}).update(
            {
                _normalize_machine_key(machine): cycle_seconds
                for machine, cycle_seconds in machine_cycles.items()
                if _normalize_machine_key(machine)
            }
        )

    return normalized


def _part_count_planned_qty(
    machine, part_number, part_name, shift, cycle_times, active_shifts
):
    """Calculate planned quantity using the matching part/machine cycle time."""

    machine_key = _normalize_machine_key(machine)

    part_cycles = cycle_times.get(
        _normalize_trace_value(part_number)
    ) or cycle_times.get(_normalize_trace_value(part_name))

    cycle_seconds = (part_cycles or {}).get(machine_key)

    if not cycle_seconds:

        return 0

    working_shifts = [
        configured
        for configured in (active_shifts or [])
        if str(configured.get("shift_type") or "Working Shift").strip().casefold()
        == "working shift"
    ]

    shift_config = next(
        (
            configured
            for configured in working_shifts
            if str(configured.get("name") or "").strip().casefold()
            == str(shift or "").strip().casefold()
        ),
        None,
    )

    if not shift_config:

        return 0

    working_seconds = _shift_working_seconds(
        str(shift_config.get("display_order")), working_shifts
    )

    return int(working_seconds // cycle_seconds)


def _get_report_dates(start_date, end_date):

    start = datetime.strptime(start_date, "%Y-%m-%d").date()

    end = datetime.strptime(end_date, "%Y-%m-%d").date()

    return [
        (start + timedelta(days=offset)).strftime("%Y-%m-%d")
        for offset in range((end - start).days + 1)
    ]


def _get_day_name(date_str):
    """Return day name like MONDAY, TUESDAY etc."""

    try:

        d = datetime.strptime(date_str, "%Y-%m-%d").date()

        return d.strftime("%A").upper()

    except Exception:

        return ""


def _fmt_field(value):
    """Convert MongoDB UTC datetime to IST."""

    if isinstance(value, datetime):

        if value.tzinfo is None:

            value = value.replace(tzinfo=timezone.utc)

        return value.astimezone(ist).strftime("%Y-%m-%d")

    return value


def _serialize_record(record):
    """Serialize Record."""

    return {
        "machine": record.get("machine"),
        "availability": record.get("availability"),
        "performance": record.get("performance"),
        "quality": record.get("quality"),
        "overall_oee": record.get("overall_oee"),
        "downtime": record.get("downtime"),
        "planned": record.get("planned") or 0,
        "actual": record.get("actual") or record.get("total_count") or 0,
        "total_count": record.get("total_count") or record.get("total_parts") or 0,
        "good_count": record.get("good_count") or 0,
        "reject_count": record.get("reject_count") or 0,
        "shift": record.get("shift"),
        "created_at": _fmt_field(record.get("created_at")),
        "date": _fmt_field(record.get("date")),
    }


def _default_range():
    """Default Range."""

    today = datetime.now(ist).date()

    yesterday = today - timedelta(days=1)

    return yesterday.strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d")


def _date_range_query(start_date, end_date):

    start_d = datetime.strptime(start_date, "%Y-%m-%d").date()

    end_d = datetime.strptime(end_date, "%Y-%m-%d").date()

    if end_d < start_d:

        raise ValueError("End date must be on or after start date.")

    start_bound = datetime.combine(start_d, dtime.min, tzinfo=ist)

    end_bound = datetime.combine(
        end_d + timedelta(days=1),
        dtime.min,
        tzinfo=ist,
    )

    return {
        "date": {
            "$gte": start_bound,
            "$lt": end_bound,
        }
    }


def _fetch_oee_records(machine_report, query):
    """Fetch and serialize records from PMS_shiftwise_oee."""

    cursor = (
        machine_report.find(
            query,
            {
                "_id": 0,
                "machine": 1,
                "availability": 1,
                "performance": 1,
                "quality": 1,
                "overall_oee": 1,
                "downtime": 1,
                "total_parts": 1,
                "shift": 1,
                "created_at": 1,
                "date": 1,
            },
        )
        .sort([("date", -1), ("shift", 1), ("machine", 1)])
        .limit(MAX_ROWS + 1)
    )

    records = list(cursor)

    truncated = len(records) > MAX_ROWS

    if truncated:

        records = records[:MAX_ROWS]

    return [_serialize_record(r) for r in records], truncated


def _build_shift_wise_rows(
    raw_rows, machine_line_map, daily_targets=None, start_date=None
):
    """Enrich raw OEE rows with line, day, target, actual, variance for shift-wise report."""

    enriched = []

    for r in raw_rows:

        machine = r.get("machine", "")

        line = machine_line_map.get(machine, "")

        source_date_str = _report_date_key(r.get("date", "") or r.get("created_at", ""))

        shift = r.get("shift", "")

        date_str = source_date_str

        if shift == "Shift 3":

            date_str = _previous_report_date(source_date_str)

            if start_date and date_str < start_date:

                continue

        day = _get_day_name(date_str)

        target = (daily_targets or {}).get(
            (source_date_str, _normalize_machine_key(machine)), r.get("planned", 0)
        ) or 0

        actual = r.get("actual", 0) or r.get("total_count", 0) or 0

        variance = actual - target

        enriched.append(
            {
                "date": date_str,
                "day": day,
                "line": line,
                "shift": shift,
                "machine": machine,
                "oee": r.get("overall_oee", 0),
                "availability": r.get("availability", 0),
                "performance": r.get("performance", 0),
                "quality": r.get("quality", 0),
                "target": target,
                "actual": actual,
                "variance": variance,
                "downtime": r.get("downtime", 0),
                "remarks": "",
            }
        )

    enriched.sort(key=lambda row: (row.get("shift", ""), row.get("machine", "")))

    enriched.sort(key=lambda row: row.get("date", ""), reverse=True)

    return enriched


def _build_machine_wise_rows(raw_rows, machine_line_map, daily_targets=None):
    """Group and sort rows for machine-wise OEE report."""

    enriched = []

    for r in raw_rows:

        machine = r.get("machine", "")

        line = machine_line_map.get(machine, "")

        date_str = _report_date_key(r.get("date", "") or r.get("created_at", ""))

        day = _get_day_name(date_str)

        target = (daily_targets or {}).get(
            (date_str, _normalize_machine_key(machine)), r.get("planned", 0)
        ) or 0

        actual = r.get("actual", 0) or r.get("total_count", 0) or 0

        variance = actual - target

        enriched.append(
            {
                "line": line,
                "machine": machine,
                "date": date_str,
                "day": day,
                "shift": r.get("shift", ""),
                "target": target,
                "actual": actual,
                "variance": variance,
                "oee": r.get("overall_oee", 0),
                "availability": r.get("availability", 0),
                "performance": r.get("performance", 0),
                "quality": r.get("quality", 0),
                "downtime": r.get("downtime", 0),
                "remarks": "",
            }
        )

    enriched.sort(
        key=lambda x: (
            x.get("line", ""),
            x.get("machine", ""),
            x.get("date", ""),
            x.get("shift", ""),
        )
    )

    return enriched


def _get_pcb_trace_part_numbers(db):
    """Return unique, non-empty part names recorded in PCB_Trace."""

    parts_by_key = {}

    for value in db["PCB_Trace"].distinct("part_name"):

        part_number = str(value or "").strip()

        if part_number:

            parts_by_key.setdefault(part_number.casefold(), part_number)

    return sorted(parts_by_key.values(), key=str.casefold)


def _get_pcb_trace_part_machines(db, selected_part_number, allowed_machines):
    """Map PCB_Trace machine identifiers to project-scoped machine names."""
    allowed_machines = sorted(
        {
            str(machine).strip()
            for machine in (allowed_machines or [])
            if str(machine or "").strip()
        },
        key=str.casefold,
    )
    if not allowed_machines:
        return []
    if not selected_part_number or selected_part_number == "All Parts":
        return sorted(allowed_machines, key=str.casefold)

    part_query = {
        "part_name": {
            "$regex": r"^\s*" + re.escape(str(selected_part_number).strip()) + r"\s*$",
            "$options": "i",
        }
    }
    trace_values = set()
    for field in ("machine_name", "machine_id"):
        for value in db["PCB_Trace"].distinct(field, part_query):
            if value is not None and str(value).strip():
                trace_values.add(value)
    trace_identifiers = {
        _normalize_machine_key(value)
        for value in trace_values
        if _normalize_machine_key(value)
    }
    if not trace_identifiers:
        return []

    machines = set()
    machine_rows = db["PMS_machine_info"].find(
        {
            "$and": [
                {"machine_name": {"$in": allowed_machines}},
                {
                    "$or": [
                        {field: {"$in": list(trace_values)}}
                        for field in ("machine_name", "machine_id", "serial_number")
                    ]
                },
            ]
        },
        {
            "machine_name": 1,
            "machine_id": 1,
            "serial_number": 1,
            "_id": 0,
        },
    )
    for machine in machine_rows:
        machine_name = str(machine.get("machine_name") or "").strip()
        if not machine_name or machine_name not in allowed_machines:
            continue
        identities = {
            _normalize_machine_key(machine.get(field))
            for field in ("machine_name", "machine_id", "serial_number")
            if _normalize_machine_key(machine.get(field))
        }
        if identities.intersection(trace_identifiers):
            machines.add(machine_name)
    return sorted(machines, key=str.casefold)


def _get_part_count_machine_options(rows):
    """Return unique machine names from the filtered part-count table rows."""

    return sorted(
        {
            str(row.get("machine") or "").strip()
            for row in (rows or [])
            if str(row.get("machine") or "").strip()
        },
        key=str.casefold,
    )


def _valid_selected_part_number(selected_part_number, available_part_numbers):

    selected = str(selected_part_number or "").strip()

    if not selected or selected.casefold() in {"all", "all parts"}:

        return "All Parts"

    available = {str(number).casefold() for number in available_part_numbers}

    return selected if selected.casefold() in available else "All Parts"


def _apply_part_number_filter(raw_rows, selected_part_number):

    if not selected_part_number or selected_part_number == "All Parts":

        return raw_rows

    selected = str(selected_part_number).strip().casefold()

    return [
        row
        for row in raw_rows
        if selected
        in {
            str(row.get("part_no") or "").strip().casefold(),
            str(row.get("part_name") or "").strip().casefold(),
        }
    ]


def _part_number_for_row(part_number_maps, machine, date, shift):

    part_numbers_by_shift, part_number_by_machine = part_number_maps

    return part_numbers_by_shift.get(
        (
            _normalize_machine_key(machine),
            str(date or ""),
            str(shift or ""),
        ),
        part_number_by_machine.get(
            _normalize_machine_key(machine),
            "",
        ),
    )


def _attach_machine_part_numbers(raw_rows, part_number_maps):

    for row in raw_rows:

        row["part_no"] = _part_number_for_row(
            part_number_maps,
            row.get("machine"),
            _part_count_business_date(row),
            row.get("shift"),
        )

    return raw_rows


def _get_configured_machine_part_numbers(db, machines):
    """Return each machine's latest active configured part number."""

    if not machines:

        return {}

    machine_keys = set()

    for machine in machines:

        machine_key = _normalize_machine_key(machine)

        if machine_key:

            machine_keys.add(machine_key)

    latest_part_ids = {}

    for doc in db["PMS_oee_cell"].find(
        {"processes.process.machines.machineName": {"$in": list(machines)}},
        {
            "partno_id": 1,
            "processes.process.machines.machineName": 1,
            "processes.process.machines.processStatus": 1,
            "processes.process.machines.createdAt": 1,
        },
    ):

        partno_id = str(doc.get("partno_id") or "")

        if not partno_id:

            continue

        for cell in doc.get("processes", []) or []:

            for process in cell.get("process", []) or []:

                for configured_machine in process.get("machines", []) or []:

                    machine_key = _normalize_machine_key(
                        configured_machine.get("machineName")
                    )

                    if machine_key not in machine_keys:

                        continue

                    status = str(configured_machine.get("processStatus") or "").strip()

                    if status and status.casefold() != "active":

                        continue

                    created_at = configured_machine.get("createdAt")

                    created_key = (
                        created_at.isoformat()
                        if isinstance(created_at, datetime)
                        else str(created_at or "")
                    )

                    current = latest_part_ids.get(machine_key)

                    if current is None or created_key > current[0]:

                        latest_part_ids[machine_key] = (created_key, partno_id)

    part_ids = {
        ObjectId(partno_id)
        for _, partno_id in latest_part_ids.values()
        if ObjectId.is_valid(partno_id)
    }

    if not part_ids:

        return {}

    part_numbers = {
        str(part["_id"]): str(part.get("part_number") or "").strip()
        for part in db["PMS_partno"].find(
            {"_id": {"$in": list(part_ids)}},
            {"part_number": 1},
        )
    }

    return {
        machine_key: part_numbers.get(partno_id, "")
        for machine_key, (_, partno_id) in latest_part_ids.items()
        if part_numbers.get(partno_id)
    }


def _get_report_part_numbers(
    db,
    machines,
    start_date,
    end_date,
    plant_code=None,
    active_shifts=None,
    selected_shift=None,
    part_number_maps=None,
    shift_options=None,
):
    """Return the Part Nos that the report table will display for these filters."""

    machines = list(machines or [])

    if not machines:

        return []

    if part_number_maps is None:

        part_number_maps = _get_machine_part_number_map(
            db,
            machines,
            start_date,
            end_date,
            plant_code=plant_code,
            active_shifts=active_shifts,
        )

    if shift_options is None:

        shift_options = sorted({shift for _, _, shift in part_number_maps[0]})

    shifts = [selected_shift] if selected_shift else shift_options

    available = set()

    for report_date in _get_report_dates(start_date, end_date):

        for machine in machines:

            for shift in shifts:

                part_number = _part_number_for_row(
                    part_number_maps, machine, report_date, shift
                )

                if part_number:

                    available.add(str(part_number).strip())

    return sorted(available, key=str.casefold)


def _machine_shift_date(timestamp, active_shifts):

    if not isinstance(timestamp, datetime):

        return None

    timestamp_utc = (
        timestamp.replace(tzinfo=timezone.utc)
        if timestamp.tzinfo is None
        else timestamp
    )

    local_timestamp = timestamp_utc.astimezone(ist)

    local_time = local_timestamp.timetz().replace(tzinfo=None)

    for shift in active_shifts:

        shift_name = str(shift.get("name") or "").strip()

        start_time = _parse_time(shift.get("start_time"))

        end_time = _parse_time(shift.get("end_time"))

        if not shift_name:

            continue

        if end_time <= start_time:

            if local_time >= start_time:

                return shift_name, local_timestamp.date().strftime("%Y-%m-%d")

            if local_time < end_time:

                report_date = local_timestamp.date() - timedelta(days=1)

                return shift_name, report_date.strftime("%Y-%m-%d")

        elif start_time <= local_time < end_time:

            return shift_name, local_timestamp.date().strftime("%Y-%m-%d")

    return None


def _get_machine_part_number_map(
    db,
    machines,
    start_date,
    end_date,
    plant_code=None,
    active_shifts=None,
):
    """Map machine/date/shift Part Nos, falling back to active machine configuration."""

    if not machines:

        return {}, {}

    if active_shifts is None:

        active_shifts = get_active_shifts(plant_code, db=db)

    machine_patterns = []

    seen_machine_keys = set()

    for machine in machines:

        machine_key = _normalize_machine_key(machine)

        if machine_key and machine_key not in seen_machine_keys:

            seen_machine_keys.add(machine_key)

            machine_patterns.append(
                {
                    "machine_name": {
                        "$regex": r"^[\s_-]*"
                        + r"[\s_-]*".join(machine_key)
                        + r"[\s_-]*$",
                        "$options": "i",
                    }
                }
            )

    if not machine_patterns:

        return {}, {}

    start_day = datetime.strptime(start_date, "%Y-%m-%d").date()

    end_day = datetime.strptime(end_date, "%Y-%m-%d").date()

    start_timestamp = datetime.combine(start_day, dtime.min, tzinfo=ist)

    end_timestamp = datetime.combine(
        end_day + timedelta(days=2),
        dtime.min,
        tzinfo=ist,
    )

    part_number_fields = ("part_number", "part_no", "partno")

    query = {
        "$and": [
            {"$or": machine_patterns},
            {
                "$or": [
                    {
                        field: {
                            "$exists": True,
                            "$nin": [None, ""],
                        }
                    }
                    for field in part_number_fields
                ]
            },
            {
                "timestamp": {
                    "$gte": start_timestamp,
                    "$lt": end_timestamp,
                }
            },
        ]
    }

    projection = {
        "machine_name": 1,
        "timestamp": 1,
        **{field: 1 for field in part_number_fields},
    }

    latest_by_machine_shift = {}

    for document in db["machine_data"].find(query, projection):

        part_number = next(
            (
                str(document.get(field) or "").strip()
                for field in part_number_fields
                if str(document.get(field) or "").strip()
            ),
            "",
        )

        machine_name = _normalize_machine_key(document.get("machine_name"))

        shift_date = _machine_shift_date(document.get("timestamp"), active_shifts)

        if not machine_name or not part_number or not shift_date:

            continue

        shift_name, report_date = shift_date

        if shift_name == "Shift 3":

            report_date = _previous_report_date(report_date)

        key = (machine_name, report_date, shift_name)

        timestamp = document["timestamp"]

        timestamp_key = (
            timestamp.replace(tzinfo=timezone.utc)
            if timestamp.tzinfo is None
            else timestamp.astimezone(timezone.utc)
        )

        current = latest_by_machine_shift.get(key)

        if current is None or timestamp_key > current[0]:

            latest_by_machine_shift[key] = (timestamp_key, part_number)

    part_number_by_machine_shift = {
        key: part_number for key, (_, part_number) in latest_by_machine_shift.items()
    }

    part_number_by_machine = _get_configured_machine_part_numbers(db, machines)

    return part_number_by_machine_shift, part_number_by_machine


def _build_detailed_part_count_data(
    machines,
    start_date,
    end_date,
    plant_code,
    db,
    raw_rows=None,
    selected_shift=None,
    machine_line_map=None,
    daily_targets=None,
    shift_options=None,
    active_shifts=None,
    part_number_maps=None,
    selected_part_number=None,
    part_cycle_times=None,
):
    """Build detailed part count rows including zero-production dates."""

    raw_rows = raw_rows or []

    if machine_line_map is None:

        machine_line_map = _get_machine_line_map(db)

    if part_number_maps is None:

        part_number_maps = _get_machine_part_number_map(
            db,
            machines,
            start_date,
            end_date,
            plant_code=plant_code,
            active_shifts=active_shifts,
        )

    lookup = {}

    for r in raw_rows:

        key = (
            _part_count_business_date(r),
            r.get("machine", ""),
            r.get("shift", ""),
        )

        lookup[key] = r

    dates = []

    s = datetime.strptime(start_date, "%Y-%m-%d").date()

    e = datetime.strptime(end_date, "%Y-%m-%d").date()

    cur = s

    while cur <= e:

        dates.append(cur.strftime("%Y-%m-%d"))

        cur += timedelta(days=1)

    if shift_options is None:

        try:

            shift_options = [
                item[0] for item in get_shift_dropdown_options(plant_code, db=db)
            ]

        except Exception:

            shift_options = ["Shift 1", "Shift 2", "Shift 3"]

    # Determine early-morning shifts (start_time < Shift 1 start_time).

    # These shifts begin on the next calendar day but belong to the

    # previous report date's business day (e.g. Shift 3 at 01:00 AM).

    early_shifts = set()

    try:

        if active_shifts is None:

            active_shifts = get_active_shifts(plant_code, db=db)

        active_sorted = sorted(
            active_shifts, key=lambda s: int(s.get("display_order", 999))
        )

        if active_sorted:

            shift1_start = _parse_time(active_sorted[0].get("start_time"))

            for sh in active_sorted[1:]:

                st = _parse_time(sh.get("start_time"))

                if st < shift1_start:

                    early_shifts.add(str(sh.get("name", "")).strip())

    except Exception:

        early_shifts = {"Shift 3"}

    # If shift filter is selected, only show that shift

    shifts = [selected_shift] if selected_shift else shift_options

    if daily_targets is None:

        daily_targets = _get_daily_planning_targets(db, dates, machines, plant_code)

    unplanned_downtime_map = {}

    try:

        # Extend end date by 1 day to capture early-morning shift records

        # stored under the next calendar date.

        e_obj = datetime.strptime(end_date, "%Y-%m-%d").date()

        query_end = (e_obj + timedelta(days=1)).strftime("%Y-%m-%d")

        for doc in db["PMS_unplanneddowntime"].find(
            {
                "date": {"$gte": start_date, "$lte": query_end},
                "process_name": {"$in": machines},
            },
            {
                "_id": 0,
                "date": 1,
                "shift": 1,
                "process_name": 1,
                "unplanned_downtime": 1,
            },
        ):

            doc_shift = doc.get("shift", "")

            if not doc_shift:

                continue

            doc_date = doc.get("date", "")

            # Normalize early-morning shift dates back to report date

            if doc_shift in early_shifts:

                try:

                    doc_date_obj = datetime.strptime(str(doc_date), "%Y-%m-%d").date()

                    doc_date = (doc_date_obj - timedelta(days=1)).strftime("%Y-%m-%d")

                except (ValueError, TypeError):

                    pass

            for entry in doc.get("unplanned_downtime", []):

                key = (doc_date, doc.get("process_name", ""), doc_shift)

                if key not in unplanned_downtime_map:

                    unplanned_downtime_map[key] = {
                        "total_minutes": 0,
                        "total_hours": 0,
                        "entries": [],
                    }

                minutes = int(entry.get("minutes", 0))

                unplanned_downtime_map[key]["total_minutes"] += minutes

                unplanned_downtime_map[key]["total_hours"] = round(
                    unplanned_downtime_map[key]["total_minutes"] / 60, 2
                )

                unplanned_downtime_map[key]["entries"].append(
                    {
                        "short_text": entry.get("short_text", ""),
                        "minutes": minutes,
                    }
                )

    except Exception as exc:

        log_traceability(
            f"Detailed part-count downtime lookup failed: {exc}",
            plant_code=plant_code,
        )

    # Part names are attached to raw_rows in oeereport() before merge_and_cap().

    # Keep a direct lookup so the generated date/machine/shift rows can expose it.

    part_name_by_key = {}

    for row in raw_rows:

        part_name_by_key[
            (
                _part_count_business_date(row),
                row.get("machine", ""),
                row.get("shift", ""),
            )
        ] = str(row.get("part_name") or "").strip()

    enriched = []

    for date in dates:

        day = _get_day_name(date)

        for machine in machines:

            line = machine_line_map.get(machine, "")

            for shift in shifts:

                key = (date, machine, shift)

                r = lookup.get(key)

                if r:

                    cnc1 = r.get("good_count", 0) or 0

                    cnc2 = r.get("reject_count", 0) or 0

                    total = r.get("total_count", 0) or r.get("actual", 0) or 0

                    work_order = r.get("work_order")

                    machine_name = r.get("machine")

                    part_name = part_name_by_key.get(
                        (
                            _part_count_business_date(r),
                            machine_name,
                            shift,
                        ),
                        str(r.get("part_name") or "").strip(),
                    )

                else:

                    cnc1 = 0

                    cnc2 = 0

                    total = 0

                    work_order = ""

                    machine_name = machine

                    part_name = ""

                part_no = _part_number_for_row(part_number_maps, machine, date, shift)

                target = (
                    daily_targets.get((date, _normalize_machine_key(machine)), 0) or 0
                )

                if part_cycle_times is not None:

                    target = _part_count_planned_qty(
                        machine,
                        part_no,
                        part_name,
                        shift,
                        part_cycle_times,
                        active_shifts,
                    )

                actual = total

                variance = target - actual

                remarks = ""

                if total == 0 and cnc1 == 0 and cnc2 == 0:

                    remarks = "No Production"

                dt = unplanned_downtime_map.get((date, machine, shift), {})

                enriched.append(
                    {
                        "date": date,
                        "day": day,
                        "line": line,
                        "machine": machine,
                        "part_no": part_no,
                        "part_name": part_name,  # NEW: Add part_name field
                        "shift": shift,
                        "cnc1": cnc1,
                        "cnc2": cnc2,
                        "total": total,
                        "target": target,
                        "actual": actual,
                        "variance": variance,
                        "remarks": remarks,
                        "downtime": dt.get("total_minutes", 0),
                        "downtime_hours": dt.get("total_hours", 0),
                        "downtime_entries": dt.get("entries", []),
                    }
                )

    return _apply_part_number_filter(enriched, selected_part_number)


def oeereport_machines(request):
    """Return customer-scoped machines related to the selected PCB part."""
    if request.method != "GET":
        return JsonResponse({"error": "GET is required."}, status=405)

    plant_code = request.session.get("plant_code")
    selected_customer = (request.session.get("selected_customer_name") or "").strip()
    if not plant_code:
        return JsonResponse({"error": "Your session has expired."}, status=401)
    if not selected_customer:
        return JsonResponse({"error": "Please select a customer first."}, status=403)

    try:
        db = get_db_connection_machine(plant_code)
        project_machines = _get_project_scoped_machines(db, request)
        selected_part_number = request.GET.get("part_no") or "All Parts"
        machines = _get_pcb_trace_part_machines(
            db, selected_part_number, project_machines
        )
        return JsonResponse({"machines": machines})
    except Exception as exc:
        logger.exception("Could not load machines for selected part")
        return JsonResponse({"error": str(exc)}, status=500)


def oeereport(request):
    """OEE / Production Report — supports shift-wise, machine-wise, and detailed part count."""

    plant_code = request.session.get("plant_code")

    if not plant_code:

        messages.error(request, "Your session has expired. Please log in again.")

        return redirect("signin")

    selected_customer = (request.session.get("selected_customer_name") or "").strip()

    if not selected_customer:

        messages.info(request, "Please select a customer first.")

        return redirect("customer_select")

    request_started = perf_counter()

    db = get_db_connection_machine(plant_code)

    report_type = (
        (
            request.POST.get("report_type")
            or request.GET.get("report_type")
            or "partcount"
        )
        .strip()
        .lower()
    )

    if report_type not in ("shift", "machine", "partcount"):

        report_type = "partcount"

    start_date, end_date = _default_range()

    selected_machines = None

    selected_machine = selected_shift = None

    selected_part_number = "All Parts"

    query = {}

    truncated = False

    oee_results = []

    # Machines scoped to the session-selected customer (no Line dropdown needed)

    all_machines = _get_project_scoped_machines(db, request)

    available_machines = all_machines

    active_shifts = get_active_shifts(plant_code, db=db)

    all_shifts = [list(s) for s in get_shift_dropdown_options(plant_code, db=db)]

    shift_ids = [item[0] for item in all_shifts]

    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"

    all_part_numbers = []

    if request.method == "GET":

        try:

            all_part_numbers = _get_pcb_trace_part_numbers(db)

        except Exception:

            logger.exception("Could not load PCB_Trace part-number options")

            raise

    logger.info(
        "OEE report options ready: elapsed_ms=%.1f machines=%d shifts=%d",
        (perf_counter() - request_started) * 1000,
        len(all_machines),
        len(all_shifts),
    )

    if request.method == "POST":

        start_date = request.POST.get("start_date") or start_date

        end_date = request.POST.get("end_date") or end_date

        posted_machines = request.POST.getlist("machine")

        if not posted_machines:

            legacy_machine = request.POST.get("machine")

            posted_machines = [legacy_machine] if legacy_machine else []

        selected_machines = list(
            dict.fromkeys(
                machine.strip()
                for machine in posted_machines
                if machine and machine.strip() in all_machines
            )
        )

        selected_machines = selected_machines or None

        selected_machine = (
            selected_machines[0]
            if selected_machines and len(selected_machines) == 1
            else None
        )

        selected_shift = (request.POST.get("shift") or "").strip() or None

        if selected_shift and selected_shift not in shift_ids:

            selected_shift = None

        selected_part_number = (
            request.POST.get("part_no") or request.POST.get("part_name") or "All Parts"
        )

        available_part_numbers = []

        available_machines = all_machines

        try:

            if report_type == "partcount":

                all_part_numbers = _get_pcb_trace_part_numbers(db)

                selected_part_number = _valid_selected_part_number(
                    selected_part_number, all_part_numbers
                )

                available_part_numbers = all_part_numbers

            elif not is_ajax:

                all_part_numbers = _get_pcb_trace_part_numbers(db)

        except Exception as exc:

            logger.exception("Could not load report filter options")

            if is_ajax:

                return JsonResponse({"error": str(exc)}, status=500)

            raise

        try:

            query.update(_date_range_query(start_date, end_date))

        except ValueError as exc:

            if request.headers.get("x-requested-with") == "XMLHttpRequest":

                return JsonResponse({"error": str(exc)}, status=400)

            messages.error(request, str(exc))

            start_date, end_date = _default_range()

            return render(
                request,
                "Report/oeereport.html",
                {
                    "oee_results": [],
                    "report_truncated": False,
                    "max_rows": MAX_ROWS,
                    "all_machines": available_machines,
                    "all_shifts": all_shifts,
                    "selected_machine": None,
                    "selected_machines": [],
                    "selected_shift": None,
                    "selected_part_number": selected_part_number,
                    "all_part_numbers": all_part_numbers,
                    "start_date": start_date,
                    "end_date": end_date,
                    "total_actual": 0,
                    "report_type": report_type,
                    "selected_project": request.session.get("selected_project", ""),
                },
            )

        if is_ajax:

            try:

                report_started = perf_counter()

                source_machines = selected_machines or all_machines

                category_started = perf_counter()

                if source_machines:

                    (
                        fanuc_machines,
                        mbd_machines,
                        focas_machines,
                        detailed_sources,
                    ) = _get_oee_source_groups(db, source_machines)

                else:

                    fanuc_machines, mbd_machines, focas_machines, detailed_sources = (
                        [],
                        [],
                        [],
                        True,
                    )

                logger.info(
                    "OEE machine source mapping finished: elapsed_ms=%.1f machines=%d",
                    (perf_counter() - category_started) * 1000,
                    len(fanuc_machines) + len(mbd_machines) + len(focas_machines),
                )

                source_started = perf_counter()

                source_end_date = end_date

                if report_type == "partcount":

                    source_end_date = (
                        datetime.strptime(end_date, "%Y-%m-%d").date()
                        + timedelta(days=1)
                    ).strftime("%Y-%m-%d")

                fanuc_args = (
                    db,
                    fanuc_machines,
                    start_date,
                    source_end_date,
                    plant_code,
                )

                fanuc_rows = (
                    fetch_fanuc_shift_records(
                        *fanuc_args,
                        selected_shift=selected_shift,
                        active_shifts=active_shifts,
                    )
                    if detailed_sources
                    else fetch_fanuc_shift_records(
                        *fanuc_args, selected_shift=selected_shift
                    )
                )

                live_args = (
                    db,
                    mbd_machines + focas_machines,
                    start_date,
                    source_end_date,
                    plant_code,
                )

                live_rows = (
                    fetch_live_shift_records(
                        *live_args,
                        selected_shift=selected_shift,
                        mbd_machines=mbd_machines,
                        focas_machines=focas_machines,
                        active_shifts=active_shifts,
                    )
                    if detailed_sources
                    else fetch_live_shift_records(
                        *live_args, selected_shift=selected_shift
                    )
                )

                raw_rows = fanuc_rows + live_rows

                logger.info(
                    "OEE report source fetch finished: type=%s elapsed_ms=%.1f fanuc_rows=%d live_rows=%d",
                    report_type,
                    (perf_counter() - source_started) * 1000,
                    len(fanuc_rows),
                    len(live_rows),
                )

                # Always scope to project machines before traceability lookup.

                allowed_set = set(all_machines)

                raw_rows = [r for r in raw_rows if r.get("machine") in allowed_set]

                if report_type == "partcount":

                    raw_rows = _filter_part_count_rows_by_business_date(
                        raw_rows, start_date, end_date
                    )

                part_number_maps = ({}, {})

                if report_type == "partcount":

                    part_lookup_started = perf_counter()

                    raw_rows = _enrich_raw_rows_with_part_names(
                        db, raw_rows, plant_code=plant_code
                    )

                    part_number_maps = _get_machine_part_number_map(
                        db,
                        selected_machines or all_machines,
                        start_date,
                        end_date,
                        plant_code=plant_code,
                        active_shifts=active_shifts,
                    )

                    raw_rows = _attach_machine_part_numbers(raw_rows, part_number_maps)

                    raw_rows = _apply_part_number_filter(raw_rows, selected_part_number)

                    logger.info(
                        "OEE part-number lookup finished: elapsed_ms=%.1f rows=%d",
                        (perf_counter() - part_lookup_started) * 1000,
                        len(raw_rows),
                    )

                total_actual = _sum_actual_counts(raw_rows)

                raw_rows, truncated = merge_and_cap(
                    raw_rows, MAX_ROWS, include_shift=True
                )

                machine_line_map = _get_machine_line_map(
                    db, selected_machines or all_machines
                )

                target_machines = set(selected_machines or all_machines)

                target_machines.update(
                    row.get("machine") for row in raw_rows if row.get("machine")
                )

                planning_started = perf_counter()

                report_dates = _get_report_dates(start_date, end_date)

                daily_targets = _get_daily_planning_targets(
                    db,
                    report_dates,
                    target_machines,
                    plant_code,
                )

                logger.info(
                    "OEE planning lookup finished: elapsed_ms=%.1f dates=%d machines=%d",
                    (perf_counter() - planning_started) * 1000,
                    len(report_dates),
                    len(target_machines),
                )

                if report_type == "shift":

                    results = _build_shift_wise_rows(
                        raw_rows, machine_line_map, daily_targets, start_date
                    )

                elif report_type == "machine":

                    results = _build_machine_wise_rows(
                        raw_rows, machine_line_map, daily_targets
                    )

                else:

                    part_cycle_times = _get_part_count_cycle_times(
                        db, selected_machines or all_machines, plant_code
                    )

                    results = _build_detailed_part_count_data(
                        selected_machines or all_machines,
                        start_date,
                        end_date,
                        plant_code,
                        db,
                        raw_rows=raw_rows,
                        selected_shift=selected_shift,
                        machine_line_map=machine_line_map,
                        daily_targets=daily_targets,
                        shift_options=[item[0] for item in all_shifts],
                        active_shifts=active_shifts,
                        part_number_maps=part_number_maps,
                        selected_part_number=selected_part_number,
                        part_cycle_times=part_cycle_times,
                    )

                payload = {
                    "report_type": report_type,
                    "oee_results": results,
                    "all_machines": all_machines,
                    "all_shifts": [{"id": s[0], "label": s[1]} for s in all_shifts],
                    "selected_machine": selected_machine,
                    "selected_machines": selected_machines or [],
                    "selected_shift": selected_shift,
                    "selected_part_number": selected_part_number,
                    "start_date": start_date,
                    "end_date": end_date,
                    "total_actual": total_actual,
                }

                if report_type == "partcount":

                    payload["available_part_numbers"] = available_part_numbers

                    if selected_part_number == "All Parts":

                        payload["available_machines"] = all_machines

                    elif not selected_machines:

                        payload["available_machines"] = _get_part_count_machine_options(
                            results
                        )

                else:

                    payload["available_machines"] = all_machines

                if truncated:

                    payload["truncated"] = True

                    payload["max_rows"] = MAX_ROWS

                logger.info(
                    "OEE report complete: type=%s processing_ms=%.1f request_ms=%.1f rows=%d",
                    report_type,
                    (perf_counter() - report_started) * 1000,
                    (perf_counter() - request_started) * 1000,
                    len(results),
                )

                return JsonResponse(payload)

            except Exception as exc:

                logger.exception("OEE report request failed: type=%s", report_type)

                return JsonResponse({"error": str(exc)}, status=500)

    else:

        return render(
            request,
            "Report/oeereport.html",
            {
                "oee_results": [],
                "report_truncated": False,
                "max_rows": MAX_ROWS,
                "all_machines": available_machines,
                "all_shifts": all_shifts,
                "selected_machine": None,
                "selected_machines": [],
                "selected_shift": None,
                "selected_part_number": selected_part_number,
                "all_part_numbers": all_part_numbers,
                "start_date": start_date,
                "end_date": end_date,
                "total_actual": 0,
                "report_type": report_type,
                "selected_project": request.session.get("selected_project", ""),
            },
        )

    source_machines = selected_machines or all_machines

    if source_machines:

        fanuc_machines, mbd_machines, focas_machines, detailed_sources = (
            _get_oee_source_groups(db, source_machines)
        )

    else:

        fanuc_machines, mbd_machines, focas_machines, detailed_sources = (
            [],
            [],
            [],
            True,
        )

    fanuc_args = (db, fanuc_machines, start_date, end_date, plant_code)

    fanuc_rows = (
        fetch_fanuc_shift_records(
            *fanuc_args,
            selected_shift=selected_shift,
            active_shifts=active_shifts,
        )
        if detailed_sources
        else fetch_fanuc_shift_records(*fanuc_args, selected_shift=selected_shift)
    )

    live_args = (
        db,
        mbd_machines + focas_machines,
        start_date,
        end_date,
        plant_code,
    )

    live_rows = (
        fetch_live_shift_records(
            *live_args,
            selected_shift=selected_shift,
            mbd_machines=mbd_machines,
            focas_machines=focas_machines,
            active_shifts=active_shifts,
        )
        if detailed_sources
        else fetch_live_shift_records(*live_args, selected_shift=selected_shift)
    )

    raw_rows = fanuc_rows + live_rows

    allowed_set = set(all_machines)

    raw_rows = [r for r in raw_rows if r.get("machine") in allowed_set]

    if report_type == "partcount":

        raw_rows = _enrich_raw_rows_with_part_names(db, raw_rows, plant_code=plant_code)

        part_number_maps = _get_machine_part_number_map(
            db,
            selected_machines or all_machines,
            start_date,
            end_date,
            plant_code=plant_code,
            active_shifts=active_shifts,
        )

        raw_rows = _attach_machine_part_numbers(raw_rows, part_number_maps)

        raw_rows = _apply_part_number_filter(raw_rows, selected_part_number)

    else:

        part_number_maps = ({}, {})

    part_cycle_times = (
        _get_part_count_cycle_times(db, selected_machines or all_machines, plant_code)
        if report_type == "partcount"
        else None
    )

    total_actual = _sum_actual_counts(raw_rows)

    raw_rows, truncated = merge_and_cap(raw_rows, MAX_ROWS, include_shift=True)

    machine_line_map = _get_machine_line_map(db, selected_machines or all_machines)

    target_machines = set(selected_machines or all_machines)

    target_machines.update(row.get("machine") for row in raw_rows if row.get("machine"))

    daily_targets = _get_daily_planning_targets(
        db,
        _get_report_dates(start_date, end_date),
        target_machines,
        plant_code,
    )

    if report_type == "shift":

        oee_results = _build_shift_wise_rows(
            raw_rows, machine_line_map, daily_targets, start_date
        )

    elif report_type == "machine":

        oee_results = _build_machine_wise_rows(
            raw_rows, machine_line_map, daily_targets
        )

    else:

        oee_results = _build_detailed_part_count_data(
            selected_machines or all_machines,
            start_date,
            end_date,
            plant_code,
            db,
            raw_rows=raw_rows,
            selected_shift=selected_shift,
            machine_line_map=machine_line_map,
            daily_targets=daily_targets,
            shift_options=[item[0] for item in all_shifts],
            active_shifts=active_shifts,
            part_number_maps=part_number_maps,
            selected_part_number=selected_part_number,
            part_cycle_times=part_cycle_times,
        )

    if report_type == "partcount" and selected_part_number != "All Parts":

        available_machines = _get_part_count_machine_options(oee_results)

    return render(
        request,
        "Report/oeereport.html",
        {
            "oee_results": oee_results,
            "report_truncated": truncated,
            "max_rows": MAX_ROWS,
            "all_machines": available_machines,
            "all_shifts": all_shifts,
            "selected_machine": selected_machine,
            "selected_machines": selected_machines or [],
            "selected_shift": selected_shift,
            "selected_part_number": selected_part_number,
            "all_part_numbers": all_part_numbers,
            "start_date": start_date,
            "end_date": end_date,
            "total_actual": total_actual,
            "report_type": report_type,
            "selected_project": request.session.get("selected_project", ""),
        },
    )
