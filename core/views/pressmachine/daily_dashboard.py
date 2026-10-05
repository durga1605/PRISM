"""Daily Dashboard — KPIs/charts from work_order_entry + unplanned downtime."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required
from core.views.pressmachine.wo_utils import (
    WO_COL,
    calendar_today,
    event_matches_dashboard,
    get_ms_stroke_hourly,
    get_ms_stroke_map,
    get_shift_options,
    num,
    production_event_key,
    shift_window,
    to_seconds,
    wo_calendar_day_match,
)

IST = timezone(timedelta(hours=5, minutes=30))
DT_COL = "PMS_unplanneddowntime"
QUERY_MAX_TIME_MS = 25000

REASON_COLORS = [
    "#f97316",
    "#22c55e",
    "#a855f7",
    "#06b6d4",
    "#ef4444",
    "#84cc16",
    "#eab308",
    "#14b8a6",
    "#6366f1",
    "#ec4899",
    "#8b5cf6",
    "#64748b",
    "#0ea5e9",
    "#f43f5e",
    "#10b981",
]


def _parse_date(value: str | None, *, plant_code: str = "") -> date:
    if value:
        try:
            return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
        except ValueError:
            pass
    return calendar_today()


def _fmt_hhmm_hrs(secs: float) -> str:
    total = max(0, int(round(secs or 0)))
    hours, rem = divmod(total, 3600)
    mins = rem // 60
    return f"{hours:02d}:{mins:02d} hrs"


def _fmt_hm_from_mins(mins: float) -> str:
    total = max(0, int(round(mins or 0)))
    hours, rem = divmod(total, 60)
    return f"{hours}h {rem}m"


def _mins_label(mins: int) -> str:
    hours, rem = divmod(max(0, int(mins)), 60)
    return f"{hours:02d} hrs {rem:02d} mins"


def _parse_machine(value: str | None) -> str:
    raw = str(value or "").strip()
    if raw.lower() in ("", "all", "none", "-"):
        return ""
    return raw


def _load_machine_registry(db) -> list[dict[str, Any]]:
    """Unique machine_name values from work_order_entry (master list for all charts)."""
    pipeline = [
        {
            "$match": {
                "machine_name": {
                    "$exists": True,
                    "$nin": [None, "", "-", "None"],
                }
            }
        },
        {
            "$group": {
                "_id": "$machine_name",
                "ids": {"$addToSet": "$machine_id"},
            }
        },
        {"$sort": {"_id": 1}},
    ]
    registry: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in db[WO_COL].aggregate(pipeline, allowDiskUse=True):
        name = str(row.get("_id") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        aliases = {name}
        for raw_id in row.get("ids") or []:
            mid = str(raw_id or "").strip()
            if mid and mid not in ("-", "None"):
                aliases.add(mid)
        registry.append(
            {
                "key": name,
                "label": name,
                "aliases": aliases,
            }
        )
    return registry


def _registry_from_wo(by_machine: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Fallback machine list when PMS_machine_info is empty."""
    items = []
    for key, bucket in sorted(by_machine.items(), key=lambda x: x[1]["label"].lower()):
        label = bucket.get("label") or key
        items.append({"key": key, "label": label, "aliases": {key, label}})
    return items


def _match_machine_key(
    row: dict[str, Any], registry: list[dict[str, Any]]
) -> tuple[str, str]:
    """Map WO row → (machine_name key, display label)."""
    mname = str(row.get("machine_name") or "").strip()
    mid = str(row.get("machine_id") or "").strip()
    for item in registry:
        if mname and mname in item["aliases"]:
            return item["key"], item["label"]
        if mid and (mid in item["aliases"] or mid == item["label"]):
            return item["key"], item["label"]
    key = mname or mid
    if not key:
        return "", "—"
    return key, mname or mid


def _filter_registry(
    registry: list[dict[str, Any]], machine: str
) -> list[dict[str, Any]]:
    """Keep registry rows that match selected machine_name / alias."""
    if not machine:
        return registry
    matched = [
        item
        for item in registry
        if item["key"] == machine or machine in (item.get("aliases") or set())
    ]
    if matched:
        return matched
    return [{"key": machine, "label": machine, "aliases": {machine}}]


def _alias_list(registry: list[dict[str, Any]], machine: str) -> list[str]:
    names = {machine} if machine else set()
    for item in registry:
        names.update(item.get("aliases") or [])
        names.add(item.get("key") or "")
        names.add(item.get("label") or "")
    names.discard("")
    return list(names)


def _hour_bucket_label(hour: int) -> str:
    nxt = (hour + 1) % 24
    return f"{hour}-{nxt} hours"


def _build_hourly_stroke_buckets(
    wo_rows: list[dict[str, Any]], start: datetime, end: datetime
) -> tuple[list[str], list[int]]:
    """Hourly stroke totals from work_order_entry (fallback when no machine_status)."""
    start_ist = start if start.tzinfo else start.replace(tzinfo=IST)
    end_ist = end if end.tzinfo else end.replace(tzinfo=IST)
    hours: list[int] = []
    cursor = start_ist
    while cursor < end_ist:
        hours.append(cursor.hour)
        cursor += timedelta(hours=1)

    totals = {h: 0 for h in hours}
    for row in wo_rows:
        ts = row.get("timestamp") or row.get("work_start_time")
        if not isinstance(ts, datetime):
            continue
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=IST)
        else:
            ts = ts.astimezone(IST)
        if ts < start_ist or ts >= end_ist:
            continue
        totals[ts.hour] = totals.get(ts.hour, 0) + int(num(row.get("stroke_count")))

    categories = [_hour_bucket_label(h) for h in hours]
    values = [totals.get(h, 0) for h in hours]
    return categories, values


def _event_ts(row: dict[str, Any]) -> datetime:
    ts = row.get("timestamp") or row.get("work_start_time")
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            return ts.replace(tzinfo=IST)
        return ts.astimezone(IST)
    return datetime.min.replace(tzinfo=IST)


def _latest_production_events(wo_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep one document per production event (reference_id/reference, else _id).

    MES may write several snapshots for the same event; qty/strokes on each
    snapshot are the event totals, so summing snapshots would over-count.
    Distinct work orders keep distinct reference ids and are all retained.
    """
    latest: dict[Any, dict[str, Any]] = {}
    for row in wo_rows:
        key = production_event_key(row)
        prev = latest.get(key)
        if prev is None or _event_ts(row) >= _event_ts(prev):
            latest[key] = row
    return list(latest.values())


def _machine_chart_rows(
    registry: list[dict[str, Any]], by_machine: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """One row per master machine; include zeros when no WO data."""
    rows: list[dict[str, Any]] = []
    used_keys: set[str] = set()
    for item in registry:
        bucket = by_machine.get(item["key"], {})
        rows.append(
            {
                "key": item["key"],
                "label": item["label"],
                "strokes": int(bucket.get("strokes") or 0),
                "production": int(bucket.get("production") or 0),
                "run": float(bucket.get("run") or 0),
                "idle": float(bucket.get("idle") or 0),
                "down": float(bucket.get("down") or 0),
                "has_wo": bool(bucket.get("has_wo")),
                "has_op": bool(bucket.get("has_op")),
            }
        )
        used_keys.add(item["key"])

    extras = [
        by_machine[k]
        for k in sorted(by_machine.keys())
        if k not in used_keys and by_machine[k].get("label")
    ]
    for bucket in extras:
        rows.append(
            {
                "key": bucket.get("key", ""),
                "label": bucket["label"],
                "strokes": int(bucket.get("strokes") or 0),
                "production": int(bucket.get("production") or 0),
                "run": float(bucket.get("run") or 0),
                "idle": float(bucket.get("idle") or 0),
                "down": float(bucket.get("down") or 0),
                "has_wo": bool(bucket.get("has_wo")),
                "has_op": bool(bucket.get("has_op")),
            }
        )
    return rows


def _build_payload(
    db, selected: date, machine: str = "", plant_code: str = "", shift: str = "ALL"
) -> dict[str, Any]:
    start, end = shift_window(selected, shift, plant_code=plant_code)
    date_str = selected.strftime("%Y-%m-%d")
    display = selected.strftime("%d-%m-%Y")
    # Wide calendar-day fetch (UTC/IST/string-safe), then filter to shift window in Python.
    match: dict[str, Any] = wo_calendar_day_match(selected)

    registry = _load_machine_registry(db)
    machine_options = [item["label"] for item in registry]
    registry = _filter_registry(registry, machine)
    if machine:
        aliases = _alias_list(registry, machine)
        match = {
            "$and": [
                match,
                {
                    "$or": [
                        {"machine_name": {"$in": aliases}},
                        {"machine_id": {"$in": aliases}},
                    ]
                },
            ]
        }

    wo_rows = list(
        db[WO_COL]
        .find(
            match,
            {
                "machine_id": 1,
                "machine_name": 1,
                "operator_id": 1,
                "work_order": 1,
                "stroke_count": 1,
                "work_order_count": 1,
                "running_duration": 1,
                "idle_duration": 1,
                "downtime_duration": 1,
                "unplanned_downtime": 1,
                "timestamp": 1,
                "work_start_time": 1,
                "reference_id": 1,
                "reference": 1,
                "flag": 1,
            },
        )
        .max_time_ms(QUERY_MAX_TIME_MS)
    )
    # Keep all active-ish rows; Annur and other plants use inconsistent flag values.
    wo_rows = [
        row
        for row in wo_rows
        if event_matches_dashboard(
            row.get("timestamp") or row.get("work_start_time"),
            selected,
            start,
            end,
            shift,
        )
    ]
    wo_rows = _latest_production_events(wo_rows)

    by_machine: dict[str, dict[str, Any]] = {}
    total_run = 0.0
    total_idle = 0.0
    total_down = 0.0
    machines_no_wo: set[str] = set()
    machines_no_op: set[str] = set()

    for row in wo_rows:
        mid, label = _match_machine_key(row, registry)
        if not mid:
            continue
        bucket = by_machine.setdefault(
            mid,
            {
                "key": mid,
                "label": label,
                "strokes": 0,
                "production": 0,
                "run": 0.0,
                "idle": 0.0,
                "down": 0.0,
                "has_wo": False,
                "has_op": False,
            },
        )
        if label and label != "—":
            bucket["label"] = label
        bucket["strokes"] += int(num(row.get("stroke_count")))
        production = int(num(row.get("work_order_count")))
        run_s = to_seconds(row.get("running_duration"))
        idle_s = to_seconds(row.get("idle_duration"))
        down_s = to_seconds(row.get("downtime_duration"))
        bucket["production"] += production
        bucket["run"] += run_s
        bucket["idle"] += idle_s
        bucket["down"] += down_s
        total_run += run_s
        total_idle += idle_s
        total_down += down_s
        wo = str(row.get("work_order") or "").strip()
        op = str(row.get("operator_id") or "").strip()
        if wo and wo not in ("-", "None"):
            bucket["has_wo"] = True
        if op and op not in ("-", "None"):
            bucket["has_op"] = True

    ms_strokes = get_ms_stroke_map(db, start, end, machine)

    print("MS STROKES    :", ms_strokes)
    print("MS TOTAL      :", sum(ms_strokes.values()))
    print("==============================================")

    for mkey, bucket in by_machine.items():
        mname = bucket.get("label") or mkey
        bucket["strokes"] = ms_strokes.get(mname, 0)

    if not registry:
        registry = _registry_from_wo(by_machine)

    machine_rows = _machine_chart_rows(registry, by_machine)
    for mrow in machine_rows:
        if not mrow.get("strokes"):
            mrow["strokes"] = ms_strokes.get(mrow["label"], 0)
    if not machine_options:
        machine_options = [
            m["label"]
            for m in machine_rows
            if str(m.get("label") or "").strip() not in ("", "—")
        ]
    for m in machine_rows:
        if not m["has_wo"]:
            machines_no_wo.add(m["key"])
        if not m["has_op"]:
            machines_no_op.add(m["key"])

    total_unique = len(registry) if registry else len(machine_rows)

    # Unplanned downtime for the day
    dt_query: dict[str, Any] = {"date": date_str}
    if machine:
        aliases = _alias_list(registry, machine)
        dt_query["$or"] = [
            {"process_name": {"$in": aliases}},
            {"machine_name": {"$in": aliases}},
            {"machine_id": {"$in": aliases}},
        ]
    dt_docs = list(db[DT_COL].find(dt_query).max_time_ms(QUERY_MAX_TIME_MS))
    dt_by_machine: dict[str, float] = defaultdict(float)
    dt_by_reason: dict[str, float] = defaultdict(float)
    dt_by_employee: dict[str, dict[str, float]] = defaultdict(
        lambda: defaultdict(float)
    )
    total_unplanned_mins = 0.0

    for doc in dt_docs:
        mid, _ = _match_machine_key(
            {
                "machine_id": str(doc.get("machine_id") or "").strip(),
                "machine_name": str(
                    doc.get("process_name") or doc.get("machine_name") or ""
                ).strip(),
            },
            registry,
        )
        if not mid:
            mid = str(
                doc.get("process_name")
                or doc.get("machine_name")
                or doc.get("machine_id")
                or "—"
            ).strip()
        emp = str(
            doc.get("employee_name") or doc.get("operator_id") or "Unknown"
        ).strip()
        for item in doc.get("unplanned_downtime") or []:
            mins = num(item.get("minutes"))
            reason = (
                item.get("short_text")
                or item.get("code_group")
                or item.get("code")
                or "Others"
            )
            reason = str(reason).strip() or "Others"
            dt_by_machine[mid] += mins
            dt_by_reason[reason] += mins
            dt_by_employee[emp][reason] += mins
            total_unplanned_mins += mins

    # PMS unplanned is day-level (no shift) — use it for downtime charts/KPIs only.
    # Do not replace WO run/idle/down used by the single-machine donut.
    kpi_down_secs = (
        total_unplanned_mins * 60.0 if total_unplanned_mins > 0 else total_down
    )

    machine_items = machine_rows
    machine_cats = [m["label"] for m in machine_items]
    prod_vals = [m["production"] for m in machine_items]
    prod_total = sum(prod_vals)
    stroke_vals = [m["strokes"] for m in machine_items]
    stroke_total = sum(stroke_vals)

    hour_cats, hour_vals = get_ms_stroke_hourly(db, start, end, machine)
    if not hour_cats:
        hour_cats, hour_vals = _build_hourly_stroke_buckets(wo_rows, start, end)
    hour_total = sum(hour_vals)

    # SPM = stroke_count / running minutes (machine-wise)
    spm_cats = machine_cats[:]
    spm_vals = []
    for m in machine_items:
        run_min = m["run"] / 60.0 if m["run"] > 0 else 0.0
        spm = round(m["strokes"] / run_min, 2) if run_min > 0 else 0.0
        spm_vals.append(spm)
    total_run_min = total_run / 60.0 if total_run > 0 else 0.0
    spm_avg = round(stroke_total / total_run_min, 2) if total_run_min > 0 else 0.0

    top = None
    if machine:
        for item in machine_items:
            if item["key"] == machine or item["label"] == machine:
                top = item
                break
    if top is None:
        ranked = sorted(
            machine_items,
            key=lambda x: (-(x["run"] + x["idle"] + x["down"]), -x["strokes"]),
        )
        top = ranked[0] if ranked else None
    if top:
        run_m = int(round(top["run"] / 60.0))
        idle_m = int(round(top["idle"] / 60.0))
        off_m = int(round(top["down"] / 60.0))
        perf = {
            "machine": top["label"],
            "run_minutes": run_m,
            "idle_minutes": idle_m,
            "off_minutes": off_m,
            "labels": {
                "run": f"{_mins_label(run_m)} Run",
                "idle": f"{_mins_label(idle_m)} Idle",
                "off": f"{_mins_label(off_m)} Off Time",
            },
        }
    else:
        perf = {
            "machine": "—",
            "run_minutes": 0,
            "idle_minutes": 0,
            "off_minutes": 0,
            "labels": {
                "run": "00 hrs 00 mins Run",
                "idle": "00 hrs 00 mins Idle",
                "off": "00 hrs 00 mins Off Time",
            },
        }

    # Machine downtime bars (minutes) — PMS_unplanneddowntime
    mdt_cats = [m["label"] for m in machine_items]
    mdt_vals = []
    for m in machine_items:
        mins = dt_by_machine.get(m["key"], 0.0)
        if mins <= 0:
            mins = m["down"] / 60.0
        mdt_vals.append(int(round(mins)))
    mdt_labels = [_fmt_hm_from_mins(v) for v in mdt_vals]
    mdt_total = _fmt_hm_from_mins(sum(mdt_vals))

    # Per-day machine stacked run/idle/down (minutes) — all machines
    pdm_cats = []
    run_series, idle_series, down_series = [], [], []
    for m in machine_items:
        r = int(round(m["run"] / 60.0))
        i = int(round(m["idle"] / 60.0))
        d = int(round(m["down"] / 60.0))
        total_m = r + i + d
        pdm_cats.append(f"{m['label']} - {_fmt_hm_from_mins(total_m)}")
        run_series.append(r)
        idle_series.append(i)
        down_series.append(d)

    # Employee downtime stacked
    emp_items = sorted(
        dt_by_employee.items(),
        key=lambda x: -sum(x[1].values()),
    )[:10]
    all_reasons = sorted(
        {r for reasons in dt_by_employee.values() for r in reasons}
        or set(dt_by_reason.keys())
    )
    emp_cats = []
    emp_series = []
    for emp, reasons in emp_items:
        emp_total = sum(reasons.values())
        emp_cats.append(f"{emp} {_fmt_hm_from_mins(emp_total)}")
    for idx, reason in enumerate(all_reasons):
        emp_series.append(
            {
                "name": reason,
                "color": REASON_COLORS[idx % len(REASON_COLORS)],
                "data": [
                    int(round(reasons.get(reason, 0))) for _, reasons in emp_items
                ],
            }
        )

    # Reason bars
    reason_sorted = sorted(dt_by_reason.items(), key=lambda x: -x[1])[:15]
    reason_cats = [k for k, _ in reason_sorted]
    reason_vals = [int(round(v)) for _, v in reason_sorted]
    reason_labels = [_fmt_hm_from_mins(v) for v in reason_vals]

    return {
        "date": display,
        "iso_date": date_str,
        "activity": {
            "total_machines": total_unique,
            "total_machines_detail": {
                "run_time": _fmt_hhmm_hrs(total_run),
                "idle_time": _fmt_hhmm_hrs(total_idle),
                "downtime": _fmt_hhmm_hrs(kpi_down_secs),
            },
            "missed_checkins": len(machines_no_op),
            "no_workorder": len(machines_no_wo),
            "run_time": _fmt_hhmm_hrs(total_run),
            "idle_time": _fmt_hhmm_hrs(total_idle),
            "downtime": _fmt_hhmm_hrs(kpi_down_secs),
        },
        "machine_performance": perf,
        # Production = work_order_count; Strokes = machine_status
        "stroke_day": {
            "total": prod_total,
            "categories": machine_cats,
            "values": prod_vals,
        },
        "strokes_per_day": {
            "total": stroke_total,
            "categories": machine_cats,
            "values": stroke_vals,
        },
        "stroke_per_hour": {
            "total": hour_total,
            "categories": hour_cats,
            "values": hour_vals,
        },
        "stroke_per_minute": {
            "total": spm_avg,
            "categories": spm_cats,
            "values": spm_vals,
            "formula": "SPM = stroke_count ÷ running minutes",
            "subtitle": "Strokes per minute of run time",
        },
        "machine_downtime": {
            "total_label": mdt_total,
            "categories": mdt_cats,
            "values_minutes": mdt_vals,
            "labels": mdt_labels,
        },
        "per_day_machine": {
            "subtitle": machine if machine else "All Machine",
            "categories": pdm_cats,
            "series": [
                {
                    "name": "Run Time",
                    "color": "#22c55e",
                    "data": run_series,
                    "labels": [_fmt_hm_from_mins(v) if v else "" for v in run_series],
                },
                {
                    "name": "Idle Time",
                    "color": "#eab308",
                    "data": idle_series,
                    "labels": [_fmt_hm_from_mins(v) if v else "" for v in idle_series],
                },
                {
                    "name": "Off Time",
                    "color": "#ef4444",
                    "data": down_series,
                    "labels": [_fmt_hm_from_mins(v) if v else "" for v in down_series],
                },
            ],
        },
        "downtime_employee": {
            "total_label": _fmt_hm_from_mins(total_unplanned_mins),
            "categories": emp_cats,
            "series": emp_series,
        },
        "downtime_reason": {
            "total_label": _fmt_hm_from_mins(total_unplanned_mins),
            "categories": reason_cats,
            "values_minutes": reason_vals,
            "labels": reason_labels,
        },
        "machine_options": machine_options,
        "selected_machine": machine,
    }


@mongo_login_required
def daily_dashboard_page(request):
    """Render Daily Dashboard page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    selected = calendar_today()
    return render(
        request,
        "pressmachine/daily_dashboard.html",
        {
            "default_date": selected.strftime("%Y-%m-%d"),
            "display_date": selected.strftime("%d-%m-%Y"),
            "plant_code": plant_code,
            "shift_options": get_shift_options(plant_code),
        },
    )


@mongo_login_required
@require_GET
def daily_dashboard_api(request):
    """JSON payload for Daily Dashboard from work_order_entry."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    selected = _parse_date(request.GET.get("date"), plant_code=plant_code)
    machine = _parse_machine(request.GET.get("machine"))
    shift = (request.GET.get("shift") or "ALL").strip()
    plant_code = (request.session.get("plant_code") or "").strip()
    try:
        db = get_db_connection_machine(plant_code)
        payload = _build_payload(
            db, selected, machine, plant_code=plant_code, shift=shift
        )
        payload["plant_code"] = plant_code
        payload["selected_shift"] = shift
        payload["shift_options"] = get_shift_options(plant_code)
        return JsonResponse(payload)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)
