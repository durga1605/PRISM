"""Heat treatment charge traceability report."""

import base64
import io
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.history_card_template_data import HISTORY_CARD_TEMPLATE_PDF_B64
from core.mongo_connection import get_db_connection_machine

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

try:
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
except ImportError:
    ImageReader = canvas = None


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


def _history_card_template() -> tuple[bytes, bytes, float, float]:
    """Load the embedded scanned history-card pages."""
    pdf_data = base64.b64decode(HISTORY_CARD_TEMPLATE_PDF_B64)
    images = []

    for match in re.finditer(rb"(\d+)\s+0\s+obj\s*(.*?)stream\r?\n", pdf_data, re.S):
        dictionary = match.group(2)
        if not re.search(rb"/Subtype\s*/Image", dictionary):
            continue
        length_ref = re.search(rb"/Length\s+(\d+)\s+0\s+R", dictionary)
        if not length_ref or not re.search(rb"/DCTDecode", dictionary):
            raise ValueError("History card image stream is not a supported JPEG.")
        length_object = re.search(
            rb"\b" + length_ref.group(1) + rb"\s+0\s+obj\s+(\d+)\s+endobj",
            pdf_data,
        )
        if not length_object:
            raise ValueError("History card image length is missing.")
        stream_start = match.end()
        stream_end = stream_start + int(length_object.group(1))
        images.append(pdf_data[stream_start:stream_end])

    page_boxes = [
        tuple(float(value) for value in match.groups())
        for match in re.finditer(
            rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]",
            pdf_data,
        )
    ]
    if len(images) != 2 or not page_boxes:
        raise ValueError("History card template must contain two scanned pages.")
    _, _, width, height = page_boxes[0]
    return images[0], images[1], width, height


def _draw_history_card_page(
    pdf_canvas,
    image_data: bytes,
    width: float,
    height: float,
    values: Dict[str, str],
    fill_fields: bool = False,
) -> None:
    """Draw a scanned template page and fill its known charge fields."""
    pdf_canvas.drawImage(
        ImageReader(io.BytesIO(image_data)), 0, 0, width=width, height=height
    )
    page_one_fields = (
        ("product_no", 184, 786, 80),
        ("product_name", 184, 770, 80),
        ("total_qty", 184, 754, 80),
        ("material_grade", 184, 740, 80),
        ("heat_code", 184, 725, 80),
        ("date", 495, 786, 80),
        ("shift", 518, 771, 57),
        ("charge_no", 495, 754, 80),
        ("scanned_machine", 495, 739, 80),
    )
    if fill_fields:
        for field, x, y, max_width in page_one_fields:
            value = values.get(field, "")
            if value:
                text = value.replace("\r", " ").replace("\n", " ")
                text = text.encode("cp1252", "replace").decode("cp1252")
                font_size = 7
                while (
                    font_size > 4
                    and pdf_canvas.stringWidth(text, "Helvetica", font_size) > max_width
                ):
                    font_size -= 0.5
                pdf_canvas.setFont("Helvetica", font_size)
                pdf_canvas.drawString(x, y, text)
    pdf_canvas.showPage()


def _build_history_card_pdf(
    values: Dict[str, str],
) -> bytes:
    """Fill charge details over the original scanned history-card pages."""
    page_one, page_two, width, height = _history_card_template()
    output = io.BytesIO()
    pdf_canvas = canvas.Canvas(output, pagesize=(width, height))
    _draw_history_card_page(
        pdf_canvas, page_one, width, height, values, fill_fields=True
    )
    _draw_history_card_page(pdf_canvas, page_two, width, height, values)
    pdf_canvas.save()
    return output.getvalue()


def _history_card_values(
    charge_no: str, records: List[Dict[str, Any]]
) -> Dict[str, str]:
    """Get charge fields present in heat-treatment records."""
    record = records[0]
    start_time = _safe_datetime(record.get("start_time"))
    values = {
        "charge_no": charge_no,
        "date": start_time.strftime("%d-%m-%Y") if start_time else "",
        "total_qty": (
            _safe_str(record.get("total_qty"))
            if record.get("total_qty") is not None
            else ""
        ),
        "scanned_machine": (
            _safe_str(record.get("scanned_machine"))
            if record.get("scanned_machine")
            else ""
        ),
        "shift": _safe_str(record.get("shift")) if record.get("shift") else "",
        "work_orders": ", ".join(
            dict.fromkeys(
                work_order
                for item in records
                for work_order in _extract_work_orders(item)
            )
        ),
    }
    for field in ("product_no", "product_name", "material_grade", "heat_code"):
        if record.get(field):
            values[field] = _safe_str(record[field])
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
    if canvas is None or ImageReader is None:
        logger.error("ReportLab is required to generate heat-treatment history cards")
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
