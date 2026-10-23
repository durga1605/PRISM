"""Package/module `core.views.asspack`."""

# pylint: disable=too-many-lines

import io
from datetime import datetime, time
from pathlib import Path

from bson import ObjectId
from django.contrib import messages
from django.core.paginator import Paginator
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST
from openpyxl import Workbook

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )
except ImportError:
    colors = None
    landscape = letter = getSampleStyleSheet = None
    Paragraph = SimpleDocTemplate = Spacer = Table = TableStyle = None
    ParagraphStyle = None
    ImageReader = None
    Image = None

from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability


def _json_safe_value(value):
    """Make MongoDB documents safe for json_script / JsonResponse."""
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json_safe_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe_value(v) for v in value]
    return value


def _json_safe_docs(docs):
    """Json Safe Docs."""
    return [_json_safe_value(doc) for doc in docs]


def _dedupe_subprocess_data(subprocess_data):
    """Remove duplicate description/work-order pairs within one record."""
    if not subprocess_data or not isinstance(subprocess_data, dict):
        return subprocess_data or {}

    seen = set()
    unique = {}
    for desc, wo in subprocess_data.items():
        key = (str(desc).strip(), str(wo).strip())
        if key in seen:
            continue
        seen.add(key)
        unique[desc] = wo
    return unique


def _dedupe_prepacking_documents(documents):
    """Keep the latest record per QR code and drop duplicate subprocess rows."""
    seen_qr = set()
    unique_docs = []
    for doc in documents:
        qr = str(doc.get("qr_code") or "").strip()
        if qr:
            if qr in seen_qr:
                continue
            seen_qr.add(qr)

        cleaned = dict(doc)
        cleaned["subprocess_data"] = _dedupe_subprocess_data(doc.get("subprocess_data"))
        unique_docs.append(cleaned)
    return unique_docs


def _packing_qr_key(value):
    """Return a hashable QR string from gen_label_qr or a scanned_codes entry."""
    if value is None:
        return None
    if isinstance(value, dict):
        for field in ("scanned_code", "qr", "code", "gen_label_qr", "barcode"):
            raw = value.get(field)
            if raw is not None:
                text = str(raw).strip()
                if text:
                    return text
        return None
    text = str(value).strip()
    return text or None


def _packing_iter_scanned_qrs(doc):
    """Packing Iter Scanned Qrs."""
    for entry in doc.get("scanned_codes") or []:
        key = _packing_qr_key(entry)
        if key:
            yield key


def _packing_doc_has_scanned_qr(doc, qr_search):
    """Packing Doc Has Scanned Qr."""
    needle = (qr_search or "").strip()
    if not needle:
        return False
    return needle in set(_packing_iter_scanned_qrs(doc))


def _packing_build_qr_maps(docs):
    """Packing Build Qr Maps."""
    qr_map = {}
    parent_map = {}
    for doc in docs:
        parent = _packing_qr_key(doc.get("gen_label_qr"))
        if not parent:
            continue
        qr_map[parent] = doc
        for code in _packing_iter_scanned_qrs(doc):
            parent_map[code] = parent
    return qr_map, parent_map


def _normalize_packing_doc_dates(docs):
    """Normalize Packing Doc Dates."""
    for doc in docs:
        dt = doc.get("created_date") or doc.get("submitted_at")
        if isinstance(dt, dict) and "$date" in dt:
            try:
                dt = datetime.fromisoformat(dt["$date"].replace("Z", "+00:00"))
            except (TypeError, ValueError):
                dt = None
        elif isinstance(dt, str):
            try:
                dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
            except ValueError:
                dt = None
        elif not isinstance(dt, datetime):
            dt = None
        if isinstance(dt, datetime) and dt.tzinfo is not None:
            dt = timezone.localtime(dt).replace(tzinfo=None)
        doc["created_date"] = dt


def _packing_created_dt(doc):
    """Packing Created Dt."""
    created = doc.get("created_date")
    if isinstance(created, datetime) and created.tzinfo is not None:
        return timezone.localtime(created).replace(tzinfo=None)
    return created


def _packing_doc_in_range(doc, start_dt, end_dt):
    """Packing Doc In Range."""
    created = _packing_created_dt(doc)
    if not created:
        return True
    if start_dt and created < start_dt:
        return False
    if end_dt and created > end_dt:
        return False
    return True


def _packing_is_label_qr(code):
    """Box/cover label QRs (LGB...) are not finished-good item scans."""
    key = _packing_qr_key(code)
    return bool(key and key.upper().startswith("LGB"))


def _packing_item_count_on_doc(doc):
    """Packing Item Count On Doc."""
    return sum(
        1 for raw in doc.get("scanned_codes") or [] if not _packing_is_label_qr(raw)
    )


def _packing_count_tree_items(doc, qr_map, visited):
    """Count item QRs on leaf nodes (matches packing report Items badges)."""
    parent = _packing_qr_key(doc.get("gen_label_qr"))
    if not parent or parent in visited:
        return 0
    visited.add(parent)

    child_docs = []
    for code in _packing_iter_scanned_qrs(doc):
        child = qr_map.get(code)
        if child and _packing_qr_key(child.get("gen_label_qr")) != parent:
            child_docs.append(child)

    if child_docs:
        return sum(
            _packing_count_tree_items(child, qr_map, visited) for child in child_docs
        )
    return _packing_item_count_on_doc(doc)


def count_packing_fg_items(raw_docs, start_dt=None, end_dt=None):
    """
    Total finished-good items packed in the date range — same as summing
    all \"Items: N\" badges on the packing report for that day.
    """
    _normalize_packing_doc_dates(raw_docs)
    docs = [doc for doc in raw_docs if doc.get("gen_label_qr")]
    qr_map, _parent_map = _packing_build_qr_maps(docs)
    all_gen = set(qr_map.keys())
    all_scanned = set()
    for doc in docs:
        all_scanned.update(_packing_iter_scanned_qrs(doc))
    root_qrs = all_gen - all_scanned

    total = 0
    for root_qr in root_qrs:
        root = qr_map.get(root_qr)
        if not root or not _packing_doc_in_range(root, start_dt, end_dt):
            continue
        total += _packing_count_tree_items(root, qr_map, set())
    return total


def assemblyreport_filter(request):
    """AJAX filter"""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["assembly_process"]

    operator_id = request.POST.get("operator_id", "").strip()
    machine_id = request.POST.get("machine_id", "").strip()
    work_order = request.POST.get("work_order", "").strip()
    shift = request.POST.get("shift", "").strip()
    startdate = request.POST.get("startdate", "").strip()
    enddate = request.POST.get("enddate", "").strip()

    query = {}

    if operator_id:
        query["operator_id"] = operator_id
    if machine_id:
        query["machine_id"] = machine_id
    if work_order:
        query["work_order"] = work_order
    if shift:
        query["shift"] = shift

    date_filter = {}

    if startdate:
        sd = datetime.strptime(startdate, "%Y-%m-%d")
        date_filter["$gte"] = sd.replace(hour=0, minute=0, second=0)

    if enddate:
        ed = datetime.strptime(enddate, "%Y-%m-%d")
        date_filter["$lte"] = ed.replace(hour=23, minute=59, second=59)

    if not date_filter and not any([operator_id, machine_id, work_order, shift]):
        today = datetime.now().date()
        date_filter = {
            "$gte": datetime.combine(today, time(0, 0, 0)),
            "$lte": datetime.combine(today, time(23, 59, 59)),
        }

    if date_filter:
        query["createddate"] = date_filter

    data = list(collection.find(query, {"_id": 0}))
    for r in data:
        if isinstance(r.get("createddate"), datetime):
            r["createddate"] = r["createddate"].strftime("%Y-%m-%d")

    return JsonResponse({"report_data": data})


def asspack(request):
    """
    Initial page load – shows TODAY data
    Combines:
      - assembly_process
      - pre_packing
    """

    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Session expired. Please login again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    today = datetime.now().date()
    start_dt = datetime.combine(today, time(0, 0, 0))
    end_dt = datetime.combine(today, time(23, 59, 59))

    # ---------------- Assembly collection ----------------
    assembly_collection = db["assembly_process"]
    assembly_query = {
        "createddate": {
            "$gte": start_dt,
            "$lte": end_dt,
        }
    }

    assembly_data = list(assembly_collection.find(assembly_query, {"_id": 0}))
    # print(assembly_data, "rrrrrrrrrrrrrrrrrrrrr")

    for row in assembly_data:
        if isinstance(row.get("createddate"), datetime):
            row["createddate"] = row["createddate"].strftime("%Y-%m-%d")

    # ---------------- Pre-packing collection ----------------
    prepacking_collection = db["pre_packing"]
    prepacking_query = {
        "submitted_at": {
            "$gte": start_dt,
            "$lte": end_dt,
        }
    }

    prepacking_data = list(
        prepacking_collection.find(prepacking_query, {"_id": 0}).sort(
            "submitted_at", -1
        )
    )

    for doc in prepacking_data:
        if isinstance(doc.get("submitted_at"), datetime):
            doc["submitted_at"] = doc["submitted_at"].strftime("%d-%m-%Y %H:%M")

    prepacking_data = _dedupe_prepacking_documents(prepacking_data)

    today_str = today.strftime("%Y-%m-%d")

    # ---------------- Render single template ----------------
    return render(
        request,
        "PackingAssemblyreport/askpack.html",
        {
            "assembly_data": _json_safe_docs(assembly_data),
            "prepacking_data": _json_safe_docs(prepacking_data),
            "filters": {
                "operator_id": "",
                "process_name": "",
                "start_date": today_str,
                "end_date": today_str,
                "qr_search": "",
            },
        },
    )


def _build_prepacking_date_filter(startdate, starttime, enddate, endtime):
    """
    Shared date-range parser for the prepacking filter / options views.

    Returns a Mongo query fragment for ``submitted_at`` (empty dict when no
    valid dates were supplied).
    """
    date_filter = {}
    try:
        start_dt = None
        end_dt = None

        if startdate:
            sd = datetime.strptime(startdate, "%Y-%m-%d").date()
            if starttime:
                st = datetime.strptime(starttime, "%H:%M").time()
            else:
                st = time(0, 0, 0)
            start_dt = datetime.combine(sd, st)

        if enddate:
            ed = datetime.strptime(enddate, "%Y-%m-%d").date()
            if endtime:
                et = datetime.strptime(endtime, "%H:%M").time()
            else:
                et = time(23, 59, 59)
            end_dt = datetime.combine(ed, et)

        if start_dt and end_dt:
            date_filter["$gte"] = start_dt
            date_filter["$lte"] = end_dt
        elif start_dt:
            date_filter["$gte"] = start_dt
        elif end_dt:
            date_filter["$lte"] = end_dt

    except ValueError:
        log_traceability(
            request=None,
            level=2,
            message="Invalid date/time format in filter",
        )

    return date_filter


def prepackingreport_filter(request):
    """
    AJAX POST filter
    """
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["pre_packing"]
    collection.create_index("submitted_at")

    operator_id = request.POST.get("operator_id", "").strip()
    machine_id = request.POST.get("machine_id", "").strip()
    part_qr = request.POST.get("part_qr", "").strip()
    process_name = request.POST.get("process_name", "").strip()
    startdate = request.POST.get("startdate", "").strip()
    starttime = request.POST.get("starttime", "").strip()
    enddate = request.POST.get("enddate", "").strip()
    endtime = request.POST.get("endtime", "").strip()

    query = {}

    if operator_id:
        query["operator_id"] = operator_id
    if machine_id:
        query["machine_id"] = machine_id
    if part_qr:
        query["qr_code"] = part_qr
    if process_name:
        query["process_name"] = process_name

    date_filter = _build_prepacking_date_filter(startdate, starttime, enddate, endtime)

    # ✅ Default → today
    if not date_filter and not any([operator_id, machine_id, part_qr, process_name]):
        today = datetime.now().date()
        date_filter = {
            "$gte": datetime.combine(today, time(0, 0, 0)),
            "$lte": datetime.combine(today, time(23, 59, 59)),
        }

    if date_filter:
        query["submitted_at"] = date_filter

    documents = list(collection.find(query, {"_id": 0}).sort("submitted_at", -1))

    for doc in documents:
        if isinstance(doc.get("submitted_at"), datetime):
            doc["submitted_at"] = doc["submitted_at"].strftime("%d-%m-%Y %H:%M")

    documents = _dedupe_prepacking_documents(documents)

    return JsonResponse({"documents": documents})


def prepackingreport_filter_options(request):
    """
    AJAX POST: distinct operator / machine / part-name values for the filter
    dropdowns, scoped to the selected date range (all-time when no dates are
    supplied). A single aggregation pass keeps it fast for month-wide ranges.
    """
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["pre_packing"]
    collection.create_index("submitted_at")

    date_filter = _build_prepacking_date_filter(
        request.POST.get("startdate", "").strip(),
        request.POST.get("starttime", "").strip(),
        request.POST.get("enddate", "").strip(),
        request.POST.get("endtime", "").strip(),
    )

    pipeline = [
        {"$match": {"submitted_at": date_filter}} if date_filter else {"$match": {}},
        {
            "$group": {
                "_id": None,
                "operators": {"$addToSet": "$operator_id"},
                "machines": {"$addToSet": "$machine_id"},
                "part_names": {"$addToSet": "$process_name"},
            }
        },
    ]

    result = next(iter(collection.aggregate(pipeline)), {})

    def _clean(values):
        return sorted(
            {
                str(v).strip()
                for v in (values or [])
                if v is not None and str(v).strip()
            }
        )

    return JsonResponse(
        {
            "operators": _clean(result.get("operators")),
            "machines": _clean(result.get("machines")),
            "part_names": _clean(result.get("part_names")),
        }
    )


def prepacking_report_pdf(request):
    """
    Generate a landscape PDF of the prepacking report (ReportLab).

    Parent columns (SL NO, DATE & TIME, OPERATOR, MACHINE, PART NAME,
    PART QR) are row-spanned per record so values are not repeated; only
    COMPONENT WO / DESCRIPTION keep one row per component record.
    """
    if colors is None:
        return JsonResponse({"error": "PDF library not installed"}, status=500)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return HttpResponse("Session expired", status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["pre_packing"]

    operator_id = request.GET.get("operator_id", "").strip()
    machine_id = request.GET.get("machine_id", "").strip()
    part_qr = request.GET.get("part_qr", "").strip()
    process_name = request.GET.get("process_name", "").strip()
    startdate = request.GET.get("startdate", "").strip()
    starttime = request.GET.get("starttime", "").strip()
    enddate = request.GET.get("enddate", "").strip()
    endtime = request.GET.get("endtime", "").strip()

    query = {}
    if operator_id:
        query["operator_id"] = operator_id
    if machine_id:
        query["machine_id"] = machine_id
    if part_qr:
        query["qr_code"] = part_qr
    if process_name:
        query["process_name"] = process_name

    date_filter = _build_prepacking_date_filter(startdate, starttime, enddate, endtime)

    # Default -> today (matches the UI behaviour)
    if not date_filter and not any([operator_id, machine_id, part_qr, process_name]):
        today = datetime.now().date()
        date_filter = {
            "$gte": datetime.combine(today, time(0, 0, 0)),
            "$lte": datetime.combine(today, time(23, 59, 59)),
        }

    if date_filter:
        query["submitted_at"] = date_filter

    documents = list(collection.find(query, {"_id": 0}).sort("submitted_at", -1))
    documents = _dedupe_prepacking_documents(documents)

    for doc in documents:
        if isinstance(doc.get("submitted_at"), datetime):
            doc["submitted_at"] = doc["submitted_at"].strftime("%d-%m-%d %H:%M")

    # --- Logo setup: load original dimensions via ImageReader for aspect-ratio ---
    lgb_path = (
        Path(__file__).resolve().parent.parent
        / "static"
        / "assets"
        / "images"
        / "LGB_Logo.png"
    )
    rolon_path = (
        Path(__file__).resolve().parent.parent
        / "static"
        / "assets"
        / "images"
        / "Rolon Logo.png"
    )

    logo_height = 20  # fixed height; width derived from aspect ratio

    lgb_img = None
    rolon_img = None
    if ImageReader is not None:
        if lgb_path.exists():
            lgb_img = ImageReader(str(lgb_path))
        if rolon_path.exists():
            rolon_img = ImageReader(str(rolon_path))

    # --- styles ---
    styles = getSampleStyleSheet()
    cell_style = ParagraphStyle(
        "PrepakingCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=10,
    )
    cell_style_bold = ParagraphStyle(
        "PrepakingCellBold",
        parent=cell_style,
        fontName="Helvetica-Bold",
    )

    # --- header (logos + title) drawn on EVERY page via canvas callback ---
    page_w = landscape(letter)[0]
    page_h = landscape(letter)[1]
    left_margin = 24
    right_margin = 24

    def draw_header(canvas_obj, doc_obj):
        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica-Bold", 14)
        canvas_obj.setFillColor(colors.HexColor("#27376f"))
        canvas_obj.drawCentredString(page_w / 2.0, page_h - 24, "PRE PACKING REPORT")
        y_logo = page_h - 36
        if lgb_img is not None:
            iw, ih = lgb_img.getSize()
            w = iw * logo_height / ih
            canvas_obj.drawImage(
                lgb_img,
                left_margin,
                y_logo,
                width=w,
                height=logo_height,
                preserveAspectRatio=True,
            )
        if rolon_img is not None:
            iw, ih = rolon_img.getSize()
            w = iw * logo_height / ih
            canvas_obj.drawImage(
                rolon_img,
                page_w - right_margin - w,
                y_logo,
                width=w,
                height=logo_height,
                preserveAspectRatio=True,
            )
        canvas_obj.setFont("Helvetica", 7)
        canvas_obj.setFillColor(colors.HexColor("#646464"))
        canvas_obj.drawCentredString(
            page_w / 2.0,
            page_h - 40,
            "Generated: " + timezone.localtime().strftime("%d/%m/%Y, %I:%M:%S %p"),
        )
        canvas_obj.setStrokeColor(colors.HexColor("#27376f"))
        canvas_obj.setLineWidth(0.5)
        canvas_obj.line(left_margin, page_h - 47, page_w - right_margin, page_h - 47)
        canvas_obj.setFont("Helvetica", 7)
        canvas_obj.drawRightString(
            page_w - right_margin,
            12,
            f"Page {canvas_obj.getPageNumber()}",
        )
        canvas_obj.restoreState()

    # --- build table data ---
    headers = [
        "SL NO",
        "DATE & TIME",
        "OPERATOR",
        "MACHINE",
        "PART NAME",
        "PART QR",
        "COMPONENT WO",
        "DESCRIPTION",
    ]

    table_data = [[Paragraph(h, cell_style_bold) for h in headers]]
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#911616")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#F4F8FC")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (-1, 0), "CENTER"),
        ("ALIGN", (0, 0), (5, -1), "CENTER"),
        ("ALIGN", (6, 1), (-1, -1), "LEFT"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        (
            "ROWBACKGROUNDS",
            (0, 1),
            (-1, -1),
            [colors.white, colors.HexColor("#F4F8FC")],
        ),
    ]

    parent_cols = range(0, 6)
    row_idx = 1  # row 0 is the header
    sl_no = 1

    for rec in documents:
        child_rows = list(
            _dedupe_subprocess_data(rec.get("subprocess_data") or {}).items()
        )
        if not child_rows:
            child_rows = [("", "")]
        child_count = len(child_rows)

        for ci, (desc, wo) in enumerate(child_rows):
            is_first = ci == 0
            table_data.append(
                [
                    Paragraph(str(sl_no) if is_first else "", cell_style),
                    Paragraph(
                        rec.get("submitted_at", "") if is_first else "",
                        cell_style,
                    ),
                    Paragraph(
                        rec.get("operator_id", "") if is_first else "",
                        cell_style,
                    ),
                    Paragraph(
                        rec.get("machine_id", "") if is_first else "",
                        cell_style,
                    ),
                    Paragraph(
                        rec.get("process_name", "") if is_first else "",
                        cell_style,
                    ),
                    Paragraph(
                        rec.get("qr_code", "") if is_first else "",
                        cell_style,
                    ),
                    Paragraph(wo or "", cell_style),
                    Paragraph(desc or "", cell_style),
                ]
            )

        # Row-span the parent columns across every child row of this group.
        for col in parent_cols:
            table_style.append(
                ("SPAN", (col, row_idx), (col, row_idx + child_count - 1))
            )
        row_idx += child_count
        sl_no += 1

    table = Table(
        table_data,
        repeatRows=1,
        colWidths=[36, 72, 60, 60, 84, 130, 100, 202],
        hAlign="LEFT",
    )
    table.setStyle(TableStyle(table_style))

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        title="Prepacking Report",
        leftMargin=left_margin,
        rightMargin=right_margin,
        topMargin=58,
        bottomMargin=24,
    )
    story = [table]
    doc.build(story, onFirstPage=draw_header, onLaterPages=draw_header)

    buffer.seek(0)
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = (
        "attachment; filename=PrePacking_Report_"
        + datetime.now().strftime("%Y%m%d_%H%M%S")
        + ".pdf"
    )
    return response


def packing_report_page(request):
    # --------------------------------------------------
    # Session check
    # --------------------------------------------------
    """Packing Report Page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Session expired. Please login again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    collection = db["Packing_Trace"]

    # --------------------------------------------------
    # Fetch raw data
    # --------------------------------------------------
    raw_docs = list(collection.find({}, {"_id": 0}))

    # --------------------------------------------------
    # Normalize datetime
    # --------------------------------------------------
    for doc in raw_docs:
        dt = doc.get("created_date") or doc.get("submitted_at")

        if isinstance(dt, dict) and "$date" in dt:
            try:
                doc["created_date"] = datetime.fromisoformat(
                    dt["$date"].replace("Z", "+00:00")
                )
            except Exception:
                doc["created_date"] = None

        elif isinstance(dt, str):
            try:
                doc["created_date"] = datetime.fromisoformat(dt)
            except Exception:
                doc["created_date"] = None

    # --------------------------------------------------
    # Read filters
    # --------------------------------------------------
    operator_id = request.POST.get("operator_id", "").strip()
    process_name = request.POST.get("process_name", "").strip()
    start_date = request.POST.get("start_date", "").strip()
    end_date = request.POST.get("end_date", "").strip()
    qr_search = request.POST.get("qr_search", "").strip()

    # --------------------------------------------------
    # Default date logic
    # --------------------------------------------------
    start_dt = None
    end_dt = None

    if request.method == "GET":
        today = timezone.localdate()
        start_dt = datetime.combine(today, datetime.min.time())
        end_dt = datetime.combine(today, datetime.max.time())
    else:
        if start_date:
            parsed = parse_date(start_date)
            if parsed:
                start_dt = datetime.combine(parsed, datetime.min.time())

        if end_date:
            parsed = parse_date(end_date)
            if parsed:
                end_dt = datetime.combine(parsed, datetime.max.time())

    # --------------------------------------------------
    # Base filter (WITHOUT QR)
    # --------------------------------------------------
    def base_match(doc):
        """Base Match."""
        if operator_id and operator_id not in str(doc.get("operator_id", "")):
            return False

        if (
            process_name
            and process_name.lower() not in str(doc.get("process_name", "")).lower()
        ):
            return False

        created = doc.get("created_date")
        if created:
            if start_dt and created < start_dt:
                return False
            if end_dt and created > end_dt:
                return False

        return True

    filtered_docs = [doc for doc in raw_docs if base_match(doc)]

    # --------------------------------------------------
    # Sort latest first
    # --------------------------------------------------
    filtered_docs.sort(
        key=lambda x: x.get("created_date") or datetime.min,
        reverse=True,
    )

    # --------------------------------------------------
    # Build QR maps
    # --------------------------------------------------
    qr_map, parent_map = _packing_build_qr_maps(filtered_docs)

    # --------------------------------------------------
    # QR SEARCH (BOX → ALL COVERS → ALL ITEMS)
    # --------------------------------------------------
    if qr_search:
        included_qrs = set()

        # Collect all descendants (Box → Cover → Item)
        def collect_descendants(qr):
            """Collect Descendants."""
            included_qrs.add(qr)
            doc = qr_map.get(qr)
            if not doc:
                return
            for child_qr in _packing_iter_scanned_qrs(doc):
                if child_qr not in included_qrs:
                    collect_descendants(child_qr)

        # Case 1: Box or Cover QR search
        if qr_search in qr_map:
            collect_descendants(qr_search)

            # Also include parents (for safety)
            current = parent_map.get(qr_search)
            while current:
                included_qrs.add(current)
                current = parent_map.get(current)

        # Case 2: Item QR search
        for doc in filtered_docs:
            if _packing_doc_has_scanned_qr(doc, qr_search):
                current = _packing_qr_key(doc.get("gen_label_qr"))
                while current:
                    included_qrs.add(current)
                    current = parent_map.get(current)

        # Reduce dataset
        filtered_docs = [
            doc
            for doc in filtered_docs
            if _packing_qr_key(doc.get("gen_label_qr")) in included_qrs
        ]

        qr_map, parent_map = _packing_build_qr_maps(filtered_docs)

    # --------------------------------------------------
    # Recursive tree builder
    # --------------------------------------------------
    def build_tree(doc):
        """Build Tree."""
        children = []
        for code in _packing_iter_scanned_qrs(doc):
            child = qr_map.get(code)
            if child:
                children.append(build_tree(child))

        children.sort(
            key=lambda d: d.get("created_date") or datetime.min,
            reverse=True,
        )

        doc["children"] = children
        return doc

    # --------------------------------------------------
    # Identify root QRs
    # --------------------------------------------------
    all_gen = set(qr_map.keys())
    all_scanned = set()
    for d in filtered_docs:
        all_scanned.update(_packing_iter_scanned_qrs(d))

    root_qrs = all_gen - all_scanned

    # --------------------------------------------------
    # Build nested structure
    # --------------------------------------------------
    nested_docs = [build_tree(qr_map[qr]) for qr in root_qrs]

    nested_docs.sort(
        key=lambda d: d.get("created_date") or datetime.min,
        reverse=True,
    )

    # --------------------------------------------------
    # Pagination
    # --------------------------------------------------
    page_number = request.GET.get("page", 1)
    paginator = Paginator(nested_docs, 10)
    page_obj = paginator.get_page(page_number)

    # --------------------------------------------------
    # Render
    # --------------------------------------------------
    return render(
        request,
        "PackingAssemblyreport/packing.html",
        {
            "nested_docs": page_obj.object_list,
            "filters": {
                "operator_id": operator_id,
                "process_name": process_name,
                "start_date": start_date,
                "end_date": end_date,
                "qr_search": qr_search,
            },
        },
    )


@require_POST
def packing_report_filter(request):
    """AJAX POST filter for packing report (returns JSON)."""
    try:

        plant_code = request.session.get("plant_code")
        if not plant_code:
            return JsonResponse({"error": "Session expired"}, status=401)

        db = get_db_connection_machine(plant_code)
        collection = db["Packing_Trace"]

        # Fetch raw data and normalize datetimes (same as page logic)
        raw_docs = list(collection.find({}, {"_id": 0}))

        for doc in raw_docs:
            dt = doc.get("created_date") or doc.get("submitted_at")

            if isinstance(dt, dict) and "$date" in dt:
                try:
                    dt = datetime.fromisoformat(dt["$date"].replace("Z", "+00:00"))
                except (TypeError, ValueError):
                    dt = None

            elif isinstance(dt, str):
                try:
                    dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
                except (TypeError, ValueError):
                    dt = None

            if isinstance(dt, datetime):
                if dt.tzinfo is not None:
                    dt = timezone.localtime(dt).replace(tzinfo=None)

            doc["created_date"] = dt

        operator_id = request.POST.get("operator_id", "").strip()
        process_name = request.POST.get("process_name", "").strip()
        start_date = request.POST.get("start_date", "").strip()
        end_date = request.POST.get("end_date", "").strip()
        qr_search = request.POST.get("qr_search", "").strip()

        # Parse dates
        start_dt = None
        end_dt = None

        if start_date:
            parsed = parse_date(start_date)
            if parsed:
                start_dt = datetime.combine(parsed, datetime.min.time())
        if end_date:
            parsed = parse_date(end_date)
            if parsed:
                end_dt = datetime.combine(parsed, datetime.max.time())

        # Default to today's data when no filters are provided (matches page behavior)
        if (
            start_dt is None
            and end_dt is None
            and not any([operator_id, process_name, qr_search])
        ):
            today = timezone.localdate()
            start_dt = datetime.combine(today, datetime.min.time())
            end_dt = datetime.combine(today, datetime.max.time())

        # Base filter
        def base_match(doc):
            """Base Match."""
            if operator_id and operator_id not in str(doc.get("operator_id", "")):
                return False

            if (
                process_name
                and process_name.lower() not in str(doc.get("process_name", "")).lower()
            ):
                return False

            created = doc.get("created_date")
            if created:
                if start_dt and created < start_dt:
                    return False
                if end_dt and created > end_dt:
                    return False

            return True

        filtered_docs = [doc for doc in raw_docs if base_match(doc)]

        # Sort
        filtered_docs.sort(
            key=lambda x: x.get("created_date") or datetime.min, reverse=True
        )

        # Build QR maps
        qr_map, parent_map = _packing_build_qr_maps(filtered_docs)

        # QR search
        if qr_search:
            included_qrs = set()

            def collect_descendants(qr):
                """Collect Descendants."""
                included_qrs.add(qr)
                doc = qr_map.get(qr)
                if not doc:
                    return
                for child_qr in _packing_iter_scanned_qrs(doc):
                    if child_qr not in included_qrs:
                        collect_descendants(child_qr)

            if qr_search in qr_map:
                collect_descendants(qr_search)
                current = parent_map.get(qr_search)
                while current:
                    included_qrs.add(current)
                    current = parent_map.get(current)

            for doc in filtered_docs:
                if _packing_doc_has_scanned_qr(doc, qr_search):
                    current = _packing_qr_key(doc.get("gen_label_qr"))
                    while current:
                        included_qrs.add(current)
                        current = parent_map.get(current)

            filtered_docs = [
                doc
                for doc in filtered_docs
                if _packing_qr_key(doc.get("gen_label_qr")) in included_qrs
            ]
            qr_map, parent_map = _packing_build_qr_maps(filtered_docs)

        # Recursive build
        def build_tree(doc, visited=None):
            if visited is None:
                visited = set()

            current_qr = _packing_qr_key(doc.get("gen_label_qr"))

            if current_qr in visited:
                return {
                    "gen_label_qr": doc.get("gen_label_qr"),
                    "packing_type": doc.get("packing_type"),
                    "process_name": doc.get("process_name"),
                    "operator_id": doc.get("operator_id"),
                    "created_date": doc.get("created_date"),
                    "scanned_codes": doc.get("scanned_codes", []),
                    "children": [],
                }

            visited.add(current_qr)

            children = []

            for code in _packing_iter_scanned_qrs(doc):
                child = qr_map.get(code)

                if child:
                    children.append(build_tree(child, visited.copy()))

            children.sort(
                key=lambda d: d.get("created_date") or datetime.min, reverse=True
            )

            return {
                "gen_label_qr": doc.get("gen_label_qr"),
                "packing_type": doc.get("packing_type"),
                "process_name": doc.get("process_name"),
                "operator_id": doc.get("operator_id"),
                "created_date": doc.get("created_date"),
                "scanned_codes": doc.get("scanned_codes", []),
                "children": children,
            }

        all_gen = set(qr_map.keys())
        all_scanned = set()
        for d in filtered_docs:
            all_scanned.update(_packing_iter_scanned_qrs(d))

        root_qrs = all_gen - all_scanned
        nested_docs = [build_tree(qr_map[qr]) for qr in root_qrs]

        nested_docs.sort(
            key=lambda d: d.get("created_date") or datetime.min, reverse=True
        )

        # Convert datetimes to strings
        def format_node(node):
            """Format Node."""
            out = {
                "gen_label_qr": node.get("gen_label_qr"),
                "packing_type": node.get("packing_type"),
                "process_name": node.get("process_name"),
                "operator_id": node.get("operator_id"),
                "created_date": (
                    node.get("created_date").strftime("%d-%m-%Y %H:%M")
                    if node.get("created_date")
                    else ""
                ),
                "scanned_codes": node.get("scanned_codes", []),
                "children": [format_node(c) for c in node.get("children", [])],
            }
            return out

        formatted = [format_node(n) for n in nested_docs]

        return JsonResponse({"nested_docs": _json_safe_docs(formatted)})
    except Exception as e:

        print("PACKING REPORT FILTER ERROR:")
        log_traceability(
            request=request,
            level=3,
            message=f"Error in packing_report_filter: {str(e)}",
        )
        return JsonResponse(
            {
                "error": str(e),
                log_traceability.__name__: "Error in packing_report_filter",
            },
            status=500,
        )


def packing_report_excel(request):  # pylint: disable=too-many-statements
    """Excel download for packing report."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return HttpResponse("Session expired", status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["Packing_Trace"]

    # 1. Fetch raw data and normalize datetimes
    raw_docs = list(collection.find({}, {"_id": 0}))
    for doc in raw_docs:
        dt = doc.get("created_date") or doc.get("submitted_at")
        if isinstance(dt, dict) and "$date" in dt:
            try:
                doc["created_date"] = datetime.fromisoformat(
                    dt["$date"].replace("Z", "+00:00")
                )
            except Exception:
                doc["created_date"] = None
        elif isinstance(dt, str):
            try:
                doc["created_date"] = datetime.fromisoformat(dt)
            except Exception:
                doc["created_date"] = None

    # 2. Get filters from GET params
    operator_id = request.GET.get("operator_id", "").strip()
    process_name = request.GET.get("process_name", "").strip()
    start_date = request.GET.get("start_date", "").strip()
    end_date = request.GET.get("end_date", "").strip()
    qr_search = request.GET.get("qr_search", "").strip()

    start_dt = None
    end_dt = None
    if start_date:
        parsed = parse_date(start_date)
        if parsed:
            start_dt = datetime.combine(parsed, datetime.min.time())
    if end_date:
        parsed = parse_date(end_date)
        if parsed:
            end_dt = datetime.combine(parsed, datetime.max.time())

    # 3. Base filter
    def base_match(doc):
        if operator_id and operator_id not in str(doc.get("operator_id", "")):
            return False
        if (
            process_name
            and process_name.lower() not in str(doc.get("process_name", "")).lower()
        ):
            return False
        created = doc.get("created_date")
        if created:
            if start_dt and created < start_dt:
                return False
            if end_dt and created > end_dt:
                return False
        return True

    filtered_docs = [doc for doc in raw_docs if base_match(doc)]
    filtered_docs.sort(
        key=lambda x: x.get("created_date") or datetime.min, reverse=True
    )

    # 4. Build QR maps
    qr_map, parent_map = _packing_build_qr_maps(filtered_docs)

    # 5. QR search
    if qr_search:
        included_qrs = set()

        def collect_descendants(qr):
            included_qrs.add(qr)
            doc = qr_map.get(qr)
            if not doc:
                return
            for child_qr in _packing_iter_scanned_qrs(doc):
                if child_qr not in included_qrs:
                    collect_descendants(child_qr)

        if qr_search in qr_map:
            collect_descendants(qr_search)
            current = parent_map.get(qr_search)
            while current:
                included_qrs.add(current)
                current = parent_map.get(current)
        for doc in filtered_docs:
            if _packing_doc_has_scanned_qr(doc, qr_search):
                current = _packing_qr_key(doc.get("gen_label_qr"))
                while current:
                    included_qrs.add(current)
                    current = parent_map.get(current)
        filtered_docs = [
            doc
            for doc in filtered_docs
            if _packing_qr_key(doc.get("gen_label_qr")) in included_qrs
        ]
        qr_map, parent_map = _packing_build_qr_maps(filtered_docs)

    # 6. Recursive tree builder
    def build_tree(doc):
        children = []
        for code in _packing_iter_scanned_qrs(doc):
            child = qr_map.get(code)
            if child:
                children.append(build_tree(child))
        children.sort(key=lambda d: d.get("created_date") or datetime.min, reverse=True)
        doc["children"] = children
        return doc

    all_gen = set(qr_map.keys())
    all_scanned = set()
    for d in filtered_docs:
        all_scanned.update(_packing_iter_scanned_qrs(d))
    root_qrs = all_gen - all_scanned
    nested_docs = [build_tree(qr_map[qr]) for qr in root_qrs]
    nested_docs.sort(key=lambda d: d.get("created_date") or datetime.min, reverse=True)

    # 7. Excel Generation
    wb = Workbook()
    ws = wb.active
    ws.title = "Packing Report"
    headers = [
        "Level",
        "Label/QR",
        "Type",
        "Operator",
        "Process",
        "Date",
        "Item QR",
        "Weight",
    ]
    ws.append(headers)

    def flatten_tree(node, rows):
        # Add container row
        rows.append(
            {
                "Level": node.get("packing_type"),
                "Label/QR": node.get("gen_label_qr"),
                "Type": node.get("packing_type"),
                "Operator": node.get("operator_id"),
                "Process": node.get("process_name"),
                "Date": (
                    node.get("created_date").strftime("%d-%m-%Y %H:%M")
                    if isinstance(node.get("created_date"), datetime)
                    else node.get("created_date")
                ),
                "Item QR": "",
                "Weight": "",
            }
        )

        child_qrs = set()
        for child in node.get("children", []):
            child_qrs.add(child.get("gen_label_qr"))

        for child in node.get("children", []):
            flatten_tree(child, rows)

        for entry in node.get("scanned_codes", []):
            item_qr = ""
            item_weight = ""
            if isinstance(entry, dict):
                item_qr = (
                    entry.get("scanned_code") or entry.get("qr") or entry.get("code")
                )
                item_weight = entry.get("weight", "")
            else:
                item_qr = entry

            if item_qr and item_qr not in child_qrs:
                rows.append(
                    {
                        "Level": "Item",
                        "Label/QR": "",
                        "Type": "",
                        "Operator": "",
                        "Process": "",
                        "Date": "",
                        "Item QR": item_qr,
                        "Weight": item_weight,
                    }
                )

    excel_rows = []
    for root in nested_docs:
        flatten_tree(root, excel_rows)

    for row_data in excel_rows:
        ws.append(
            [
                row_data["Level"],
                row_data["Label/QR"],
                row_data["Type"],
                row_data["Operator"],
                row_data["Process"],
                row_data["Date"],
                row_data["Item QR"],
                row_data["Weight"],
            ]
        )

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = (
        f'attachment; filename=Packing_Report_{datetime.now().strftime("%Y%m%d_%H%M%S")}.xlsx'
    )
    wb.save(response)
    return response
