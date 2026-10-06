"""Package/module `core.views.oeereport`."""

from datetime import datetime
from datetime import time as dtime
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.oee_report_source import (
    _sum_actual_counts,
    fetch_fanuc_shift_records,
    fetch_live_shift_records,
    log_traceability,
    machines_by_oee_source,
    merge_and_cap,
)
from core.utility.shift_utils import get_active_shifts, get_shift_dropdown_options


def get_plant_shift_options(plant_code, db=None):
    """Return shift dropdown options for a plant (wrapper used by tests)."""
    return get_shift_dropdown_options(plant_code, db=db)


ist = ZoneInfo("Asia/Kolkata")
MAX_ROWS = 5000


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


def _get_machine_line_map(db):
    """Return {machine_name: cell_id} for all machines."""
    try:
        rows = db["PMS_machine_info"].find(
            {"machine_name": {"$ne": None, "$ne": ""}},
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


def _get_daily_planning_targets(db, dates, machines):
    """Return daily target by date and machine from planning Date_Values."""
    targets = {
        (date, _plan_machine_key(machine)): 0 for date in dates for machine in machines
    }
    grouped = {}
    for date in dates:
        try:
            parsed = datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            continue
        grouped.setdefault((parsed.year, parsed.strftime("%B").upper()), []).append(
            (date, parsed.day, parsed.strftime("%b").title())
        )

    planning = db["PMS_timing_sprocket_planning"]
    for (year, month), month_dates in grouped.items():
        try:
            plans = list(
                planning.find(
                    {
                        "planning_year": {"$in": [year, str(year)]},
                        "planning_month": {
                            "$in": [month, month[:3], month.title(), month[:3].title()]
                        },
                    },
                    {"data": 1, "uploaded_at": 1},
                ).sort("uploaded_at", -1)
            )
            if not plans:
                continue
            for date, day, month_title in month_dates:
                keys = {str(day), f"{day:02d}-{month_title}".upper()}
                for plan in plans[:1]:
                    for row in plan.get("data", []):
                        machine = (
                            row.get("Machine_Number")
                            or row.get("Machine_ID")
                            or row.get("machine")
                        )
                        key = (date, _plan_machine_key(machine))
                        if key not in targets:
                            continue
                        date_values = row.get("Date_Values", {}) or {}
                        value = 0
                        for raw_key, raw in date_values.items():
                            key_text = str(raw_key).strip().upper()
                            if key_text in keys or key_text.lstrip("0") in keys:
                                value = raw
                                break
                        if not value:
                            value = (
                                row.get("Output_Per_Day")
                                or row.get("planned_qty_per_day")
                                or row.get("Schedule_Qty")
                                or row.get("Scheduled_Qty")
                                or row.get("Total_Qty")
                                or row.get("total_planned_qty")
                                or 0
                            )
                        if not value:
                            continue
                        try:
                            fval = float(value or 0)
                        except (TypeError, ValueError):
                            continue
                        # Add to targets even if machine wasn't pre-seeded
                        if key not in targets:
                            targets[key] = 0
                        targets[key] += fval
        except Exception:
            continue
    return {
        key: int(value) if value.is_integer() else value
        for key, value in targets.items()
    }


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


def _build_detailed_part_count_data(
    machines, start_date, end_date, plant_code, db, raw_rows=None, selected_shift=None
):
    """Build detailed part count rows including zero-production dates."""
    raw_rows = raw_rows or []
    machine_line_map = _get_machine_line_map(db)

    lookup = {}
    for r in raw_rows:
        key = (
            r.get("date", "") or r.get("created_at", ""),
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

    try:
        all_shifts = [item[0] for item in get_shift_dropdown_options(plant_code, db=db)]
    except Exception:
        all_shifts = ["Shift 1", "Shift 2", "Shift 3"]

    # Determine early-morning shifts (start_time < Shift 1 start_time).
    # These shifts begin on the next calendar day but belong to the
    # previous report date's business day (e.g. Shift 3 at 01:00 AM).
    early_shifts = set()
    try:
        from core.utility.shift_utils import _parse_time

        active = get_active_shifts(plant_code, db=db)
        active_sorted = sorted(active, key=lambda s: int(s.get("display_order", 999)))
        if active_sorted:
            shift1_start = _parse_time(active_sorted[0].get("start_time"))
            for sh in active_sorted[1:]:
                st = _parse_time(sh.get("start_time"))
                if st < shift1_start:
                    early_shifts.add(str(sh.get("name", "")).strip())
    except Exception:
        early_shifts = {"Shift 3"}

    # If shift filter is selected, only show that shift
    shifts = [selected_shift] if selected_shift else all_shifts

    daily_targets = _get_daily_planning_targets(db, dates, machines)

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
            }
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
    except Exception:
        pass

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
                else:
                    cnc1 = 0
                    cnc2 = 0
                    total = 0
                target = daily_targets.get((date, _plan_machine_key(machine)), 0) or 0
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
    return enriched


def _get_project_scoped_machines(db, request):
    """
    Return machine list scoped to the project stored in session.
    Falls back to all machines if no project is selected.
    """
    import re as _re

    selected_project = (request.session.get("selected_project") or "").strip()
    if not selected_project:
        return _get_machines_by_line(db)

    all_cells = sorted(db["PMS_machine_info"].distinct("cell_id"))

    def _project_from_cell(cell_id):
        cell = str(cell_id or "").strip().upper()
        head = cell.split("-", 1)[0]
        head = _re.sub(r"CELL.*$", "", head)
        head = _re.sub(r"\d+$", "", head)
        return head or cell

    cells_for_project = [
        c for c in all_cells if _project_from_cell(c) == selected_project.upper()
    ]
    if not cells_for_project:
        return _get_machines_by_line(db)
    return sorted(
        db["PMS_machine_info"].distinct(
            "machine_name", {"cell_id": {"$in": cells_for_project}}
        )
    )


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
    query = {}
    truncated = False
    oee_results = []

    # Machines scoped to session project (no Line dropdown needed)
    all_machines = _get_project_scoped_machines(db, request)
    all_shifts = [list(s) for s in get_shift_dropdown_options(plant_code, db=db)]
    shift_ids = [item[0] for item in all_shifts]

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
                    "start_date": start_date,
                    "end_date": end_date,
                    "total_actual": 0,
                    "report_type": report_type,
                    "selected_project": request.session.get("selected_project", ""),
                },
            )

        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            try:
                fanuc_machines, live_machines = machines_by_oee_source(
                    db, selected_machines
                )
                fanuc_rows = fetch_fanuc_shift_records(
                    db,
                    fanuc_machines,
                    start_date,
                    end_date,
                    plant_code,
                    selected_shift=selected_shift,
                )
                live_rows = fetch_live_shift_records(
                    db,
                    live_machines,
                    start_date,
                    end_date,
                    plant_code,
                    selected_shift=selected_shift,
                )
                raw_rows = fanuc_rows + live_rows
                # Always scope to project machines
                allowed_set = set(all_machines)
                raw_rows = [r for r in raw_rows if r.get("machine") in allowed_set]
                total_actual = _sum_actual_counts(raw_rows)
                raw_rows, truncated = merge_and_cap(
                    raw_rows, MAX_ROWS, include_shift=True
                )

                machine_line_map = _get_machine_line_map(db)
                target_machines = set(selected_machines or all_machines)
                target_machines.update(
                    row.get("machine") for row in raw_rows if row.get("machine")
                )
                daily_targets = _get_daily_planning_targets(
                    db,
                    _get_report_dates(start_date, end_date),
                    target_machines,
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
                    )

                payload = {
                    "report_type": report_type,
                    "oee_results": results,
                    "all_machines": all_machines,
                    "all_shifts": [{"id": s[0], "label": s[1]} for s in all_shifts],
                    "selected_machine": selected_machine,
                    "selected_machines": selected_machines or [],
                    "selected_shift": selected_shift,
                    "start_date": start_date,
                    "end_date": end_date,
                    "total_actual": total_actual,
                }
                if truncated:
                    payload["truncated"] = True
                    payload["max_rows"] = MAX_ROWS
                return JsonResponse(payload)
            except Exception as exc:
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
                "start_date": start_date,
                "end_date": end_date,
                "total_actual": 0,
                "report_type": report_type,
                "selected_project": request.session.get("selected_project", ""),
            },
        )

    fanuc_machines, live_machines = machines_by_oee_source(db, selected_machines)
    fanuc_rows = fetch_fanuc_shift_records(
        db,
        fanuc_machines,
        start_date,
        end_date,
        plant_code,
        selected_shift=selected_shift,
    )
    live_rows = fetch_live_shift_records(
        db,
        live_machines,
        start_date,
        end_date,
        plant_code,
        selected_shift=selected_shift,
    )
    raw_rows = fanuc_rows + live_rows
    allowed_set = set(all_machines)
    raw_rows = [r for r in raw_rows if r.get("machine") in allowed_set]
    total_actual = _sum_actual_counts(raw_rows)
    raw_rows, truncated = merge_and_cap(raw_rows, MAX_ROWS, include_shift=True)

    machine_line_map = _get_machine_line_map(db)
    target_machines = set(selected_machines or all_machines)
    target_machines.update(row.get("machine") for row in raw_rows if row.get("machine"))
    daily_targets = _get_daily_planning_targets(
        db,
        _get_report_dates(start_date, end_date),
        target_machines,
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
            "start_date": start_date,
            "end_date": end_date,
            "total_actual": total_actual,
            "report_type": report_type,
            "selected_project": request.session.get("selected_project", ""),
        },
    )
