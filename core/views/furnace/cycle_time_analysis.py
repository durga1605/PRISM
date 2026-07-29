"""Furnace cycle time analysis from heat_treatment cycles vs configurable target."""

import calendar
import json
import re
from datetime import datetime, timedelta, timezone

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt

from core.mongo_connection import get_db_connection_machine

from .dashboard import get_plant_sqf_labels
from .utilization_calculator import label_to_machine_id, machine_id_to_label

IST = timezone(timedelta(hours=5, minutes=30))

DEFAULT_TARGET_MIN = 600.0

PROJECTION = {
    "_id": 0,
    "chargeno": 1,
    "scanned_machine": 1,
    "start_time": 1,
    "end_time": 1,
    "updatedat": 1,
}


def get_plant_code(request):
    """Plant code from query or session."""
    return (
        request.GET.get("plant_code") or request.session.get("plant_code") or ""
    ).strip()


def _safe_datetime(value):
    if isinstance(value, datetime):
        return value
    return None


def _normalize_machine(machine_name):
    raw = (machine_name or "").strip()
    if not raw:
        return ""
    upper = raw.upper()
    if upper == "ALL":
        return "ALL"
    return machine_id_to_label(label_to_machine_id(upper))


def _current_month_key_ist():
    now = datetime.now(IST)
    return f"{now.year:04d}-{now.month:02d}"


def _month_bounds(month_key):
    if not month_key:
        month_key = _current_month_key_ist()
    try:
        year_s, month_s = month_key.split("-")
        year, month = int(year_s), int(month_s)
        start = datetime(year, month, 1, 0, 0, 0)
        _, last_day = calendar.monthrange(year, month)
        end = datetime(year, month, last_day, 23, 59, 59, 999999)
        return start, end
    except Exception:  # pylint: disable=broad-except
        return None, None


def _cycle_duration_minutes(doc):
    """Duration of a single charge cycle in minutes. Falls back to 0 if bad data."""
    start_dt = _safe_datetime(doc.get("start_time"))
    end_dt = _safe_datetime(doc.get("end_time")) or _safe_datetime(doc.get("updatedat"))
    if not start_dt:
        return 0.0
    if not end_dt or end_dt <= start_dt:
        return 0.0
    return (end_dt - start_dt).total_seconds() / 60.0


def _to_ist_naive(value):
    dt = _safe_datetime(value)
    if not dt:
        return None
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(IST).replace(tzinfo=None)


def _date_label(dt):
    return dt.strftime("%b %d").replace(" 0", " ")


def _att_tone(attainment_pct):
    """Color tone: green ≥ 90%, yellow 70–90%, red < 70%."""
    if attainment_pct is None:
        return "gray"
    if attainment_pct >= 90.0:
        return "green"
    if attainment_pct >= 70.0:
        return "yellow"
    return "red"


def _machine_regex(machine):
    mid = label_to_machine_id(machine)
    if mid.startswith("SQF") and mid[3:].isdigit():
        n = int(mid[3:])
        return {"$regex": rf"^\s*SQF[-_]?0*{n}\s*$", "$options": "i"}
    return {"$regex": f"^\\s*{re.escape(machine)}\\s*$", "$options": "i"}


def _parse_payload(request):
    if request.method == "POST":
        try:
            return json.loads(request.body.decode("utf-8") or "{}")
        except Exception:  # pylint: disable=broad-except
            return {}
    return request.GET.dict()


def cycle_time_analysis(request):
    """Render cycle time analysis page."""
    plant_code = get_plant_code(request)
    plant_machines = get_plant_sqf_labels(plant_code) if plant_code else ["SQF-01"]
    return render(
        request,
        "Furnace/cycle_time_analysis.html",
        {
            "plant_code": plant_code,
            "default_month": _current_month_key_ist(),
            "sqf_machines": plant_machines,
        },
    )


def _fetch_month_docs(collection, start_dt, end_dt, machine_filter):
    query = {"start_time": {"$gte": start_dt, "$lte": end_dt}}
    if machine_filter != "ALL":
        query["scanned_machine"] = _machine_regex(machine_filter)
    return list(
        collection.find(query, PROJECTION)
        .sort("start_time", 1)
        .limit(5000)
        .max_time_ms(45000)
    )


def _list_all_machines(plant_code, machines_seen):
    plant = get_plant_sqf_labels(plant_code) if plant_code else []
    if not plant:
        return sorted(set(machines_seen)) if machines_seen else ["SQF-01"]
    return plant


def _aggregate_cycles(docs, targets):
    """
    Group cycles by (machine, date). Compute per-cell avg cycle time + attainment.

    targets: dict machine -> target_minutes (default DEFAULT_TARGET_MIN)
    Returns day_machine dict and overall totals.
    """
    day_machine = {}
    total_minutes = 0.0
    total_cycles = 0

    for doc in docs:
        machine = _normalize_machine(doc.get("scanned_machine"))
        start_ist = _to_ist_naive(doc.get("start_time"))
        if not machine or not start_ist:
            continue
        dur = _cycle_duration_minutes(doc)
        if dur <= 0:
            continue

        date_key = start_ist.strftime("%Y-%m-%d")
        target = targets.get(machine, DEFAULT_TARGET_MIN)

        bucket = day_machine.setdefault(date_key, {}).setdefault(
            machine,
            {
                "date": date_key,
                "machine": machine,
                "cycles": 0,
                "total_min": 0.0,
                "target": target,
                "details": [],
            },
        )
        bucket["cycles"] += 1
        bucket["total_min"] += dur
        total_minutes += dur
        total_cycles += 1

        end_dt = _safe_datetime(doc.get("end_time")) or _safe_datetime(
            doc.get("updatedat")
        )
        bucket["details"].append(
            {
                "charge_no": (doc.get("chargeno") or "").strip() or "-",
                "start": start_ist.strftime("%d/%m/%Y, %H:%M:%S"),
                "end": (
                    _to_ist_naive(end_dt).strftime("%d/%m/%Y, %H:%M:%S")
                    if _to_ist_naive(end_dt)
                    else "-"
                ),
                "duration_min": round(dur, 2),
            }
        )

    return day_machine, total_minutes, total_cycles


def _active_date_span(day_machine, fallback_start):
    active_keys = sorted(day_machine.keys())
    if not active_keys:
        return [fallback_start.strftime("%Y-%m-%d")]
    span_start = datetime.strptime(active_keys[0], "%Y-%m-%d").date()
    span_end = datetime.strptime(active_keys[-1], "%Y-%m-%d").date()
    dates = []
    cursor = span_start
    while cursor <= span_end:
        dates.append(cursor.strftime("%Y-%m-%d"))
        cursor += timedelta(days=1)
    return dates


def _build_detail_rows(dates, machines, day_machine):
    rows = []
    for date_key in dates:
        for machine in machines:
            cell = day_machine.get(date_key, {}).get(machine)
            if not cell or cell["cycles"] == 0:
                continue
            avg = round(cell["total_min"] / cell["cycles"], 2)
            target = cell["target"]
            att = round((avg / target) * 100.0, 2) if target > 0 else 0.0
            variance = round(avg - target, 2)
            tone = _att_tone(att)
            rows.append(
                {
                    "date": datetime.strptime(date_key, "%Y-%m-%d").strftime(
                        "%d/%m/%Y"
                    ),
                    "date_key": date_key,
                    "machine": machine,
                    "cycles": cell["cycles"],
                    "avg_cycle_min": avg,
                    "target_min": target,
                    "attainment_pct": att,
                    "variance_min": variance,
                    "tone": tone,
                    "details": cell["details"],
                }
            )
    return rows


def _build_daily_trend(dates, day_machine, machines):
    """Average cycle time across active machines per day."""
    daily = []
    for date_key in dates:
        avgs = []
        for machine in machines:
            cell = day_machine.get(date_key, {}).get(machine)
            if cell and cell["cycles"] > 0:
                avgs.append(cell["total_min"] / cell["cycles"])
        avg_day = round(sum(avgs) / len(avgs), 2) if avgs else 0.0
        daily.append(
            {
                "date_key": date_key,
                "label": _date_label(datetime.strptime(date_key, "%Y-%m-%d")),
                "avg_min": avg_day,
                "has_data": bool(avgs),
            }
        )

    scale_max = max((d["avg_min"] for d in daily), default=0.0)
    for item in daily:
        width = 2
        if scale_max > 0 and item["avg_min"] > 0:
            width = max(2, min(99, round((item["avg_min"] / scale_max) * 100)))
        item["width_pct"] = width
    return daily, scale_max


def _build_heatmap(dates, machines, day_machine):
    heatmap = {
        "dates": [
            {
                "date_key": d,
                "label": _date_label(datetime.strptime(d, "%Y-%m-%d")),
            }
            for d in dates
        ],
        "machines": machines,
        "cells": {},
    }
    for date_key in dates:
        for machine in machines:
            cell = day_machine.get(date_key, {}).get(machine)
            key = f"{machine}|{date_key}"
            if not cell or cell["cycles"] == 0:
                heatmap["cells"][key] = {"label": "-", "att": None, "tone": "gray"}
                continue
            avg = cell["total_min"] / cell["cycles"]
            target = cell["target"]
            att = round((avg / target) * 100.0, 2) if target > 0 else 0.0
            heatmap["cells"][key] = {
                "label": f"{att}%",
                "att": att,
                "tone": _att_tone(att),
            }
    return heatmap


@csrf_exempt
def furnace_cycle_data(request):
    """JSON: cycle time analysis from heat_treatment."""
    plant_code = get_plant_code(request)
    if not plant_code:
        return JsonResponse({"error": "Invalid plant code"}, status=400)

    try:
        db = get_db_connection_machine(plant_code)
        if "heat_treatment" not in set(db.list_collection_names()):
            return JsonResponse(
                {"error": "heat_treatment collection missing"}, status=404
            )
        collection = db["heat_treatment"]
        plant_machines = get_plant_sqf_labels(plant_code)

        payload = _parse_payload(request)
        month_key = (payload.get("month") or "").strip() or _current_month_key_ist()
        machine_filter = _normalize_machine(payload.get("machine") or "ALL")
        start_dt, end_dt = _month_bounds(month_key)
        if not start_dt or not end_dt:
            return JsonResponse({"error": "Invalid month"}, status=400)

        raw_targets = payload.get("targets") or {}
        targets = {}
        for mach, val in raw_targets.items():
            try:
                targets[_normalize_machine(mach)] = max(1.0, float(val))
            except (TypeError, ValueError):
                targets[_normalize_machine(mach)] = DEFAULT_TARGET_MIN

        docs = _fetch_month_docs(collection, start_dt, end_dt, machine_filter)
        machines_seen = sorted(
            {
                _normalize_machine(d.get("scanned_machine"))
                for d in docs
                if _normalize_machine(d.get("scanned_machine"))
            }
            & set(plant_machines)
        )

        for mach in plant_machines:
            targets.setdefault(mach, DEFAULT_TARGET_MIN)

        day_machine, total_minutes, total_cycles = _aggregate_cycles(docs, targets)

        if machine_filter == "ALL":
            machines = [m for m in plant_machines if m in machines_seen] or list(
                plant_machines
            )
        elif machine_filter in plant_machines:
            machines = [machine_filter]
        else:
            machines = []

        dates = _active_date_span(day_machine, start_dt)
        rows = _build_detail_rows(dates, machines, day_machine)
        daily, scale_max = _build_daily_trend(dates, day_machine, machines)
        heatmap = _build_heatmap(dates, machines, day_machine)
        all_machines = _list_all_machines(plant_code, machines)

        avg_cycle = round(total_minutes / total_cycles, 2) if total_cycles else 0.0

        return JsonResponse(
            {
                "month": month_key,
                "summary": {
                    "total_cycles": total_cycles,
                    "total_minutes": round(total_minutes, 2),
                    "avg_cycle_min": avg_cycle,
                },
                "scale_max": round(scale_max, 2),
                "daily": daily,
                "heatmap": heatmap,
                "rows": rows,
                "machines": all_machines,
                "targets": {
                    m: targets.get(m, DEFAULT_TARGET_MIN) for m in all_machines
                },
            }
        )
    except Exception as exc:  # pylint: disable=broad-except
        return JsonResponse({"error": str(exc)}, status=500)
