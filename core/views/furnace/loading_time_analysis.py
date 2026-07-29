"""Furnace loading time analysis from heat_treatment consecutive cycles."""

import calendar
import json
import re
from datetime import datetime, timedelta, timezone

from django.http import JsonResponse
from django.shortcuts import render

from core.mongo_connection import get_db_connection_machine

from .dashboard import get_plant_sqf_labels
from .utilization_calculator import label_to_machine_id, machine_id_to_label

IST = timezone(timedelta(hours=5, minutes=30))
MINUTES_PER_DAY = 1440.0
HEAT_RED_PCT = 5.0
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
    except Exception:
        return None, None


def _cycle_end_dt(doc):
    """end_time → updatedat → start+10min."""
    start_dt = _safe_datetime(doc.get("start_time"))
    end_dt = _safe_datetime(doc.get("end_time")) or _safe_datetime(doc.get("updatedat"))
    if start_dt and not end_dt:
        end_dt = start_dt + timedelta(minutes=10)
    if start_dt and end_dt and end_dt < start_dt:
        end_dt = start_dt
    return end_dt


def _to_ist_naive(value):
    dt = _safe_datetime(value)
    if not dt:
        return None
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(IST).replace(tzinfo=None)


def _date_label(dt):
    return dt.strftime("%b %d").replace(" 0", " ")


def _loading_pct(minutes):
    """Share of one calendar day (24h). Capped at 100%."""
    raw = (float(minutes) / MINUTES_PER_DAY) * 100.0
    return round(min(100.0, raw), 2)


def _heat_tone(pct):
    if pct is None:
        return "gray"
    if pct >= HEAT_RED_PCT:
        return "red"
    if pct > 0:
        return "green"
    return "gray"


def _trend_tone(minutes, scale_max):
    if minutes <= 0:
        return "gray"
    if scale_max > 0 and minutes >= (scale_max * 0.5):
        return "red"
    return "green"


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
        except Exception:
            return {}
    return request.GET.dict()


def loading_time_analysis(request):
    """Render loading time analysis page."""
    plant_code = get_plant_code(request)
    plant_machines = get_plant_sqf_labels(plant_code) if plant_code else ["SQF-01"]
    return render(
        request,
        "Furnace/loading_time_analysis.html",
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


def _fetch_prior_cycles(collection, machines, start_dt):
    prior_by_machine = {}
    for machine in machines:
        prior = collection.find_one(
            {
                "scanned_machine": _machine_regex(machine),
                "start_time": {"$lt": start_dt},
            },
            PROJECTION,
            sort=[("start_time", -1)],
            max_time_ms=8000,
        )
        if prior:
            prior_by_machine[machine] = prior
    return prior_by_machine


def _doc_to_cycle(doc, prior=False):
    machine = _normalize_machine(doc.get("scanned_machine"))
    start = _to_ist_naive(doc.get("start_time"))
    end = _to_ist_naive(_cycle_end_dt(doc))
    if not machine or not start:
        return None
    item = {
        "charge_no": (doc.get("chargeno") or "").strip(),
        "machine": machine,
        "start": start,
        "end": end or start,
    }
    if prior:
        item["prior"] = True
    return item


def _group_cycles_by_machine(docs, prior_by_machine):
    by_machine = {}
    for doc in docs:
        cycle = _doc_to_cycle(doc)
        if not cycle:
            continue
        by_machine.setdefault(cycle["machine"], []).append(cycle)

    for machine, prior in prior_by_machine.items():
        cycle = _doc_to_cycle(prior, prior=True)
        if not cycle:
            continue
        by_machine.setdefault(machine, []).insert(0, cycle)
    return by_machine


def _aggregate_day_machine(by_machine):
    """Build day→machine buckets + totals from consecutive cycle gaps."""
    day_machine = {}
    total_loading = 0.0
    month_cycle_count = 0

    for _machine, cycles in by_machine.items():
        cycles.sort(key=lambda c: c["start"])
        for idx, cycle in enumerate(cycles):
            if cycle.get("prior"):
                continue
            month_cycle_count += 1
            date_key = cycle["start"].strftime("%Y-%m-%d")
            bucket = day_machine.setdefault(date_key, {}).setdefault(
                cycle["machine"],
                {
                    "date": date_key,
                    "machine": cycle["machine"],
                    "cycles": 0,
                    "loading_min": 0.0,
                    "details": [],
                },
            )
            bucket["cycles"] += 1

            gap_min = 0.0
            prev_charge = ""
            if idx > 0:
                prev = cycles[idx - 1]
                gap_sec = (cycle["start"] - prev["end"]).total_seconds()
                gap_min = max(0.0, gap_sec / 60.0)
                prev_charge = prev.get("charge_no") or ""

            bucket["loading_min"] += gap_min
            total_loading += gap_min
            bucket["details"].append(
                {
                    "charge_no": cycle.get("charge_no") or "-",
                    "prev_charge_no": prev_charge or "-",
                    "start": cycle["start"].strftime("%d/%m/%Y, %H:%M:%S"),
                    "end": cycle["end"].strftime("%d/%m/%Y, %H:%M:%S"),
                    "gap_min": round(gap_min, 2),
                }
            )

    return day_machine, total_loading, month_cycle_count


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
            if not cell:
                continue
            loading_min = round(cell["loading_min"], 2)
            pct = _loading_pct(loading_min)
            rows.append(
                {
                    "date": datetime.strptime(date_key, "%Y-%m-%d").strftime(
                        "%d/%m/%Y"
                    ),
                    "date_key": date_key,
                    "machine": machine,
                    "cycles": cell["cycles"],
                    "loading_min": loading_min,
                    "loading_pct": pct,
                    "tone": _heat_tone(pct),
                    "details": cell["details"],
                }
            )
    return rows


def _build_daily_trend(dates, day_machine):
    daily = []
    for date_key in dates:
        vals = [
            round(cell["loading_min"], 2)
            for cell in day_machine.get(date_key, {}).values()
        ]
        avg = round(sum(vals) / len(vals), 2) if vals else 0.0
        daily.append(
            {
                "date_key": date_key,
                "label": _date_label(datetime.strptime(date_key, "%Y-%m-%d")),
                "loading_min": avg,
                "has_data": bool(vals),
            }
        )

    scale_max = max((d["loading_min"] for d in daily), default=0.0)
    for item in daily:
        width = 2
        if scale_max > 0 and item["loading_min"] > 0:
            width = max(2, min(99, round((item["loading_min"] / scale_max) * 100)))
        item["width_pct"] = width
        item["tone"] = _trend_tone(item["loading_min"], scale_max)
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
            if not cell:
                heatmap["cells"][key] = {
                    "label": "-",
                    "pct": None,
                    "tone": "gray",
                }
                continue
            pct = _loading_pct(cell["loading_min"])
            heatmap["cells"][key] = {
                "label": f"{pct}%",
                "pct": pct,
                "tone": _heat_tone(pct),
            }
    return heatmap


def _list_all_machines(plant_code, machines):
    """Plant machines only (not every historical distinct scanned_machine)."""
    plant = get_plant_sqf_labels(plant_code) if plant_code else []
    if not plant:
        plant = sorted(set(machines)) if machines else ["SQF-01"]
    return plant


def furnace_loading_data(request):
    """JSON: loading gaps from heat_treatment consecutive cycles."""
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

        docs = _fetch_month_docs(collection, start_dt, end_dt, machine_filter)
        machines_in_month = sorted(
            {
                _normalize_machine(d.get("scanned_machine"))
                for d in docs
                if _normalize_machine(d.get("scanned_machine"))
            }
            & set(plant_machines)
        )
        # Keep plant order for heatmap rows even when month has sparse data
        if machine_filter == "ALL":
            machines_in_month = [
                m for m in plant_machines if m in machines_in_month
            ] or [m for m in plant_machines]
        prior_by_machine = _fetch_prior_cycles(collection, machines_in_month, start_dt)
        by_machine = _group_cycles_by_machine(docs, prior_by_machine)
        day_machine, total_loading, month_cycle_count = _aggregate_day_machine(
            by_machine
        )

        machines = machines_in_month
        if machine_filter != "ALL" and machine_filter not in machines:
            machines = (
                [machine_filter]
                if machine_filter in plant_machines and month_cycle_count
                else []
            )

        dates = _active_date_span(day_machine, start_dt)
        rows = _build_detail_rows(dates, machines, day_machine)
        daily, scale_max = _build_daily_trend(dates, day_machine)
        heatmap = _build_heatmap(dates, machines, day_machine)
        all_machines = _list_all_machines(plant_code, machines)

        return JsonResponse(
            {
                "month": month_key,
                "summary": {
                    "total_cycles": month_cycle_count,
                    "total_loading_min": round(total_loading, 2),
                },
                "scale_max": round(scale_max, 2),
                "daily": daily,
                "heatmap": heatmap,
                "rows": rows,
                "machines": all_machines,
            }
        )
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)
