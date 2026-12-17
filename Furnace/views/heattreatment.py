"""Package/module `core.views.heattreatment`."""

import io
import json
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from django.contrib import messages
from django.contrib.staticfiles import finders
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, TableStyle

from core.utils import get_db_connection_machine


def add_heattreatment(request):
    """Add Heattreatment."""
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            heat_data = data.get("heat_data", [])

            plant_code = ""
            if not plant_code:
                plant_code = request.session.get("plant_code")

            if not plant_code:
                messages.error(
                    request, "Your session has expired. Please log in again."
                )
                return redirect("signin")

            db = get_db_connection_machine(plant_code)
            collection = db["PMS_heattreatment"]

            for process in heat_data:
                serial_no = process.get("serial_no")
                process_name = process.get("process_name")
                machines = process.get("machines", [])
                existing_process = collection.find_one(
                    {
                        "process_name": process_name,
                        "process_status": {"$in": ["enabled", "disabled"]},
                    },
                    {"process_status": 1},
                )
                process_status = (
                    existing_process.get("process_status", "disabled")
                    if existing_process
                    else "disabled"
                )

                record = {
                    "serial_no": serial_no,
                    "process_name": process_name,
                    "process_status": process_status,
                    "machines": machines,
                }

                collection.insert_one(record)

            return JsonResponse({"message": "Heat treatment data saved successfully!"})
        except Exception as e:
            print("Error:", e)
            return JsonResponse({"error": "Failed to save data"}, status=500)

    return JsonResponse({"error": "Method not allowed"}, status=405)


def heattreatment(request):
    """Heattreatment."""
    plant_code = request.session.get("plant_code")
    machine_names = []

    if plant_code:
        db = get_db_connection_machine(plant_code)
        machine_collection = db["PMS_machine_info"]
        machine_data = machine_collection.find({}, {"machine_name": 1, "_id": 0})
        machine_names = [m["machine_name"] for m in machine_data]

    return render(
        request, "Heattreatment/addheattreatment.html", {"machines": machine_names}
    )


def list_heattreatment(request):
    """Render the report view with saved heat treatment data"""
    plant_code = request.session.get("plant_code")
    processes_by_name = {}

    if plant_code:
        db = get_db_connection_machine(plant_code)
        collection = db["PMS_heattreatment"]
        records = collection.find({})
        for doc in records:
            process_name = doc.get("process_name", "")
            if process_name not in processes_by_name:
                processes_by_name[process_name] = {
                    "serial_no": doc.get("serial_no"),
                    "process_name": process_name,
                    "process_status": doc.get("process_status", "not set"),
                    "machines": [],
                }
            elif processes_by_name[process_name][
                "process_status"
            ] == "not set" and doc.get("process_status"):
                processes_by_name[process_name]["process_status"] = doc[
                    "process_status"
                ]
            processes_by_name[process_name]["machines"].extend(doc.get("machines", []))

    return render(
        request,
        "Heattreatment/heattreatmentlist.html",
        {"heat_data": list(processes_by_name.values())},
    )


@require_POST
def update_heattreatment_process_status(request):
    """Set a process-level enabled or disabled status."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    process_name = request.POST.get("process_name", "")
    process_status = request.POST.get("process_status")
    if not process_name.strip() or process_status not in {"enabled", "disabled"}:
        return JsonResponse({"error": "Invalid process name or status"}, status=400)

    db = get_db_connection_machine(plant_code)
    collection = db["PMS_heattreatment"]
    result = collection.update_many(
        {"process_name": process_name},
        {"$set": {"process_status": process_status}},
    )
    if not result.matched_count:
        return JsonResponse({"error": "Process not found"}, status=404)

    return JsonResponse(
        {
            "message": "Process status updated successfully",
            "process_status": process_status,
        }
    )


def _fmt_dt(value):
    """Format datetime as-is, no timezone conversion."""
    if not value:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return ""


def _text(value):
    """Return a clean scalar value without discarding numeric identifiers."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return ""
    return str(value).strip()


def _first_text(record, keys):
    """Return the first non-empty scalar field from a record."""
    for key in keys:
        value = _text(record.get(key))
        if value:
            return value
    return ""


def _extract_batch_nos(raw_batch_no):
    """Extract batch numbers from various possible formats."""
    if raw_batch_no is None:
        return []
    if isinstance(raw_batch_no, str):
        value = raw_batch_no.strip()
        return [value] if value else []
    if isinstance(raw_batch_no, (int, float)):
        value = _text(raw_batch_no)
        return [value] if value else []
    if isinstance(raw_batch_no, list):
        result = []
        for item in raw_batch_no:
            if isinstance(item, dict):
                value = (
                    item.get("batch_no")
                    or item.get("batch_number")
                    or item.get("batchno")
                    or item.get("batch")
                    or ""
                )
                if not value:
                    for k, v in item.items():
                        if "batch" in str(k).lower() and str(v).strip():
                            value = str(v).strip()
                            break
                if isinstance(value, (list, dict)):
                    value = ""
                value = str(value).strip()
                if value:
                    result.append(value)
            elif isinstance(item, (str, int, float)):
                value = _text(item)
                if value:
                    result.append(value)
        if not result:
            print("[heattreatment] empty batch_no extracted from:", raw_batch_no)
        return result
    if isinstance(raw_batch_no, dict):
        value = (
            raw_batch_no.get("batch_no")
            or raw_batch_no.get("batch_number")
            or raw_batch_no.get("batchno")
            or raw_batch_no.get("batch")
            or ""
        )
        if not value:
            for k, v in raw_batch_no.items():
                if "batch" in str(k).lower() and str(v).strip():
                    value = str(v).strip()
                    break
        if isinstance(value, (list, dict)):
            value = ""
        value = str(value).strip()
        return [value] if value else []
    return []


def _extract_work_order_nos(raw_work_orders):
    """Extract work-order numbers from the supported MongoDB shapes."""
    if isinstance(raw_work_orders, dict):
        raw_work_orders = [raw_work_orders]
    if isinstance(raw_work_orders, str):
        raw_work_orders = [raw_work_orders]
    if not isinstance(raw_work_orders, list):
        return []

    work_orders = []
    for item in raw_work_orders:
        if isinstance(item, dict):
            value = (
                item.get("workorder_no")
                or item.get("work_order_no")
                or item.get("work_order")
                or item.get("workorder")
                or ""
            )
        else:
            value = item
        value = _text(value)
        if value and value not in work_orders:
            work_orders.append(value)
    return work_orders


def _old_material_for_work_order(sap_details, work_order):
    """Read old material from keyed or flat SAP details without changing MongoDB."""
    if not isinstance(sap_details, dict) or not work_order:
        return ""

    candidates = [sap_details.get(work_order)]
    if not candidates[0]:
        candidates.extend(
            value
            for key, value in sap_details.items()
            if str(key).strip().lower() == work_order.strip().lower()
        )

    for candidate in candidates:
        if isinstance(candidate, list):
            candidate = candidate[0] if candidate else None
        if not isinstance(candidate, dict):
            continue
        old_material = (
            candidate.get("OP_OLDMATERIAL")
            or candidate.get("OP_OLDMaterial")
            or candidate.get("op_oldmaterial")
            or candidate.get("old_material")
            or ""
        )
        if old_material:
            return _text(old_material)

    if any(
        key in sap_details
        for key in (
            "OP_OLDMATERIAL",
            "OP_OLDMaterial",
            "op_oldmaterial",
            "old_material",
        )
    ):
        return _text(
            sap_details.get("OP_OLDMATERIAL")
            or sap_details.get("OP_OLDMaterial")
            or sap_details.get("op_oldmaterial")
            or sap_details.get("old_material")
        )
    return ""


def _group_records_by_charge(records):
    """Group heat treatment records by charge number."""
    groups = []
    records_by_charge = {}

    for rec in records:
        charge_no = _first_text(rec, ("chargeno", "charge_no", "chargeNumber"))
        if not charge_no:
            continue
        records_by_charge.setdefault(charge_no, []).append(rec)

    for charge_no, charge_records in records_by_charge.items():
        work_orders = []
        for r in charge_records:
            for wo_no in _extract_work_order_nos(r.get("work_orders")):
                if wo_no not in work_orders:
                    work_orders.append(wo_no)

        work_order_details = []
        for wo_no in work_orders:
            old_material = next(
                (
                    value
                    for r in charge_records
                    for value in [
                        _old_material_for_work_order(r.get("sap_details"), wo_no)
                    ]
                    if value
                ),
                "",
            )
            work_order_details.append(
                {
                    "wo_no": wo_no,
                    "old_material": old_material,
                }
            )

        processes = []
        for r in charge_records:
            raw_batch = r.get("batch_no")
            extracted = _extract_batch_nos(raw_batch)
            if not extracted:
                print(
                    "[heattreatment] charge=%s process=%s raw_batch_no=%s"
                    % (charge_no, r.get("process_name"), raw_batch)
                )
            processes.append(
                {
                    "process_name": _text(r.get("process_name")),
                    "start_time": _fmt_dt(r.get("start_time")),
                    "end_time": _fmt_dt(r.get("end_time")),
                    "batch_no": extracted,
                    "scanned_machine": _text(r.get("scanned_machine")),
                }
            )

        operator_id = next(
            (
                value
                for r in charge_records
                for value in [_first_text(r, ("operator_id", "operator"))]
                if value
            ),
            "",
        )
        groups.append(
            {
                "charge_no": charge_no,
                "operator_id": operator_id,
                "scanned_machine": _first_text(
                    charge_records[0], ("scanned_machine", "machine")
                ),
                "work_orders": [d["wo_no"] for d in work_order_details],
                "work_order_details": work_order_details,
                "processes": processes,
            }
        )

    return groups


def _build_report_query(post_data):
    """Build the shared Heat Treatment report MongoDB query."""
    query = {}
    operator_id = post_data.get("operator_id")
    scanned_machine = post_data.get("scanned_machine")
    chargeno = post_data.get("chargeno")
    batch_no = post_data.get("batch_no")
    process_name = post_data.get("process_name")
    work_order = post_data.get("work_order")
    start_date = post_data.get("start_date")
    end_date = post_data.get("end_date")

    if operator_id:
        query["operator_id"] = operator_id
    if scanned_machine:
        query["scanned_machine"] = scanned_machine
    if chargeno:
        query["chargeno"] = chargeno
    if process_name:
        query["process_name"] = process_name
    if batch_no:
        query["batch_no.batch_no"] = batch_no
    if work_order:
        query["work_orders.workorder_no"] = {
            "$regex": work_order,
            "$options": "i",
        }

    if not start_date and not end_date:
        today = datetime.now().date()
        query["start_time"] = {
            "$gte": datetime.combine(today, datetime.min.time()),
            "$lte": datetime.combine(today, datetime.max.time()),
        }
    elif start_date and end_date:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
        end_dt = datetime.strptime(end_date, "%Y-%m-%d").date()
        query["start_time"] = {
            "$gte": datetime.combine(start_dt, datetime.min.time()),
            "$lte": datetime.combine(end_dt, datetime.max.time()),
        }

    return query


def _get_report_groups(plant_code, post_data):
    """Fetch and group report records for the screen, JSON, and PDF."""
    db = get_db_connection_machine(plant_code)
    collection = db["heat_treatment"]
    records = list(collection.find(_build_report_query(post_data)))
    return _group_records_by_charge(records)


def heat_treatment_report(request):
    """Heat Treatment Report."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        raise ValueError("Plant code is required")

    db = get_db_connection_machine(plant_code)
    collection = db["heat_treatment"]

    records = list(collection.find(_build_report_query(request.POST)))
    for idx, rec in enumerate(records[:3], 1):
        print(
            "[heattreatment] record%s chargeno=%s batch_no=%s"
            % (idx, rec.get("chargeno"), rec.get("batch_no"))
        )
    grouped_records = _group_records_by_charge(records)
    if grouped_records:
        first_group = grouped_records[0]
        print(
            "[heattreatment] first_group charge_no=%s processes=%s"
            % (first_group.get("charge_no"), first_group.get("processes"))
        )
        for p_idx, proc in enumerate(first_group.get("processes", [])[:2], 1):
            print(
                "[heattreatment] first_group process%s process_name=%s batch_no=%s"
                % (p_idx, proc.get("process_name"), proc.get("batch_no"))
            )

    return render(
        request,
        "Heattreatment/heattreatmentreport.html",
        {
            "grouped_records": grouped_records,
            "filters": request.POST if request.method == "POST" else {},
        },
    )


@require_POST
def heat_treatment_report_filter(request):
    """Heat Treatment Report Filter."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["heat_treatment"]

    query = _build_report_query(request.POST)
    records = list(collection.find(query))
    print("[heattreatment] filter records count=%s query=%s" % (len(records), query))
    for idx, rec in enumerate(records[:3], 1):
        print(
            "[heattreatment] filter record%s chargeno=%s batch_no=%s"
            % (idx, rec.get("chargeno"), rec.get("batch_no"))
        )
    grouped_records = _group_records_by_charge(records)

    result = []
    for group in grouped_records:
        group_data = {
            "charge_no": group["charge_no"],
            "operator_id": group.get("operator_id", ""),
            "work_orders": group.get("work_orders", []),
            "work_order_details": group.get("work_order_details", []),
            "processes": [],
        }
        for proc in group.get("processes", []):
            group_data["processes"].append(
                {
                    "process_name": proc.get("process_name", ""),
                    "start_time": proc.get("start_time", ""),
                    "end_time": proc.get("end_time", ""),
                    "batch_no": proc.get("batch_no", []),
                    "scanned_machine": proc.get("scanned_machine", ""),
                }
            )
        result.append(group_data)

    return JsonResponse({"records": result})


@require_POST
def heat_treatment_report_pdf(request):
    """Download the filtered Heat Treatment report as a server-rendered PDF."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    groups = _get_report_groups(plant_code, request.POST)
    page_width, page_height = landscape(A4)
    margin = 12 * mm
    buffer = io.BytesIO()

    def draw_header(pdf_canvas):
        pdf_canvas.saveState()
        pdf_canvas.setFillColor(colors.HexColor("#20356f"))
        pdf_canvas.setFont("Helvetica-Bold", 14)
        pdf_canvas.drawCentredString(
            page_width / 2, page_height - 23 * mm, "HEAT TREATMENT REPORT"
        )

        image_dir = (
            Path(__file__).resolve().parents[1]
            / "core"
            / "static"
            / "assets"
            / "images"
        )
        logo_dir = finders.find("assets/images/LGB_Logo.png")
        rolon_logo_path = finders.find("assets/images/Rolon_Logo.png")

        if logo_dir:
            pdf_canvas.drawImage(
                ImageReader(logo_dir),
                margin,
                page_height - 30 * mm,
                width=28 * mm,
                height=18 * mm,
                preserveAspectRatio=True,
                mask="auto",
            )

        if rolon_logo_path:
            pdf_canvas.drawImage(
                ImageReader(rolon_logo_path),
                page_width - margin - 28 * mm,
                page_height - 30 * mm,
                width=28 * mm,
                height=18 * mm,
                preserveAspectRatio=True,
                mask="auto",
            )

        start_date = request.POST.get("start_date") or datetime.now().strftime(
            "%Y-%m-%d"
        )
        end_date = request.POST.get("end_date") or start_date
        process_count = sum(len(group.get("processes", [])) for group in groups)
        pdf_canvas.setFillColor(colors.HexColor("#495057"))
        pdf_canvas.setFont("Helvetica", 8)
        pdf_canvas.drawCentredString(
            page_width / 2,
            page_height - 31 * mm,
            f"Report period: {start_date} to {end_date} | Process records: {process_count}",
        )
        pdf_canvas.restoreState()

    pdf_canvas = canvas.Canvas(
        buffer,
        pagesize=landscape(A4),
        pageCompression=1,
    )
    pdf_canvas.setTitle("Heat Treatment Report")
    styles = getSampleStyleSheet()
    cell_style = ParagraphStyle(
        "HeatTreatmentCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7,
        leading=8,
        alignment=1,
        textColor=colors.HexColor("#212529"),
    )
    header_style = ParagraphStyle(
        "HeatTreatmentHeader",
        parent=cell_style,
        fontName="Helvetica-Bold",
        textColor=colors.white,
    )

    table_data = [
        [
            Paragraph("S.No", header_style),
            Paragraph("Charge No", header_style),
            Paragraph("Work Order", header_style),
            Paragraph("Operator ID", header_style),
            Paragraph("Batch No", header_style),
            Paragraph("Machine", header_style),
            Paragraph("Process Name", header_style),
            Paragraph("Start Time", header_style),
            Paragraph("End Time", header_style),
        ]
    ]
    row_spans = []
    serial = 0
    for group in groups:
        serial += 1
        processes = group.get("processes", [])
        start_row = len(table_data)
        work_orders = []
        for work_order in group.get("work_order_details", []):
            value = str(work_order.get("wo_no") or "")
            old_material = str(work_order.get("old_material") or "")
            if old_material:
                value += f" ({old_material})"
            work_orders.append(value)

        for process_index, process in enumerate(processes, start=1):
            work_order_text = "<br/>".join(
                escape(work_order) for work_order in work_orders
            )
            row = [
                str(serial) if process_index == 1 else f"{serial}.{process_index}",
                str(group.get("charge_no") or "") if process_index == 1 else "",
                work_order_text if process_index == 1 else "",
                str(group.get("operator_id") or "") if process_index == 1 else "",
                ", ".join(str(value) for value in (process.get("batch_no") or [])),
                str(process.get("scanned_machine") or ""),
                str(process.get("process_name") or ""),
                str(process.get("start_time") or ""),
                str(process.get("end_time") or ""),
            ]
            table_data.append(
                [
                    Paragraph(
                        value if column == 2 else escape(value),
                        cell_style,
                    )
                    for column, value in enumerate(row)
                ]
            )

        if len(processes) > 1:
            row_spans.extend(
                [
                    ("SPAN", (1, start_row), (1, start_row + len(processes) - 1)),
                    ("SPAN", (2, start_row), (2, start_row + len(processes) - 1)),
                    ("SPAN", (3, start_row), (3, start_row + len(processes) - 1)),
                ]
            )

    if len(table_data) == 1:
        table_data.append([""] * 9)

    available_width = page_width - (2 * margin)
    column_widths = [
        available_width * 0.04,
        available_width * 0.08,
        available_width * 0.21,
        available_width * 0.10,
        available_width * 0.14,
        available_width * 0.07,
        available_width * 0.11,
        available_width * 0.125,
        available_width * 0.125,
    ]
    table = Table(table_data, colWidths=column_widths, repeatRows=1)
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#20356f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b8bec5")),
        (
            "ROWBACKGROUNDS",
            (0, 1),
            (-1, -1),
            [colors.white, colors.HexColor("#f8f9fa")],
        ),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        *row_spans,
    ]
    table.setStyle(TableStyle(table_style))
    table_top = page_height - 38 * mm
    table_bottom = 10 * mm
    table_parts = table.split(
        available_width,
        table_top - table_bottom,
    )
    if not table_parts:
        table_parts = [table]

    for page_index, table_part in enumerate(table_parts):
        if page_index:
            pdf_canvas.showPage()
        draw_header(pdf_canvas)
        table_part.wrapOn(pdf_canvas, available_width, table_top - table_bottom)
        table_height = table_part._height
        table_part.drawOn(
            pdf_canvas,
            margin,
            table_top - table_height,
        )

    pdf_canvas.save()
    buffer.seek(0)

    filename = f"{datetime.now().strftime('%Y-%m-%d')}_HeatTreatment_Report.pdf"
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def heat_treatment_charge_nos(request):
    """Return unique charge numbers for SlimSelect dropdown, filtered by date range."""
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["heat_treatment"]

    start_date = request.GET.get("start_date")
    end_date = request.GET.get("end_date")

    query = {}

    if not start_date and not end_date:
        today = datetime.now().date()
        start_dt = datetime.combine(today, datetime.min.time())
        end_dt = datetime.combine(today, datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}
    elif start_date and end_date:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        start_dt = datetime.combine(start_dt.date(), datetime.min.time())
        end_dt = datetime.combine(end_dt.date(), datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}
    elif start_date:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        start_dt = datetime.combine(start_dt.date(), datetime.min.time())
        query["start_time"] = {"$gte": start_dt}
    elif end_date:
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        end_dt = datetime.combine(end_dt.date(), datetime.max.time())
        query["start_time"] = {"$lte": end_dt}

    try:
        charge_nos = collection.distinct("chargeno", query)
        charge_nos = [str(c).strip() for c in charge_nos if str(c).strip()]
        charge_nos.sort()
    except Exception:
        charge_nos = []

    return JsonResponse({"charge_nos": charge_nos})
