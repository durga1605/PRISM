"""Package/module `core.views.oeereport`."""

import logging
from datetime import datetime
from datetime import time as dtime
from datetime import timedelta, timezone
from time import perf_counter
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.core.cache import cache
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
from core.utility.shift_utils import get_active_shifts, get_shift_dropdown_options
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


def _apply_part_name_filter(raw_rows, selected_part_name):
    """Filter enriched records by Part Name."""

    if not selected_part_name or selected_part_name == "All Parts":

        return raw_rows

    selected = str(selected_part_name).strip().casefold()

    return [
        row
        for row in raw_rows
        if str(row.get("part_name") or "").strip().casefold() == selected
    ]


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


def _plan_machine_key(value):

    return "".join(char for char in str(value or "").upper() if char.isalnum())


def _report_date_key(value):

    text = str(value or "")[:10]

    try:

        return datetime.strptime(text, "%Y-%m-%d").strftime("%Y-%m-%d")

    except ValueError:

        return text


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

            targets[(date, _plan_machine_key(machine))] = (
                int(value) if value.is_integer() else value
            )

    return targets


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


def _build_shift_wise_rows(raw_rows, machine_line_map, daily_targets=None):
    """Enrich raw OEE rows with line, day, target, actual, variance for shift-wise report."""

    enriched = []

    for r in raw_rows:

        machine = r.get("machine", "")

        line = machine_line_map.get(machine, "")

        date_str = _report_date_key(r.get("date", "") or r.get("created_at", ""))

        day = _get_day_name(date_str)

        target = (daily_targets or {}).get(
            (date_str, _plan_machine_key(machine)), r.get("planned", 0)
        ) or 0

        actual = r.get("actual", 0) or r.get("total_count", 0) or 0

        variance = actual - target

        enriched.append(
            {
                "date": date_str,
                "day": day,
                "line": line,
                "shift": r.get("shift", ""),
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
            (date_str, _plan_machine_key(machine)), r.get("planned", 0)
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


def _get_part_names(db, plant_code=None):
    """Fetch distinct part_name values for the Part Name dropdown."""
    trace_collection = (
        "work_order_entry" if str(plant_code or "") == "034" else "PCB_Trace"
    )
    cache_key = f"oee:part-names:v1:{plant_code or ''}:{trace_collection}"
    try:
        cached_names = cache.get(cache_key)
    except Exception as exc:
        logger.exception("Unable to read cached OEE part names: %s", exc)
        cached_names = None
    if cached_names is not None:
        return cached_names

    try:
        values = db[trace_collection].distinct(
            "part_name",
            {"part_name": {"$nin": [None, ""]}},
        )
        names = sorted(
            {str(value).strip() for value in values if str(value or "").strip()}
        )
        result = ["All Parts"] + names
    except Exception as exc:
        log_traceability(
            f"Failed to fetch part names from {trace_collection}: {exc}",
            plant_code=plant_code,
        )
        return ["All Parts"]

    try:
        cache.set(cache_key, result, timeout=60)
    except Exception as exc:
        logger.exception("Unable to cache OEE part names: %s", exc)
    return result


def _apply_part_name_filter(raw_rows, selected_part_name):
    """Filter already-enriched rows by part_name (case-insensitive)."""
    if not selected_part_name or str(selected_part_name).strip().casefold() in {
        "all parts",
        "all",
        "",
    }:
        return raw_rows

    selected = str(selected_part_name).strip().casefold()
    return [
        row
        for row in raw_rows
        if str(row.get("part_name") or "").strip().casefold() == selected
    ]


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
):
    """Build detailed part count rows with temporary debug logs."""

    DEBUG_MACHINE = "GDW002"

    def debug_machine(value):
        return str(value or "").strip().upper() == DEBUG_MACHINE

    print("\n")
    print("=" * 90)
    print("DETAILED PART COUNT DEBUG STARTED")
    print("=" * 90)
    print("PLANT:", plant_code)
    print("START DATE:", start_date)
    print("END DATE:", end_date)
    print("SELECTED SHIFT:", selected_shift)
    print("SELECTED MACHINES:", machines)

    raw_rows = raw_rows or []

    print("RAW ROW COUNT:", len(raw_rows))

    if machine_line_map is None:
        machine_line_map = _get_machine_line_map(db)

    lookup = {}

    for r in raw_rows:
        key = (
            r.get("date", "") or r.get("created_at", ""),
            r.get("machine", ""),
            r.get("shift", ""),
        )

        lookup[key] = r

        if debug_machine(r.get("machine")):
            print("\n[SOURCE ROW FOUND]")
            print("DATE:", repr(r.get("date")))
            print("CREATED_AT:", repr(r.get("created_at")))
            print("MACHINE:", repr(r.get("machine")))
            print("SHIFT:", repr(r.get("shift")))
            print("LOOKUP KEY:", repr(key))
            print("ACTUAL:", r.get("actual"))
            print("TOTAL:", r.get("total_count"))
            print("GOOD:", r.get("good_count"))
            print("REJECT:", r.get("reject_count"))
            print("PART NAME:", repr(r.get("part_name")))
            print("WORK ORDER:", repr(r.get("work_order")))

    print("\nTOTAL LOOKUP KEYS:", len(lookup))

    # Print all lookup keys for the debug machine
    print("\n--- KM-BN-01 LOOKUP KEYS ---")

    for key, value in lookup.items():
        if debug_machine(key[1]):
            print(
                "KEY:",
                repr(key),
                "| ACTUAL:",
                value.get("actual"),
                "| TOTAL:",
                value.get("total_count"),
                "| PART:",
                repr(value.get("part_name")),
            )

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
        except Exception as exc:
            print("SHIFT OPTIONS ERROR:", repr(exc))
            shift_options = ["Shift 1", "Shift 2", "Shift 3"]

    early_shifts = set()

    try:
        from core.utility.shift_utils import _parse_time

        if active_shifts is None:
            active_shifts = get_active_shifts(plant_code, db=db)

        active_sorted = sorted(
            active_shifts, key=lambda sh: int(sh.get("display_order", 999))
        )

        if active_sorted:
            shift1_start = _parse_time(active_sorted[0].get("start_time"))

            for sh in active_sorted[1:]:
                st = _parse_time(sh.get("start_time"))

                if st < shift1_start:
                    early_shifts.add(str(sh.get("name", "")).strip())

    except Exception as exc:
        print("EARLY SHIFT DETECTION ERROR:", repr(exc))
        early_shifts = {"Shift 3"}

    shifts = [selected_shift] if selected_shift else shift_options

    print("\n--- REPORT FILTERS ---")
    print("REPORT DATES:", dates)
    print("REPORT SHIFTS:", shifts)
    print("EARLY SHIFTS:", early_shifts)

    if daily_targets is None:
        daily_targets = _get_daily_planning_targets(db, dates, machines, plant_code)

    unplanned_downtime_map = {}

    try:
        e_obj = datetime.strptime(end_date, "%Y-%m-%d").date()

        query_end = (e_obj + timedelta(days=1)).strftime("%Y-%m-%d")

        for doc in db["PMS_unplanneddowntime"].find(
            {
                "date": {
                    "$gte": start_date,
                    "$lte": query_end,
                },
                "process_name": {
                    "$in": machines,
                },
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

            if doc_shift in early_shifts:
                try:
                    doc_date_obj = datetime.strptime(str(doc_date), "%Y-%m-%d").date()

                    doc_date = (doc_date_obj - timedelta(days=1)).strftime("%Y-%m-%d")

                except (ValueError, TypeError):
                    pass

            for entry in doc.get("unplanned_downtime", []):

                key = (
                    doc_date,
                    doc.get("process_name", ""),
                    doc_shift,
                )

                if key not in unplanned_downtime_map:
                    unplanned_downtime_map[key] = {
                        "total_minutes": 0,
                        "total_hours": 0,
                        "entries": [],
                    }

                minutes = int(entry.get("minutes", 0))

                unplanned_downtime_map[key]["total_minutes"] += minutes

                unplanned_downtime_map[key]["total_hours"] = round(
                    unplanned_downtime_map[key]["total_minutes"] / 60,
                    2,
                )

                unplanned_downtime_map[key]["entries"].append(
                    {
                        "short_text": entry.get("short_text", ""),
                        "minutes": minutes,
                    }
                )

    except Exception as exc:
        print("DOWNTIME LOOKUP ERROR:", repr(exc))

        log_traceability(
            f"Detailed part-count downtime lookup failed: {exc}",
            plant_code=plant_code,
        )

    # Part name lookup
    part_name_by_key = {}

    for row in raw_rows:
        row_date = row.get("date", "") or row.get("created_at", "")

        part_key = (
            row_date,
            row.get("machine", ""),
            row.get("shift", ""),
        )

        part_name_by_key[part_key] = str(row.get("part_name") or "").strip()

        if debug_machine(row.get("machine")):
            print(
                "\n[PART NAME MAP]",
                "KEY:",
                repr(part_key),
                "PART NAME:",
                repr(part_name_by_key[part_key]),
            )

    enriched = []

    matched_count = 0
    unmatched_count = 0

    print("\n--- EXPECTED LOOKUP MATCHING ---")

    for date in dates:

        day = _get_day_name(date)

        for machine in machines:

            line = machine_line_map.get(machine, "")

            for shift in shifts:

                key = (date, machine, shift)

                r = lookup.get(key)

                if debug_machine(machine):
                    print("\n[EXPECTED KEY]")
                    print("KEY:", repr(key))
                    print("DATE TYPE:", type(date).__name__)
                    print("MACHINE TYPE:", type(machine).__name__)
                    print("SHIFT TYPE:", type(shift).__name__)
                    print("FOUND:", bool(r))

                    if not r:
                        print("[LOOKUP FAILED]")

                        similar_keys = [
                            existing_key
                            for existing_key in lookup
                            if debug_machine(existing_key[1])
                        ]

                        print("AVAILABLE KEYS FOR MACHINE:", similar_keys)

                if r:
                    matched_count += 1

                    cnc1 = r.get("good_count", 0) or 0
                    cnc2 = r.get("reject_count", 0) or 0

                    total = r.get("total_count", 0) or r.get("actual", 0) or 0

                    work_order = r.get("work_order")
                    machine_name = r.get("machine")

                    part_name = part_name_by_key.get(
                        (
                            r.get("date", "") or r.get("created_at", ""),
                            machine_name,
                            shift,
                        ),
                        str(r.get("part_name") or "").strip(),
                    )

                    if debug_machine(machine):
                        print("[MATCHED ROW]")
                        print("ACTUAL:", r.get("actual"))
                        print("TOTAL:", total)
                        print("GOOD:", cnc1)
                        print("REJECT:", cnc2)
                        print("PART NAME:", repr(part_name))

                else:
                    unmatched_count += 1

                    cnc1 = 0
                    cnc2 = 0
                    total = 0
                    work_order = ""
                    machine_name = machine
                    part_name = ""

                target = daily_targets.get((date, _plan_machine_key(machine)), 0) or 0

                actual = total
                variance = target - actual

                remarks = ""

                if total == 0 and cnc1 == 0 and cnc2 == 0:
                    remarks = "No Production"

                dt = unplanned_downtime_map.get((date, machine, shift), {})

                final_row = {
                    "date": date,
                    "day": day,
                    "line": line,
                    "machine": machine,
                    "part_name": part_name,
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

                enriched.append(final_row)

                if debug_machine(machine):
                    print("\n[FINAL OUTPUT ROW]")
                    print(final_row)

    print("\n" + "=" * 90)
    print("DETAILED PART COUNT DEBUG SUMMARY")
    print("RAW ROWS:", len(raw_rows))
    print("LOOKUP KEYS:", len(lookup))
    print("MATCHED ROWS:", matched_count)
    print("UNMATCHED ROWS:", unmatched_count)
    print("FINAL ROWS:", len(enriched))
    print("=" * 90 + "\n")

    return enriched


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

    selected_project = (request.session.get("selected_project") or "").strip()

    if not selected_project:

        messages.info(request, "Please select a project first.")

        return redirect("project_select")

    if selected_project.upper() != selected_customer.upper():

        # Project no longer matches the active customer → force re-pick.

        messages.info(request, "Customer changed. Please pick a project again.")

        return redirect("project_select")

    request_started = perf_counter()
    db = get_db_connection_machine(plant_code)

    report_type = (
        (request.POST.get("report_type") or request.GET.get("report_type") or "shift")
        .strip()
        .lower()
    )

    if report_type not in ("shift", "machine", "partcount"):

        report_type = "shift"

    start_date, end_date = _default_range()

    selected_machines = None

    selected_machine = selected_shift = None

    selected_part_name = "All Parts"  # Add Part Name filter

    query = {}

    truncated = False

    oee_results = []

    # Machines scoped to session project (no Line dropdown needed)

    all_machines = _get_project_scoped_machines(db, request)
    active_shifts = get_active_shifts(plant_code, db=db)
    all_shifts = [list(s) for s in get_shift_dropdown_options(plant_code, db=db)]
    shift_ids = [item[0] for item in all_shifts]

    is_ajax = request.headers.get("x-requested-with") == "XMLHttpRequest"
    all_part_names = [] if is_ajax else _get_part_names(db, plant_code=plant_code)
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

        selected_part_name = request.POST.get("part_name", "All Parts") or "All Parts"

        if selected_part_name == "All Parts":

            selected_part_name = "All Parts"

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
                    "all_machines": all_machines,
                    "all_shifts": all_shifts,
                    "selected_machine": None,
                    "selected_machines": [],
                    "selected_shift": None,
                    "selected_part_name": selected_part_name,
                    "all_part_names": all_part_names,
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

                    # 1. After _get_oee_source_groups()
                    print(
                        "SOURCE GROUPS:", fanuc_machines, mbd_machines, focas_machines
                    )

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

                fanuc_args = (
                    db,
                    fanuc_machines,
                    start_date,
                    end_date,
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

                # Add part_name BEFORE filtering and merge_and_cap().
                if report_type == "partcount":
                    part_lookup_started = perf_counter()
                    raw_rows = _enrich_raw_rows_with_part_names(
                        db, raw_rows, plant_code=plant_code
                    )
                    raw_rows = _apply_part_name_filter(raw_rows, selected_part_name)
                    logger.info(
                        "OEE part trace lookup finished: elapsed_ms=%.1f rows=%d",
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
                        raw_rows, machine_line_map, daily_targets
                    )

                elif report_type == "machine":

                    results = _build_machine_wise_rows(
                        raw_rows, machine_line_map, daily_targets
                    )

                else:

                    results = _build_detailed_part_count_data(
                        selected_machines or all_machines,
                        start_date,
                        end_date,
                        plant_code,
                        db,
                        raw_rows=raw_rows,
                        machine_line_map=machine_line_map,
                        daily_targets=daily_targets,
                        shift_options=[item[0] for item in all_shifts],
                        active_shifts=active_shifts,
                    )

                payload = {
                    "report_type": report_type,
                    "oee_results": results,
                    "all_machines": all_machines,
                    "all_shifts": [{"id": s[0], "label": s[1]} for s in all_shifts],
                    "selected_machine": selected_machine,
                    "selected_machines": selected_machines or [],
                    "selected_shift": selected_shift,
                    "selected_part_name": selected_part_name,
                    "start_date": start_date,
                    "end_date": end_date,
                    "total_actual": total_actual,
                }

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
                "all_machines": all_machines,
                "all_shifts": all_shifts,
                "selected_machine": None,
                "selected_machines": [],
                "selected_shift": None,
                "selected_part_name": selected_part_name,
                "all_part_names": all_part_names,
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

    print("FANUC ROW COUNT:", len(fanuc_rows))
    print("FANUC SAMPLE:", fanuc_rows[:5])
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
    print("LIVE ROW COUNT:", len(live_rows))
    print("LIVE SAMPLE:", live_rows[:5])

    raw_rows = fanuc_rows + live_rows
    print("RAW ROWS BEFORE FILTER:", len(raw_rows))

    allowed_set = set(all_machines)
    raw_rows = [r for r in raw_rows if r.get("machine") in allowed_set]

    if report_type == "partcount":
        raw_rows = _enrich_raw_rows_with_part_names(db, raw_rows, plant_code=plant_code)
        raw_rows = _apply_part_name_filter(raw_rows, selected_part_name)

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

        oee_results = _build_shift_wise_rows(raw_rows, machine_line_map, daily_targets)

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
            machine_line_map=machine_line_map,
            daily_targets=daily_targets,
            shift_options=[item[0] for item in all_shifts],
            active_shifts=active_shifts,
        )

    return render(
        request,
        "Report/oeereport.html",
        {
            "oee_results": oee_results,
            "report_truncated": truncated,
            "max_rows": MAX_ROWS,
            "all_machines": all_machines,
            "all_shifts": all_shifts,
            "selected_machine": selected_machine,
            "selected_machines": selected_machines or [],
            "selected_shift": selected_shift,
            "selected_part_name": selected_part_name,
            "all_part_names": all_part_names,
            "start_date": start_date,
            "end_date": end_date,
            "total_actual": total_actual,
            "report_type": report_type,
            "selected_project": request.session.get("selected_project", ""),
        },
    )
