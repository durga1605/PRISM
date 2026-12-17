"""Heat treatment charge traceability report."""

import base64
import io
import logging
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from core.mongo_connection import get_db_connection_machine
from Furnace.views.history_card_template_data import HISTORY_CARD_TEMPLATE_PDF_B64

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))


def _safe_str(value: Any) -> str:
    """Convert value to string, return 'N/A' if missing."""
    if value is None or value == "":
        return "N/A"
    return str(value).strip()


def _format_history_card_number(value: Any) -> str:
    """Format numeric master values without trailing decimal zeroes."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value).strip()
    return str(int(number)) if number.is_integer() else f"{number:g}"


def _format_history_card_part_number(value: Any) -> str:
    """Remove display-only PART prefix from SAP part numbers."""
    return re.sub(r"^PART\s*-\s*", "", str(value).strip(), flags=re.IGNORECASE)


def _unique_history_card_work_orders(work_orders: List[Any]) -> List[str]:
    """Trim and deduplicate work orders, including concatenated duplicate values."""
    unique_work_orders = []
    seen_work_orders = set()
    for value in work_orders:
        work_order = str(value).strip()
        for size in range(6, len(work_order) // 2 + 1):
            if len(work_order) % size == 0:
                repeated_value = work_order[:size]
                if (
                    repeated_value.casefold() * (len(work_order) // size)
                    == work_order.casefold()
                ):
                    work_order = repeated_value
                    break
        work_order_key = work_order.casefold()
        if work_order and work_order_key not in seen_work_orders:
            seen_work_orders.add(work_order_key)
            unique_work_orders.append(work_order)
    return unique_work_orders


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


def _history_card_template() -> bytes:
    """Load bundled bytes for supplied two-page history-card PDF."""
    return base64.b64decode(HISTORY_CARD_TEMPLATE_PDF_B64)


def _draw_fitted_text(
    pdf_canvas,
    value: str,
    x: float,
    y: float,
    max_width: float,
    initial_font_size: float = 7,
    minimum_font_size: float = 4,
) -> None:
    """Fit one value within its PDF cell."""
    text = value.replace("\r", " ").replace("\n", " ")
    text = text.encode("cp1252", "replace").decode("cp1252")
    font_size = initial_font_size
    while (
        font_size > minimum_font_size
        and pdf_canvas.stringWidth(text, "Helvetica", font_size) > max_width
    ):
        font_size -= 0.5

    if pdf_canvas.stringWidth(text, "Helvetica", font_size) > max_width:
        while (
            text
            and pdf_canvas.stringWidth(text + "...", "Helvetica", font_size) > max_width
        ):
            text = text[:-1]
        text = f"{text}..." if text else ""

    if text:
        pdf_canvas.setFont("Helvetica", font_size)
        pdf_canvas.drawString(x, y, text)


def _draw_work_order_section(pdf_canvas, height: float, work_orders: List[str]) -> None:
    """Replace template's narrow header subdivisions with three WO columns."""
    x_positions = (151.68, 255.36, 343.92, 436.56)
    column_widths = tuple(
        x_positions[index + 1] - x_positions[index] for index in range(3)
    )
    left = x_positions[0]
    right = x_positions[-1]
    top = 61.92
    bottom = 136.92
    row_height = 15

    pdf_canvas.saveState()
    pdf_canvas.setFillColorRGB(1, 1, 1)
    pdf_canvas.rect(
        left,
        height - bottom,
        right - left,
        bottom - top,
        stroke=0,
        fill=1,
    )
    pdf_canvas.setStrokeColorRGB(0, 0, 0)
    pdf_canvas.setLineWidth(0.5)
    for row in range(6):
        y = height - (top + row * row_height)
        pdf_canvas.line(left, y, right, y)
    for x in x_positions:
        pdf_canvas.line(x, height - top, x, height - bottom)

    pdf_canvas.setFillColorRGB(0, 0, 0)
    if not work_orders:
        pdf_canvas.restoreState()
        return
    all_cells = [(row, column) for row in range(5) for column in range(3)]
    if len(work_orders) < 13:
        data_cells = all_cells[: len(work_orders)]
    elif len(work_orders) < 15:
        data_cells = all_cells[: len(work_orders) - 1] + [all_cells[-1]]
    else:
        data_cells = all_cells
    cell_count = len(data_cells)
    orders_per_cell, remainder = divmod(len(work_orders), cell_count)
    order_index = 0
    for index, (row, column) in enumerate(data_cells):
        cell_order_count = orders_per_cell + (1 if index < remainder else 0)
        cell_work_orders = work_orders[order_index : order_index + cell_order_count]
        order_index += cell_order_count
        if not cell_work_orders:
            continue

        cell_x = x_positions[column] + 3
        cell_y = height - 71.8 - row * row_height
        cell_text = " / ".join(cell_work_orders)
        font_size = min(
            6,
            (column_widths[column] - 6)
            / pdf_canvas.stringWidth(cell_text, "Helvetica", 1),
        )
        pdf_canvas.setFont("Helvetica", font_size)
        _draw_fitted_text(
            pdf_canvas,
            cell_text,
            cell_x,
            cell_y,
            column_widths[column] - 6,
            initial_font_size=font_size,
            minimum_font_size=font_size,
        )
    pdf_canvas.restoreState()


def _draw_history_card_page(pdf_page, values: Dict[str, Any], page_number: int) -> None:
    """Overlay charge details on the supplied history-card PDF."""
    width = float(pdf_page.mediabox.width)
    height = float(pdf_page.mediabox.height)
    overlay = io.BytesIO()
    pdf_canvas = canvas.Canvas(overlay, pagesize=(width, height))

    if page_number == 1:
        charge_no = values.get("charge_no", "")
        if charge_no:
            _draw_fitted_text(pdf_canvas, charge_no, 70, height - 61.71, width - 95)
    else:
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
                if field == "product_no":
                    value = _format_history_card_part_number(value)
                _draw_fitted_text(pdf_canvas, value, x, height - top, max_width)

        jigging_part_no = values.get("product_no")
        if jigging_part_no:
            _draw_fitted_text(
                pdf_canvas,
                _format_history_card_part_number(jigging_part_no),
                154,
                height - 161.91,
                33,
            )
        jigging_rod_size = values.get("jigging_rod_size")
        if jigging_rod_size not in (None, ""):
            _draw_fitted_text(
                pdf_canvas, str(jigging_rod_size), 154, height - 176.92, 33
            )
        component_fields = (
            ("product_no", 414, 158.91, 23),
            ("total_qty", 500, 158.91, 75),
            ("part_weight", 414, 173.91, 23),
            ("total_load_weight", 500, 188.91, 75),
        )
        for field, x, top, max_width in component_fields:
            value = values.get(field)
            if value not in (None, ""):
                if field == "product_no":
                    value = _format_history_card_part_number(value)
                _draw_fitted_text(pdf_canvas, str(value), x, height - top, max_width)

        _draw_work_order_section(pdf_canvas, height, values.get("work_orders", []))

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

    pdf_canvas.save()
    overlay.seek(0)
    pdf_page.merge_page(PdfReader(overlay).pages[0])


def _build_history_card_pdf(
    values: Dict[str, Any],
) -> bytes:
    """Fill charge details over the supplied history-card PDF."""
    template = PdfReader(io.BytesIO(_history_card_template()))
    if len(template.pages) != 2:
        raise ValueError("History card template must contain two pages.")

    pdf_values = {
        **values,
        "work_orders": _unique_history_card_work_orders(values.get("work_orders", [])),
    }

    writer = PdfWriter()
    output = io.BytesIO()
    for page_number, page in enumerate(template.pages):
        _draw_history_card_page(page, pdf_values, page_number)
        writer.add_page(page)
    writer.write(output)
    return output.getvalue()


def _history_card_values(
    charge_no: str, records: List[Dict[str, Any]]
) -> Dict[str, Any]:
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
    work_order_details = {}
    work_order_keys = {}

    def sap_part_no(sap_details: Any, work_order_no: str) -> str:
        if not isinstance(sap_details, dict):
            return ""
        sap_record = next(
            (
                value
                for key, value in sap_details.items()
                if str(key).strip().casefold() == work_order_no.casefold()
            ),
            None,
        )
        if isinstance(sap_record, list):
            sap_record = next(
                (value for value in sap_record if isinstance(value, dict)), {}
            )
        if not isinstance(sap_record, dict):
            sap_record = sap_details
        fields = {str(key).lower(): value for key, value in sap_record.items()}
        part_no = (
            fields.get("op_oldmaterial")
            or fields.get("part_no")
            or fields.get("material")
            or fields.get("op_material")
            or ""
        )
        return str(part_no).strip() if part_no else ""

    for item in records:
        work_orders = item.get("work_orders", [])
        if not isinstance(work_orders, list):
            continue
        for work_order in work_orders:
            if not isinstance(work_order, dict):
                continue
            work_order_no = work_order.get("workorder_no") or work_order.get(
                "work_order"
            )
            if not work_order_no:
                continue
            work_order_no = str(work_order_no).strip()
            if not work_order_no:
                continue
            part_no = work_order.get("part_no")
            if not part_no:
                part_no = work_order.get("op_oldmaterial")
            if not part_no:
                for charge_record in records:
                    part_no = sap_part_no(
                        charge_record.get("sap_details"), work_order_no
                    )
                    if part_no:
                        break
            part_no = str(part_no).strip() if part_no else ""
            work_order_key = work_order_no.casefold()
            existing_work_order = work_order_keys.get(work_order_key)
            if existing_work_order is None:
                work_order_keys[work_order_key] = work_order_no
                work_order_details[work_order_no] = part_no
            elif not work_order_details[existing_work_order] and part_no:
                work_order_details[existing_work_order] = part_no
    product_no = next(
        (item.get("part_no") for item in records if item.get("part_no")),
        None,
    )
    if not product_no:
        product_no = next(
            (part_no for part_no in work_order_details.values() if part_no), None
        )
    if not product_no:
        product_no = next(
            (item.get("product_no") for item in records if item.get("product_no")),
            None,
        )
    product_no = str(product_no).strip() if product_no else ""
    total_qty = record.get("total_qty")
    values = {
        "charge_no": charge_no,
        "date": start_time.strftime("%d-%m-%Y") if start_time else "",
        "total_qty": _safe_str(total_qty) if total_qty is not None else "",
        "shift": _safe_str(record.get("shift")) if record.get("shift") else "",
        "base_grid_no": (
            _safe_str(record.get("base_grid_no") or record.get("base_grid"))
            if record.get("base_grid_no") or record.get("base_grid")
            else ""
        ),
        "plc_no": _safe_str(record.get("plc_no")) if record.get("plc_no") else "",
        "scanned_machine": (
            _safe_str(furnace_record.get("scanned_machine"))
            if furnace_record.get("scanned_machine")
            else ""
        ),
        "work_orders": list(work_order_details),
        "product_no": product_no,
    }
    for field in ("product_name", "material_grade", "heat_code"):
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
    plant_code = (request.session.get("plant_code") or "").strip()
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    charge_filter = (request.GET.get("charge_no") or "").strip()
    if not charge_filter:
        return JsonResponse({"error": "Charge No is required."}, status=400)

    try:
        db = get_db_connection_machine(plant_code)
        collection = db["heat_treatment"]
        records = list(
            collection.find({"chargeno": charge_filter}).sort("start_time", 1)
        )
        if not records:
            return JsonResponse({"error": "Charge not found."}, status=404)

        values = _history_card_values(charge_filter, records)
        product_no = values.get("product_no")
        if product_no:
            part_master = db["heat_treatment_part_master"].find_one(
                {
                    "plant_code": plant_code,
                    "part_no": {
                        "$regex": f"^{re.escape(product_no)}$",
                        "$options": "i",
                    },
                },
                {
                    "_id": 0,
                    "part_name": 1,
                    "part_weight": 1,
                    "jigging_rod_size": 1,
                },
            )
            if part_master:
                for master_field in ("part_name", "part_weight", "jigging_rod_size"):
                    value = part_master.get(master_field)
                    if value not in (None, ""):
                        values[master_field] = (
                            _safe_str(value)
                            if master_field == "part_name"
                            else _format_history_card_number(value)
                        )
                if part_master.get("part_name"):
                    values["product_name"] = _safe_str(part_master["part_name"])
                if values.get("part_weight") and values.get("total_qty"):
                    try:
                        quantity = Decimal(
                            str(values["total_qty"]).replace(",", "").strip()
                        )
                        weight = Decimal(str(values["part_weight"]).strip())
                        values["total_load_weight"] = _format_history_card_number(
                            quantity * weight
                        )
                    except (InvalidOperation, ValueError):
                        logger.warning(
                            "Invalid quantity or part weight for charge %s",
                            charge_filter,
                        )
        pdf_data = _build_history_card_pdf(values)
        filename = f"history_card_{re.sub(r'[^A-Za-z0-9_-]+', '_', charge_filter)}.pdf"
        response = HttpResponse(pdf_data, content_type="application/pdf")
        disposition = "inline" if request.GET.get("print") == "1" else "attachment"
        response["Content-Disposition"] = f'{disposition}; filename="{filename}"'
        response["Cache-Control"] = "no-store"
        return response
    except Http404:
        raise
    except Exception:
        logger.exception(
            "Unable to generate history card PDF for charge %s", charge_filter
        )
        return JsonResponse({"error": "Unable to generate history cards."}, status=500)
