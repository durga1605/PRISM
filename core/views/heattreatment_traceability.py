"""Heat treatment charge traceability report."""

import io
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

try:
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen import canvas
except ImportError:
    PdfReader = PdfWriter = canvas = None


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
        return value.astimezone(IST)
    return None


def _format_display(value: Optional[datetime]) -> str:
    """Format datetime assumed to already be in IST."""
    if not value:
        return "N/A"
    try:
        return value.strftime("%d-%m-%Y %H:%M:%S")
    except Exception:
        return "N/A"


def _history_card_template() -> bytes:
    """Load the supplied two-page, vector history-card template."""
    template_path = Path(settings.BASE_DIR) / "Process history card after.pdf"
    return template_path.read_bytes()


def _draw_fitted_text(
    pdf_canvas, value: str, x: float, y: float, max_width: float
) -> None:
    """Draw one field without letting long values cross its cell."""
    text = value.replace("\r", " ").replace("\n", " ")
    text = text.encode("cp1252", "replace").decode("cp1252")
    font_size = 7
    while (
        font_size > 4
        and pdf_canvas.stringWidth(text, "Helvetica", font_size) > max_width
    ):
        font_size -= 0.5

    if pdf_canvas.stringWidth(text, "Helvetica", font_size) > max_width:
        while text and pdf_canvas.stringWidth(
            text + "...", "Helvetica", font_size
        ) > max_width:
            text = text[:-1]
        text = f"{text}..." if text else ""

    if text:
        pdf_canvas.setFont("Helvetica", font_size)
        pdf_canvas.drawString(x, y, text)


def _draw_history_card_page(
    pdf_page, values: Dict[str, str], page_number: int
) -> None:
    """Overlay charge details on the supplied history-card page."""
    width = float(pdf_page.mediabox.width)
    height = float(pdf_page.mediabox.height)
    overlay = io.BytesIO()
    pdf_canvas = canvas.Canvas(overlay, pagesize=(width, height))
    if page_number == 1:
        charge_no = values.get("charge_no", "")
        if charge_no:
            _draw_fitted_text(
                pdf_canvas, charge_no, 70, height - 61.71, width - 95
            )
    else:
        _draw_history_card_first_page(pdf_canvas, values, height)

    pdf_canvas.save()
    overlay.seek(0)
    pdf_page.merge_page(PdfReader(overlay).pages[0])


def _draw_history_card_first_page(
    pdf_canvas, values: Dict[str, str], height: float
) -> None:
    """Fill metadata fields on first page of the history card."""
    top_fields = (
        ("product_no", 86, 71.8, 280),
        ("product_name", 86, 86.8, 280),
        ("total_qty", 86, 101.8, 280),
        ("material_grade", 86, 116.78, 280),
        ("heat_code", 86, 131.78, 280),
        ("date", 500, 71.8, 75),
        ("charge_no", 500, 101.8, 75),
        ("base_grid_no", 500, 131.78, 75),
        ("plc_no", 500, 147.28, 75),
    )
    for field, x, top, max_width in top_fields:
        value = values.get(field, "")
        if value:
            _draw_fitted_text(pdf_canvas, value, x, height - top, max_width)

    shift = values.get("shift", "").strip().upper()
    shift_positions = {
        "I": 512,
        "1": 512,
        "SHIFT 1": 512,
        "II": 535,
        "2": 535,
        "SHIFT 2": 535,
        "III": 562,
        "3": 562,
        "SHIFT 3": 562,
    }
    if shift in shift_positions:
        pdf_canvas.setLineWidth(0.6)
        pdf_canvas.circle(
            shift_positions[shift], height - 86.8 + 2.5, 5, stroke=1, fill=0
        )
    elif shift:
        _draw_fitted_text(pdf_canvas, shift, 500, height - 86.8, 75)

    furnace_no = values.get("scanned_machine", "")
    if furnace_no.upper().startswith("SQF-"):
        furnace_no = furnace_no[4:].strip()
    if furnace_no:
        _draw_fitted_text(pdf_canvas, furnace_no, 537, height - 116.78, 38)

def _build_history_card_pdf(
    values: Dict[str, str],
) -> bytes:
    """Fill charge details over the supplied two-page history-card form."""
    template = PdfReader(io.BytesIO(_history_card_template()))
    if len(template.pages) != 2:
        raise ValueError("History card template must contain two pages.")

    writer = PdfWriter()
    output = io.BytesIO()
    for page_number, page in enumerate(template.pages):
        _draw_history_card_page(page, values, page_number)
        writer.add_page(page)
    writer.write(output)
    return output.getvalue()


def _history_card_values(
    charge_no: str, records: List[Dict[str, Any]]
) -> Dict[str, str]:
    """Get charge fields present in heat-treatment records."""
    record = records[0]
    furnace_record = next(
        (
            item
            for item in records
            if str(item.get("process_name", "")).strip().lower()
            in {"heating", "heat treatment", "heat treatment process"}
        ),
        record,
    )
    start_time = _safe_datetime(record.get("start_time"))
    values = {
        "charge_no": charge_no,
        "date": start_time.strftime("%d-%m-%Y") if start_time else "",
        "total_qty": (
            _safe_str(record.get("total_qty"))
            if record.get("total_qty") is not None
            else ""
        ),
        "shift": _safe_str(record.get("shift")) if record.get("shift") else "",
        "base_grid_no": _safe_str(record.get("base_grid_no") or record.get("base_grid"))
        if record.get("base_grid_no") or record.get("base_grid")
        else "",
        "plc_no": _safe_str(record.get("plc_no")) if record.get("plc_no") else "",
        "scanned_machine": (
            _safe_str(furnace_record.get("scanned_machine"))
            if furnace_record.get("scanned_machine")
            else ""
        ),
        "work_orders": ", ".join(
            dict.fromkeys(
                work_order
                for item in records
                for work_order in _extract_work_orders(item)
            )
        ),
    }
    for field in ("product_no", "product_name", "material_grade", "heat_code"):
        value = next((item.get(field) for item in records if item.get(field)), None)
        if value:
            values[field] = _safe_str(value)
    return values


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


@require_GET
def heat_treatment_traceability_history_card(request):
    """Download or print the history card for one charge."""
    if PdfReader is None or PdfWriter is None or canvas is None:
        logger.error("PDF dependencies are required to generate heat-treatment history cards")
        return JsonResponse(
            {"error": "PDF generation is not available on this server."}, status=503
        )

    plant_code = (request.session.get("plant_code") or "").strip()
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    charge_filter = (request.GET.get("charge_no") or "").strip()
    if not charge_filter:
        return JsonResponse({"error": "Charge No is required."}, status=400)

    try:
        collection = get_db_connection_machine(plant_code)["heat_treatment"]
        records = list(
            collection.find({"chargeno": charge_filter}).sort("start_time", 1)
        )
        if not records:
            return JsonResponse({"error": "Charge not found."}, status=404)

        values = _history_card_values(charge_filter, records)
        pdf_data = _build_history_card_pdf(values)
        filename = f"history_card_{re.sub(r'[^A-Za-z0-9_-]+', '_', charge_filter)}.pdf"
        response = HttpResponse(pdf_data, content_type="application/pdf")
        disposition = "inline" if request.GET.get("print") == "1" else "attachment"
        response["Content-Disposition"] = f'{disposition}; filename="{filename}"'
        return response
    except Http404:
        raise
    except Exception:
        logger.exception(
            "Unable to generate history card PDF for charge %s", charge_filter
        )
        return JsonResponse({"error": "Unable to generate history cards."}, status=500)
