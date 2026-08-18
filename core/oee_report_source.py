"""OEE report machine-source split: Fanuc stored docs vs MBD / Fanuc FOCAS live calc."""

from collections import defaultdict
from datetime import date, datetime
from datetime import time as dtime
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect

from core.mbd_cycle_utils import structured_doc_cycle_seconds
from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability
from core.views.machinedashboard import (
    _clamp_oee_pct,
    calculate_bulk_oee_metrics_day,
    get_daily_planned_qty_map,
    get_unplanned_downtime_map,
)

IST = ZoneInfo("Asia/Kolkata")
FANUC_CATEGORIES = {"fanuc"}
LIVE_CATEGORIES = {"mbd", "fanuc_focas"}


def _norm_category(raw):
    text = str(raw or "").strip().lower().replace("-", "_")
    return "_".join(text.split())


def iter_report_dates(start_date, end_date):
    """Yield each calendar date from start_date through end_date inclusive."""
    if isinstance(start_date, str):
        start_d = datetime.strptime(start_date, "%Y-%m-%d").date()
    else:
        start_d = start_date
    if isinstance(end_date, str):
        end_d = datetime.strptime(end_date, "%Y-%m-%d").date()
    else:
        end_d = end_date
    current = start_d
    while current <= end_d:
        yield current
        current += timedelta(days=1)


def business_day_window_utc(business_day):
    """Production day 08:00 IST → next day 08:00 IST, as UTC."""
    start_ist = datetime.combine(business_day, dtime(8, 0), tzinfo=IST)
    end_ist = start_ist + timedelta(days=1)
    return (
        start_ist.astimezone(timezone.utc),
        end_ist.astimezone(timezone.utc),
        start_ist,
        end_ist,
    )


def shift_windows_utc(business_day):
    """
    Shift windows for business day D (08:00 IST → next 08:00).

    Shift 1: D 08:00 AM – D 04:30 PM
    Shift 2: D 04:30 PM – next day 01:00 AM
    Shift 3: next day 01:00 AM – next day 08:00 AM
    """
    next_day = business_day + timedelta(days=1)
    windows = [
        (
            "Shift 1",
            datetime.combine(business_day, dtime(8, 0), tzinfo=IST),
            datetime.combine(business_day, dtime(16, 30), tzinfo=IST),
        ),
        (
            "Shift 2",
            datetime.combine(business_day, dtime(16, 30), tzinfo=IST),
            datetime.combine(next_day, dtime(1, 0), tzinfo=IST),
        ),
        (
            "Shift 3",
            datetime.combine(next_day, dtime(1, 0), tzinfo=IST),
            datetime.combine(next_day, dtime(8, 0), tzinfo=IST),
        ),
    ]
    return [
        (name, start.astimezone(timezone.utc), end.astimezone(timezone.utc))
        for name, start, end in windows
    ]


def _identity_values(doc):
    """machine_name / machine_id / serial_number used to match a filter."""
    values = []
    for field in ("machine_name", "machine_id", "serial_number"):
        raw = doc.get(field)
        if raw is None or raw == "":
            continue
        text = str(raw).strip()
        if text:
            values.append(text)
    return values


def _matches_selected(doc, selected):
    if not selected:
        return True
    want = selected.strip().upper()
    return any(val.upper() == want for val in _identity_values(doc))


def machines_by_oee_source(db, selected_machine=None):
    """
    Split PMS_machine_info by category:
    FANUC → daily_oee_report / PMS_shiftwise_oee
    any other (mbd, fanuc_focas, blank) → Mbd + machine_data
    """
    selected = (selected_machine or "").strip()
    by_name = {}

    for doc in db["PMS_machine_info"].find(
        {},
        {
            "machine_name": 1,
            "machine_id": 1,
            "serial_number": 1,
            "category": 1,
            "_id": 0,
        },
    ):
        name = str(doc.get("machine_name") or "").strip()
        if not name:
            continue
        if not _matches_selected(doc, selected):
            continue
        category = _norm_category(doc.get("category"))
        if category in FANUC_CATEGORIES:
            by_name[name] = "fanuc"
        else:
            by_name[name] = "live"

    fanuc_machines = sorted(name for name, src in by_name.items() if src == "fanuc")
    live_machines = sorted(name for name, src in by_name.items() if src == "live")
    return fanuc_machines, live_machines


def apply_fanuc_machine_filter(query, fanuc_machines, selected_machine=None):
    """Restrict stored-collection query to Fanuc machines only (canonical names)."""
    if not fanuc_machines:
        return False
    if (selected_machine or "").strip():
        query["machine"] = (
            fanuc_machines[0]
            if len(fanuc_machines) == 1
            else {"$in": list(fanuc_machines)}
        )
        return True
    query["machine"] = {"$in": list(fanuc_machines)}
    return True


def _machine_query_clause(machines):
    """Push machine names into Mongo (machine_name or source)."""
    names = []
    seen = set()
    for machine in machines or []:
        text = str(machine or "").strip()
        if not text:
            continue
        for variant in (text, text.upper(), text.lower()):
            if variant not in seen:
                seen.add(variant)
                names.append(variant)
    if not names:
        return None
    return {
        "$or": [
            {"machine_name": {"$in": names}},
            {"source": {"$in": names}},
        ]
    }


def _collection(db, wanted):
    for name in db.list_collection_names():
        if name.lower() == wanted.lower():
            return db[name]
    return None


def _timestamp_match(start_ist, end_ist):
    """Match timestamp stored as aware/naive datetime or IST wall-clock string."""
    start_utc = start_ist.astimezone(timezone.utc)
    end_utc = end_ist.astimezone(timezone.utc)
    start_naive_ist = start_ist.replace(tzinfo=None)
    end_naive_ist = end_ist.replace(tzinfo=None)
    start_naive_utc = start_utc.replace(tzinfo=None)
    end_naive_utc = end_utc.replace(tzinfo=None)
    start_str = start_naive_ist.strftime("%Y-%m-%d %H:%M:%S")
    end_str = end_naive_ist.strftime("%Y-%m-%d %H:%M:%S")
    bounds = []
    for field in ("timestamp", "cycle_stop", "cycle_start"):
        bounds.extend(
            [
                {field: {"$gte": start_ist, "$lt": end_ist}},
                {field: {"$gte": start_naive_ist, "$lt": end_naive_ist}},
                {field: {"$gte": start_utc, "$lt": end_utc}},
                {field: {"$gte": start_naive_utc, "$lt": end_naive_utc}},
                {field: {"$gte": start_str, "$lt": end_str}},
            ]
        )
    return {"$or": bounds}


PART_COUNT_TAGS = ("TOTAL PART COUNT", "OK PART COUNT", "PART COUNT")


def _cycle_doc_filter():
    """Rows that represent production events (each row = 1 count)."""
    no_tag = {"$or": [{"tag": {"$exists": False}}, {"tag": None}, {"tag": ""}]}
    return {
        "$or": [
            {"tag": {"$in": list(PART_COUNT_TAGS)}},
            {
                "$and": [
                    no_tag,
                    {
                        "$or": [
                            {"cycle_start": {"$exists": True, "$nin": [None, ""]}},
                            {"cycle_stop": {"$exists": True, "$nin": [None, ""]}},
                            {
                                "machine_cycle_time": {
                                    "$exists": True,
                                    "$nin": [None, ""],
                                }
                            },
                            {"total_part_count": {"$exists": True, "$ne": None}},
                            {"value": {"$exists": True, "$ne": None}},
                        ]
                    },
                ]
            },
        ]
    }


def _is_single_count_doc(doc):
    """True when this document is one production count (ignore numeric magnitude)."""
    tag = str(doc.get("tag") or "").strip().upper()
    if tag:
        return tag in PART_COUNT_TAGS or "PART COUNT" in tag
    if any(
        doc.get(key) not in (None, "")
        for key in ("cycle_start", "cycle_stop", "machine_cycle_time")
    ):
        return True
    if doc.get("total_part_count") not in (None, ""):
        return True
    if doc.get("value") not in (None, ""):
        return True
    return False


def _canon_name(raw, allow_names, alias_to_canon):
    key = str(raw or "").strip()
    if not key:
        return ""
    if key in allow_names:
        return key
    return alias_to_canon.get(key) or alias_to_canon.get(key.upper()) or key


def count_each_cycle_map(db, machines, start_ist, end_ist, plant_code=None):
    """
    Each value / each document is a single count (+1). Never add the numeric
    total_part_count or tag value as a quantity (14 is still 1 count).
    Cycle time = average of machine_cycle_time or cycle_start→cycle_stop.
    """
    if not machines:
        return {}

    allow_names = set(machines or [])
    alias_to_canon = {}
    for name in allow_names:
        alias_to_canon[name] = name
        alias_to_canon[str(name).strip().upper()] = name

    clauses = [_timestamp_match(start_ist, end_ist), _cycle_doc_filter()]
    machine_clause = _machine_query_clause(machines)
    if machine_clause:
        clauses.append(machine_clause)
    match = {"$and": clauses}

    grouped = defaultdict(lambda: {"part_count": 0, "cycle_sum": 0, "cycle_n": 0})
    projection = {
        "machine_name": 1,
        "source": 1,
        "cycle_start": 1,
        "cycle_stop": 1,
        "machine_cycle_time": 1,
        "timestamp": 1,
        "tag": 1,
        "value": 1,
        "total_part_count": 1,
    }

    for coll_name in ("Mbd", "machine_data"):
        coll = _collection(db, coll_name)
        if coll is None:
            continue
        try:
            cursor = coll.find(match, projection)
        except Exception as exc:
            log_traceability(
                f"Cycle count query failed on {coll_name}: {exc}",
                plant_code=plant_code,
            )
            continue

        for doc in cursor:
            machine = _canon_name(
                doc.get("machine_name") or doc.get("source"),
                allow_names,
                alias_to_canon,
            )
            if not machine:
                continue
            if allow_names:
                mapped = alias_to_canon.get(machine) or alias_to_canon.get(
                    machine.upper()
                )
                if mapped:
                    machine = mapped
                elif machine not in allow_names:
                    continue
            if not _is_single_count_doc(doc):
                continue
            grouped[machine]["part_count"] += 1
            cycle_seconds = structured_doc_cycle_seconds(doc, plant_code=plant_code)
            if cycle_seconds > 0:
                grouped[machine]["cycle_sum"] += cycle_seconds
                grouped[machine]["cycle_n"] += 1

    result = {}
    for machine, data in grouped.items():
        cycle_n = data["cycle_n"]
        result[machine] = {
            "part_count": data["part_count"],
            "cycle_time": int(round(data["cycle_sum"] / cycle_n)) if cycle_n else 0,
        }
    return result


def _oee_rows_from_counts(
    db,
    cycle_map,
    start_utc,
    end_utc,
    date_value,
    plant_code,
    planned_map=None,
    shift=None,
):
    machines = list(cycle_map.keys())
    unplanned = {}
    if machines:
        try:
            unplanned = get_unplanned_downtime_map(db, machines, start_utc, end_utc)
        except Exception:
            unplanned = {name: 0 for name in machines}

    now_utc = datetime.now(IST).astimezone(timezone.utc)
    runtime_seconds = max(0.0, (min(end_utc, now_utc) - start_utc).total_seconds())
    runtime_minutes = runtime_seconds / 60.0
    planned_map = planned_map or {}
    rows = []

    for machine, data in cycle_map.items():
        part_count = int(data.get("part_count") or 0)
        if part_count <= 0:
            continue
        ct_seconds = int(data.get("cycle_time") or 0)
        unplanned_minutes = float(unplanned.get(machine) or 0)
        total_runtime = max(0.0, runtime_minutes - unplanned_minutes)

        availability = (
            round((total_runtime / runtime_minutes) * 100, 2) if runtime_minutes else 0
        )
        performance = (
            round(((ct_seconds * part_count) / runtime_seconds) * 100, 2)
            if runtime_seconds and ct_seconds
            else 0
        )
        quality = 100.0 if part_count else 0

        availability = _clamp_oee_pct(availability)
        performance = _clamp_oee_pct(performance)
        quality = _clamp_oee_pct(quality)
        overall_oee = round((availability * performance * quality) / 10000, 2)

        row = {
            "machine": machine,
            "availability": availability,
            "performance": performance,
            "quality": quality,
            "overall_oee": overall_oee,
            "downtime": unplanned_minutes,
            "planned": planned_map.get(machine, 0) or 0,
            "actual": part_count,
            "total_count": part_count,
            "shift": shift,
            "created_at": date_value,
            "date": date_value,
        }
        rows.append(row)
    return rows


def _trace_collection_for_plant(plant_code):
    return "work_order_entry" if plant_code == "034" else "PCB_Trace"


def _daily_rows_from_bulk_oee(oee_results, business_day_start_ist, planned_map=None):
    """Map dashboard daywise OEE rows into daily report response shape."""
    planned_map = planned_map or {}
    date_label = business_day_start_ist.strftime("%Y-%m-%d")
    date_iso = business_day_start_ist.isoformat()
    rows = []
    for result in oee_results or []:
        actual = int(result.get("total_count") or 0)
        has_data = result.get("has_data", actual > 0)
        if not has_data and actual <= 0:
            continue
        rows.append(
            {
                "machine": result["machine"],
                "availability": result.get("availability", 0),
                "performance": result.get("performance", 0),
                "quality": result.get("quality", 0),
                "overall_oee": result.get("overall_oee", 0),
                "downtime": result.get("unplanned_downtime", 0),
                "planned": int(planned_map.get(result["machine"]) or 0),
                "actual": actual,
                "total_count": actual,
                "shift": None,
                "created_at": date_iso,
                "date": date_label,
            }
        )
    return rows


def fetch_live_daily_records(db, machines, start_date, end_date, plant_code):
    """
    One 08:00–08:00 IST row per non-FANUC machine per business day.

    Example: filter date 2026-08-17 → window 17 Aug 08:00 IST to 18 Aug 08:00 IST.
    Uses the same Mbd / machine_data logic as calculate_bulk_oee_metrics_day.
    """
    if not machines:
        log_traceability(
            f"Non-FANUC OEE Daily skipped: no live machines, "
            f"date_range={start_date} to {end_date}",
            plant_code=plant_code,
        )
        return []
    rows = []
    trace_col = _trace_collection_for_plant(plant_code)
    for business_day in iter_report_dates(start_date, end_date):
        start_utc, end_utc, start_ist, end_ist = business_day_window_utc(business_day)
        next_day = business_day + timedelta(days=1)
        plan_date = business_day.strftime("%Y-%m-%d")
        window_label = (
            f"{plan_date} 08:00 IST → {next_day.strftime('%Y-%m-%d')} 08:00 IST"
        )
        total_minutes = int((end_ist - start_ist).total_seconds() / 60)
        try:
            planned_map = get_daily_planned_qty_map(
                db, machines or [], plan_date, plant_code=plant_code
            )
            oee_results = calculate_bulk_oee_metrics_day(
                db=db,
                machines=machines,
                start_date_obj=start_utc,
                end_date_obj=end_utc,
                total_time_minutes=total_minutes,
                trace_collection=trace_col,
                allow_api_fallback=True,
                use_window_runtime=True,
                plant_code=plant_code,
            )
            day_rows = _daily_rows_from_bulk_oee(oee_results, start_ist, planned_map)
            rows.extend(day_rows)
            log_traceability(
                f"Non-FANUC OEE Daily window={window_label}, machines={machines}, "
                f"records={len(day_rows)}",
                plant_code=plant_code,
            )
        except Exception as exc:
            log_traceability(
                f"Live daily OEE failed for {plan_date} ({window_label}): {exc}",
                plant_code=plant_code,
            )
            continue
    log_traceability(
        f"Non-FANUC OEE Daily: source=Mbd/machine_data, machines={machines}, "
        f"date_range={start_date} to {end_date}, records={len(rows)}",
        plant_code=plant_code,
    )
    return rows


def fetch_live_shift_records(
    db, machines, start_date, end_date, plant_code, selected_shift=None
):
    """Shiftwise OEE from Mbd + machine_data for non-FANUC machines."""
    if not machines:
        log_traceability(
            f"Non-FANUC OEE Shift skipped: no live machines, "
            f"date_range={start_date} to {end_date}",
            plant_code=plant_code,
        )
        return []
    rows = []
    for business_day in iter_report_dates(start_date, end_date):
        date_label = business_day.strftime("%Y-%m-%d")
        for shift_name, start_utc, end_utc in shift_windows_utc(business_day):
            if selected_shift and shift_name != selected_shift:
                continue
            start_ist = start_utc.astimezone(IST)
            end_ist = end_utc.astimezone(IST)
            try:
                cycle_map = count_each_cycle_map(
                    db, machines, start_ist, end_ist, plant_code=plant_code
                )
                rows.extend(
                    _oee_rows_from_counts(
                        db,
                        cycle_map,
                        start_utc,
                        end_utc,
                        date_label,
                        plant_code,
                        shift=shift_name,
                    )
                )
            except Exception as exc:
                log_traceability(
                    f"Live shift OEE failed for {date_label} {shift_name}: {exc}",
                    plant_code=plant_code,
                )
                continue
    return rows


def _fmt_report_date(value):
    if isinstance(value, datetime):
        if value.tzinfo:
            return value.astimezone(IST).strftime("%Y-%m-%d")
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, str) and len(value) >= 10:
        return value[:10]
    return value


def dedupe_daily_rows(rows):
    """Keep first row per date + machine (Fanuc rows should be listed first)."""
    seen = set()
    out = []
    for row in rows:
        key = (
            _fmt_report_date(row.get("date") or row.get("created_at")),
            row.get("machine"),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def merge_and_cap(rows, max_rows, include_shift=False):
    """Sort merged Fanuc + live rows (date desc, then shift/machine) and cap."""
    rows.sort(
        key=lambda row: (
            _fmt_report_date(row.get("date") or row.get("created_at")) or "",
            (row.get("shift") or "") if include_shift else "",
            row.get("machine") or "",
        )
    )
    rows.sort(
        key=lambda row: _fmt_report_date(row.get("date") or row.get("created_at"))
        or "",
        reverse=True,
    )
    truncated = len(rows) > max_rows
    if truncated:
        rows = rows[:max_rows]
    return rows, truncated


MAX_REPORT_DAYS = 31
MAX_ROWS = 5000


def _param(request, key, default=""):
    value = request.POST.get(key) or request.GET.get(key) or default
    return str(value).strip()


def oee_report_source(request):
    """JSON OEE for MBD / Fanuc FOCAS from Mbd + machine_data (08:00–08:00)."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse({"error": "Session expired"}, status=400)
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    yesterday = datetime.now(IST).date() - timedelta(days=1)
    start_date = _param(request, "start_date", yesterday.strftime("%Y-%m-%d"))
    end_date = _param(request, "end_date", start_date)
    selected_machine = _param(request, "machine") or None
    selected_shift = _param(request, "shift") or None
    report_type = (_param(request, "type", "daily") or "daily").lower()

    try:
        start_d = datetime.strptime(start_date, "%Y-%m-%d").date()
        end_d = datetime.strptime(end_date, "%Y-%m-%d").date()
        if end_d < start_d:
            raise ValueError("End date must be on or after start date.")
        if (end_d - start_d).days > MAX_REPORT_DAYS:
            raise ValueError(f"Date range cannot exceed {MAX_REPORT_DAYS} days.")
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    db = get_db_connection_machine(plant_code)
    _fanuc_machines, live_machines = machines_by_oee_source(db, selected_machine)

    if report_type == "shift":
        rows = fetch_live_shift_records(
            db,
            live_machines,
            start_date,
            end_date,
            plant_code,
            selected_shift=selected_shift,
        )
        rows, truncated = merge_and_cap(rows, MAX_ROWS, include_shift=True)
    else:
        rows = fetch_live_daily_records(
            db, live_machines, start_date, end_date, plant_code
        )
        rows, truncated = merge_and_cap(rows, MAX_ROWS)

    payload = {
        "oee_results": rows,
        "fanuc_machines": _fanuc_machines,
        "live_machines": live_machines,
        "start_date": start_date,
        "end_date": end_date,
        "type": report_type,
    }
    if truncated:
        payload["truncated"] = True
        payload["max_rows"] = MAX_ROWS
    return JsonResponse(payload)
