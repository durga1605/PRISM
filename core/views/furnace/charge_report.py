"""Furnace Charge Report — single charge detail page with trend reuse."""

import json
import traceback
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability

from .dashboard import (
    _classify_charge_doc,
    _display_dt,
    _enrich_batch_work_orders,
    _get_sqf_collection,
    _machine_display_label,
    _machine_tag_variants,
    _normalize_machine,
    _safe_datetime,
    _scan_machine_docs_in_range,
    _sqf_number_from_scanned_name,
    get_plant_code,
)
from .furnace_trend_dashboard import (
    FURNACE_CANONICAL_SUFFIX,
    _build_chart_grid,
    _build_trend_point_cache,
    _furnace_metric_tag_variants,
    _machine_topics,
    _normalize_machine_id,
)

IST = timezone(timedelta(hours=5, minutes=30))


def _resolve_plant(request):
    plant_code = (get_plant_code(request) or "").strip()
    if not plant_code:
        raise Http404("Plant code required.")
    return plant_code


def _charge_doc(db, charge_no: str, scanned_machine: str):
    q = {"chargeno": charge_no, "scanned_machine": scanned_machine}
    doc = db["heat_treatment"].find_one(q, {"_id": 0})
    if doc:
        return doc
    q = {
        "chargeno": charge_no,
        "scanned_machine": {"$regex": f"^{scanned_machine}$", "$options": "i"},
    }
    doc = db["heat_treatment"].find_one(q, {"_id": 0})
    if doc:
        return doc
    q = {
        "chargeno": {"$regex": f"^{charge_no}$", "$options": "i"},
        "scanned_machine": {"$regex": f"^{scanned_machine}$", "$options": "i"},
    }
    return db["heat_treatment"].find_one(q, {"_id": 0})


def _duration_text(start_dt, end_dt):
    if not start_dt:
        return "-"
    if not end_dt:
        end_dt = datetime.now(IST)
    delta = end_dt - start_dt
    hours, rem = divmod(int(delta.total_seconds()), 3600)
    minutes = rem // 60
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _machine_id_from_scanned(scanned_machine: str) -> str:
    num = _sqf_number_from_scanned_name(scanned_machine)
    if num is not None:
        return f"SQF{num}"
    norm = _normalize_machine(scanned_machine)
    import re

    match = re.match(r"^SQF(\d+)$", norm)
    if match:
        return f"SQF{int(match.group(1))}"
    return norm


def _build_tag_lookup(machine_id: str) -> Dict[str, List[str]]:
    metric_variants = _furnace_metric_tag_variants(machine_id)
    auxiliary_tag_suffixes = {
        "AGIT_SPEED_PV": ["AGIT_SPEED_PV"],
        "AGIT_SPEED_SP": ["AGIT_SPEED_SP"],
        "Furnace_RPM": ["FURNACE_RPM", "Furnace_RPM"],
    }
    alarm_tags = ["Alarm1", "Alarm2", "Alarm3", "Alarm4"]

    tag_lookup: Dict[str, List[str]] = {}
    for metric_key, variants in metric_variants.items():
        suffix = FURNACE_CANONICAL_SUFFIX.get(metric_key)
        if suffix:
            tag_lookup[f"{machine_id}_{suffix}"] = variants
        elif metric_key == "oil_temp_pv":
            tag_lookup[f"{machine_id}_OIL_TEMP_L_PV"] = variants

    for suffix, variants in auxiliary_tag_suffixes.items():
        names = _machine_tag_variants(machine_id, variants)
        tag_lookup[f"{machine_id}_{suffix}"] = names

    for alarm in alarm_tags:
        tag_lookup[f"{machine_id}_{alarm}"] = [f"{machine_id}_{alarm}", alarm]

    return tag_lookup


def _build_trend_charts(
    machine_id: str,
    trend_docs: List[dict],
    range_start: Optional[datetime],
    range_end: Optional[datetime],
) -> tuple[List[dict], Dict[str, List[dict]]]:
    metric_variants = _furnace_metric_tag_variants(machine_id)
    machine_topics = _machine_topics(machine_id)
    tag_lookup = _build_tag_lookup(machine_id)

    tag_variant_lists = list(tag_lookup.values())
    for variants in metric_variants.values():
        tag_variant_lists.append(variants)
    for suffixes in [
        ["OIL_LEVEL_PV", "OIL_LEVEL"],
        ["GAS_PRESSURE_PV", "GAS_PRESSURE"],
        ["INTAKE_AIR_TEMP_PV"],
        ["STACK_TEMP_PV"],
        ["DIFF_PRESSURE_PV", "DIFFERENTIAL_PRESSURE_PV"],
        ["POWER_KW", "POWER_CONSUMPTION", "FURNACE_POWER_KW"],
    ]:
        tag_variant_lists.append(_machine_tag_variants(machine_id, suffixes))

    trend_cache = _build_trend_point_cache(
        trend_docs,
        tag_variant_lists,
        machine_id,
        machine_topics,
        range_start,
        range_end,
    )

    charts = _build_chart_grid(machine_id, trend_cache, metric_variants, {}, tag_lookup)
    return [c for c in charts if c and c.get("series")], trend_cache


def _display_tag_name(tag: str) -> str:
    for prefix in ("SQF1_", "SQF2_", "SQF3_", "SQF4_", "SQF5_", "SQF6_"):
        if tag.startswith(prefix):
            return tag[len(prefix) :]
    return tag


def _params_from_trend_cache(
    trend_cache: Dict[str, List[dict]], violated_kpis: List[str]
) -> List[dict]:
    params = []
    for tag, points in trend_cache.items():
        if not points:
            continue
        values = [p["y"] for p in points]
        params.append(
            {
                "name": _display_tag_name(tag),
                "min": round(min(values), 2),
                "max": round(max(values), 2),
                "actual": round(values[-1], 2),
                "status": "VIOLATION" if tag in violated_kpis else "OK",
            }
        )
    params.sort(key=lambda x: x["name"])
    return params


@require_GET
def charge_report(request, machine, charge_no):
    plant_code = _resolve_plant(request)
    try:
        db = get_db_connection_machine(plant_code)
        opc_collection = _get_sqf_collection(db, plant_code=plant_code)

        scanned_machine = _normalize_machine(machine)
        doc = _charge_doc(db, charge_no, scanned_machine)
        if not doc:
            raise Http404("Charge not found.")

        machine_id = _machine_id_from_scanned(scanned_machine)

        classification = _classify_charge_doc(
            doc,
            opc_collection,
            {"cp_threshold": 90, "window_minutes": 10, "default_sp": 90},
        )

        work_orders, batch_qty = _enrich_batch_work_orders(doc)

        start_dt = _safe_datetime(doc.get("start_time"))
        end_dt = (
            _safe_datetime(doc.get("end_time"))
            or _safe_datetime(doc.get("updatedat"))
            or (datetime.now(IST) if start_dt else None)
        )
        duration = _duration_text(start_dt, end_dt)

        trend_docs: List[dict] = []
        trend_charts: List[dict] = []
        trend_cache: Dict[str, List[dict]] = {}
        if start_dt and end_dt and opc_collection is not None:
            trend_docs = _scan_machine_docs_in_range(
                opc_collection,
                machine_id,
                start_dt,
                end_dt,
                limit=10000,
                max_time_ms=45000,
                plant_code=plant_code,
            )
            trend_charts, trend_cache = _build_trend_charts(
                machine_id, trend_docs, start_dt, end_dt
            )
        else:
            trend_charts, trend_cache = [], {}

        params = _params_from_trend_cache(
            trend_cache, classification.get("violated_kpis") or []
        )

        context = {
            "plant_code": plant_code,
            "charge_no": charge_no,
            "machine": scanned_machine,
            "machine_label": _machine_display_label(machine_id),
            "status": classification["status"],
            "start": _display_dt(start_dt),
            "end": _display_dt(end_dt),
            "duration": duration,
            "work_orders": work_orders,
            "batch_qty": batch_qty or "-",
            "violations": classification["violations"],
            "violated_kpis": classification.get("violated_kpis") or [],
            "why": classification["why"],
            "params": params,
            "trend_charts": trend_charts,
            "trend_charts_json": json.dumps(trend_charts),
            "start_date": start_dt.strftime("%Y-%m-%d") if start_dt else "",
            "end_date": end_dt.strftime("%Y-%m-%d") if end_dt else "",
            "start_time": start_dt.strftime("%H:%M") if start_dt else "08:00",
            "end_time": end_dt.strftime("%H:%M") if end_dt else "",
        }
        return render(request, "Furnace/charge_report.html", context)
    except Http404:
        raise
    except Exception as exc:
        log_traceability(
            request=request,
            message=f"charge_report failed: {traceback.format_exc()}",
            level=0,
            plant_code=plant_code,
        )
        raise Http404("Unable to load charge report.") from exc


@require_GET
def charge_report_data(request):
    plant_code = _resolve_plant(request)
    try:
        machine = (request.GET.get("machine") or "").strip()
        charge_no = (request.GET.get("charge_no") or "").strip()
        if not machine or not charge_no:
            return JsonResponse({"error": "machine and charge_no required"}, status=400)

        db = get_db_connection_machine(plant_code)
        opc_collection = _get_sqf_collection(db, plant_code=plant_code)

        scanned_machine = _normalize_machine(machine)
        doc = _charge_doc(db, charge_no, scanned_machine)
        if not doc:
            return JsonResponse({"error": "Charge not found"}, status=404)

        machine_id = _machine_id_from_scanned(scanned_machine)
        start_dt = _safe_datetime(doc.get("start_time"))
        end_dt = (
            _safe_datetime(doc.get("end_time"))
            or _safe_datetime(doc.get("updatedat"))
            or (datetime.now(IST) if start_dt else None)
        )

        trend_docs = []
        if start_dt and end_dt and opc_collection is not None:
            trend_docs = _scan_machine_docs_in_range(
                opc_collection,
                machine_id,
                start_dt,
                end_dt,
                limit=10000,
                max_time_ms=45000,
                plant_code=plant_code,
            )

        charts, _ = _build_trend_charts(machine_id, trend_docs, start_dt, end_dt)

        payload = {
            "machine_id": machine_id,
            "charge_no": charge_no,
            "window": {
                "start": _display_dt(start_dt),
                "end": _display_dt(end_dt),
                "start_ms": int(start_dt.timestamp() * 1000) if start_dt else None,
                "end_ms": int(end_dt.timestamp() * 1000) if end_dt else None,
            },
            "charts": charts,
        }
        return JsonResponse(payload)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)
