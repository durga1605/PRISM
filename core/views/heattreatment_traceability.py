"""Heat treatment charge traceability report."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from django.http import Http404, JsonResponse
from django.shortcuts import render

from core.mongo_connection import get_db_connection_machine

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))


def _safe_str(value: Any) -> str:
    """Convert value to string, return 'N/A' if missing."""
    if value is None or value == "":
        return "N/A"
    return str(value).strip()


def _safe_datetime(value: Any) -> Optional[datetime]:
    """Parse datetime from MongoDB value, treating naive values as IST."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=IST)
        return value
    return None


def _format_display(value: Optional[datetime]) -> str:
    """Format datetime assumed to already be in IST."""
    if not value:
        return "N/A"
    try:
        return value.strftime("%d-%m-%Y %H:%M:%S")
    except Exception:
        return "N/A"


def _get_process_sequence(db) -> List[Dict[str, Any]]:
    """Fetch configured heat treatment process sequence from MongoDB."""
    try:
        sequence_collection = db["heat_treatment_process_sequence"]
        cursor = sequence_collection.find(
            {}, {"_id": 0, "process_name": 1, "sequence": 1}
        ).sort("sequence", 1)
        return list(cursor)
    except Exception:
        return []


def _get_default_process_sequence() -> List[Dict[str, Any]]:
    """Fallback default sequence if collection missing or empty."""
    return [
        {"process_name": "prewashing", "sequence": 1},
        {"process_name": "preheating", "sequence": 2},
        {"process_name": "heating", "sequence": 3},
        {"process_name": "quenching", "sequence": 4},
        {"process_name": "tempering", "sequence": 5},
    ]


def _extract_batch_nos(doc: Dict[str, Any]) -> List[str]:
    """Extract batch numbers from document safely."""
    batch_no_field = doc.get("batch_no", [])
    if not isinstance(batch_no_field, list):
        return []
    batches = []
    for item in batch_no_field:
        if isinstance(item, dict):
            val = item.get("batch_no")
            if val:
                batches.append(str(val).strip())
    return batches


def _extract_work_orders(doc: Dict[str, Any]) -> List[str]:
    """Extract work order numbers from document safely."""
    wo_field = doc.get("work_orders", [])
    if not isinstance(wo_field, list):
        return []
    wos = []
    for item in wo_field:
        if isinstance(item, dict):
            val = item.get("workorder_no") or item.get("work_order")
            if val:
                wos.append(str(val).strip())
    return wos


def _build_charge_traceability(charge_no: str, plant_code: str) -> Dict[str, Any]:
    """Build complete charge traceability data."""
    if not plant_code:
        raise Http404("Plant code required.")

    db = get_db_connection_machine(plant_code)
    collection = db["heat_treatment"]

    query = {"chargeno": charge_no}
    try:
        records = list(collection.find(query))
    except Exception as exc:
        logger.exception("Mongo query failed for charge %s", charge_no)
        raise Http404("Unable to load charge data.") from exc

    if not records:
        raise Http404("Charge not found.")

    process_sequence = _get_process_sequence(db)
    if not process_sequence:
        process_sequence = _get_default_process_sequence()

    seq_map = {
        str(p["process_name"]).strip().lower(): int(p["sequence"])
        for p in process_sequence
    }

    all_wos = []
    total_qty = None
    overall_status = "Incomplete"
    operator_id = "N/A"
    scanned_machine = "N/A"

    process_records = []
    for rec in records:
        process_name = _safe_str(rec.get("process_name"))
        start_time = _safe_datetime(rec.get("start_time"))
        end_time = _safe_datetime(rec.get("end_time"))
        status = _safe_str(rec.get("status"))
        batch_nos = _extract_batch_nos(rec)
        wos = _extract_work_orders(rec)
        operator_id = (
            _safe_str(rec.get("operator_id")) if operator_id == "N/A" else operator_id
        )
        scanned_machine = (
            _safe_str(rec.get("scanned_machine"))
            if scanned_machine == "N/A"
            else scanned_machine
        )
        all_wos.extend(wos)

        process_records.append(
            {
                "process_name": process_name,
                "start_time": start_time,
                "end_time": end_time,
                "batch_no": batch_nos[0] if batch_nos else "N/A",
                "all_batch_nos": batch_nos if batch_nos else ["N/A"],
                "scanned_machine": _safe_str(rec.get("scanned_machine")),
                "operator_id": _safe_str(rec.get("operator_id")),
                "status": status,
            }
        )

    unique_wos = list(dict.fromkeys(all_wos))
    work_order = unique_wos[0] if unique_wos else "N/A"
    multiple_wos = len(unique_wos) > 1

    total_qty_raw = records[0].get("total_qty")
    if total_qty_raw is not None:
        try:
            total_qty = int(float(str(total_qty_raw).strip()))
        except (TypeError, ValueError):
            total_qty = None

    statuses = [r["status"] for r in process_records if r["status"] != "N/A"]
    if statuses and all(s == "Completed" for s in statuses):
        overall_status = "Completed"

    process_records.sort(key=lambda r: seq_map.get(r["process_name"].lower(), 999))

    completed_count = sum(1 for r in process_records if r["status"] == "Completed")
    total_processes = len(process_records)

    missing_processes = []
    for p in process_sequence:
        name = str(p["process_name"]).strip()
        if not any(r["process_name"].lower() == name.lower() for r in process_records):
            missing_processes.append(name)

    processes = []
    for r in process_records:
        processes.append(
            {
                "sequence": seq_map.get(r["process_name"].lower(), 999),
                "process_name": r["process_name"],
                "start_time": _format_display(r["start_time"]),
                "end_time": _format_display(r["end_time"]),
                "batch_no": r["all_batch_nos"],
                "scanned_machine": r["scanned_machine"],
                "operator_id": r["operator_id"],
                "status": r["status"],
            }
        )

    return {
        "success": True,
        "charge_no": charge_no,
        "work_order": work_order,
        "multiple_work_orders": multiple_wos,
        "all_work_orders": unique_wos,
        "total_qty": total_qty if total_qty is not None else "N/A",
        "overall_status": overall_status,
        "completed_processes": completed_count,
        "total_processes": total_processes,
        "missing_processes": missing_processes,
        "processes": processes,
    }


def heat_treatment_traceability_page(request):
    """Render charge traceability search page."""
    plant_code = (request.session.get("plant_code") or "").strip()
    if not plant_code:
        return render(request, "Authpage/dbnotconnected.html")

    context = {
        "plant_code": plant_code,
    }
    return render(request, "Heattreatment/heattreatment_traceability.html", context)


def heat_treatment_traceability_data(request):
    """AJAX endpoint for charge traceability data."""
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    charge_no = (request.POST.get("charge_no") or "").strip()
    if not charge_no:
        return JsonResponse({"error": "Charge No is required."}, status=400)

    try:
        plant_code = (request.session.get("plant_code") or "").strip()
        data = _build_charge_traceability(charge_no, plant_code)
        return JsonResponse(data)
    except Http404:
        raise
    except Exception:
        logger.exception("Traceability error for charge %s", charge_no)
        return JsonResponse({"error": "Unable to load traceability data."}, status=500)
