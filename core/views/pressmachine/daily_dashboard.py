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
    naive_bounds,
    num,
    production_day,
    shift_window,
    to_seconds,
    wo_time_match,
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


def _parse_date(value: str | None) -> date:
    if value:
        try:
            return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
        except ValueError:
            pass
    return production_day()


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


def _machine_label(doc: dict[str, Any]) -> str:
    name = (doc.get("machine_name") or doc.get("machine_id") or "").strip()
    return name or "—"


def _build_payload(db, selected: date) -> dict[str, Any]:
    start, end = shift_window(selected, "ALL")
    start_n, end_n = naive_bounds(start, end)
    date_str = selected.strftime("%Y-%m-%d")
    display = selected.strftime("%d-%m-%Y")
    match = wo_time_match(start_n, end_n)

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
                "running_duration": 1,
                "idle_duration": 1,
                "downtime_duration": 1,
                "unplanned_downtime": 1,
            },
        )
        .max_time_ms(QUERY_MAX_TIME_MS)
    )

    by_machine: dict[str, dict[str, Any]] = {}
    total_run = 0.0
    total_idle = 0.0
    total_down = 0.0
    machines_no_wo = set()
    machines_no_op = set()

    for row in wo_rows:
        mid = str(row.get("machine_id") or row.get("machine_name") or "").strip()
        if not mid:
            continue
        label = _machine_label(row)
        bucket = by_machine.setdefault(
            mid,
            {
                "label": label,
                "strokes": 0,
                "run": 0.0,
                "idle": 0.0,
                "down": 0.0,
                "has_wo": False,
                "has_op": False,
            },
        )
        if label and label != "—":
            bucket["label"] = label
        strokes = int(num(row.get("stroke_count")))
        run_s = to_seconds(row.get("running_duration"))
        idle_s = to_seconds(row.get("idle_duration"))
        down_s = to_seconds(row.get("downtime_duration"))
        bucket["strokes"] += strokes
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

    for mid, bucket in by_machine.items():
        if not bucket["has_wo"]:
            machines_no_wo.add(mid)
        if not bucket["has_op"]:
            machines_no_op.add(mid)

    # Unplanned downtime for the day
    dt_docs = list(db[DT_COL].find({"date": date_str}).max_time_ms(QUERY_MAX_TIME_MS))
    dt_by_machine: dict[str, float] = defaultdict(float)
    dt_by_reason: dict[str, float] = defaultdict(float)
    dt_by_employee: dict[str, dict[str, float]] = defaultdict(
        lambda: defaultdict(float)
    )
    total_unplanned_mins = 0.0

    for doc in dt_docs:
        mid = str(doc.get("machine_id") or doc.get("process_name") or "—").strip()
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

    # Prefer WO downtime seconds if unplanned empty
    if total_unplanned_mins <= 0 and total_down > 0:
        total_unplanned_mins = total_down / 60.0

    machine_items = sorted(
        by_machine.values(), key=lambda x: (-x["strokes"], x["label"].lower())
    )
    prod_cats = [m["label"] for m in machine_items]
    prod_vals = [m["strokes"] for m in machine_items]
    prod_total = sum(prod_vals)

    # Single-machine performance: pick top stroke machine, else first
    top = machine_items[0] if machine_items else None
    if top:
        run_m = int(round(top["run"] / 60.0))
        idle_m = int(round(top["idle"] / 60.0))
        off_m = int(round(top["down"] / 60.0))
        # Off time fallback from window remainder not available → use downtime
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

    # Machine downtime bars (minutes)
    if dt_by_machine:
        mdt_sorted = sorted(dt_by_machine.items(), key=lambda x: -x[1])[:12]
        mdt_cats = [k for k, _ in mdt_sorted]
        mdt_vals = [int(round(v)) for _, v in mdt_sorted]
        mdt_labels = [_fmt_hm_from_mins(v) for v in mdt_vals]
        mdt_total = _fmt_hm_from_mins(sum(mdt_vals))
    else:
        mdt_sorted = sorted(
            ((m["label"], m["down"] / 60.0) for m in machine_items if m["down"] > 0),
            key=lambda x: -x[1],
        )[:12]
        mdt_cats = [k for k, _ in mdt_sorted]
        mdt_vals = [int(round(v)) for _, v in mdt_sorted]
        mdt_labels = [_fmt_hm_from_mins(v) for v in mdt_vals]
        mdt_total = _fmt_hm_from_mins(sum(mdt_vals))

    # Per-day machine stacked run/idle/down (minutes)
    pdm_cats = []
    run_series, idle_series, down_series = [], [], []
    for m in machine_items[:12]:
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
            "total_machines": len(by_machine),
            "missed_checkins": len(machines_no_op),
            "no_workorder": len(machines_no_wo),
            "run_time": _fmt_hhmm_hrs(total_run),
            "idle_time": _fmt_hhmm_hrs(total_idle),
            "downtime": _fmt_hhmm_hrs(
                total_down if total_down else total_unplanned_mins * 60
            ),
        },
        "machine_performance": perf,
        "production": {
            "total": prod_total,
            "categories": prod_cats,
            "values": prod_vals,
        },
        "stroke": {
            "total": prod_total,
            "categories": prod_cats,
            "values": prod_vals,
        },
        "machine_downtime": {
            "total_label": mdt_total,
            "categories": mdt_cats,
            "values_minutes": mdt_vals,
            "labels": mdt_labels,
        },
        "per_day_machine": {
            "subtitle": "All Machine",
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
    }


@mongo_login_required
def daily_dashboard_page(request):
    """Render Daily Dashboard page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    selected = _parse_date(None)
    return render(
        request,
        "pressmachine/daily_dashboard.html",
        {
            "default_date": selected.strftime("%Y-%m-%d"),
            "display_date": selected.strftime("%d-%m-%Y"),
            "plant_code": plant_code,
        },
    )


@mongo_login_required
@require_GET
def daily_dashboard_api(request):
    """JSON payload for Daily Dashboard from work_order_entry."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    selected = _parse_date(request.GET.get("date"))
    try:
        db = get_db_connection_machine(plant_code)
        payload = _build_payload(db, selected)
        payload["plant_code"] = plant_code
        return JsonResponse(payload)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)
