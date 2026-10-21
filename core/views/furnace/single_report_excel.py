"""Generate styled furnace single-report workbooks."""

import json
import math
import re
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_POST
from openpyxl import Workbook
from openpyxl.drawing.image import Image
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from core.views.mainviews import mongo_login_required

MAX_REQUEST_BYTES = 2 * 1024 * 1024
MAX_ROWS = 100000
MAX_COLUMNS = 100
HEADER_FILL = "C00000"


def _validate_rows(value, field, max_rows):
    if not isinstance(value, list) or len(value) > max_rows:
        raise ValueError(f"Invalid {field}.")
    for row in value:
        if not isinstance(row, list) or len(row) > MAX_COLUMNS:
            raise ValueError(f"Invalid {field}.")
        if any(
            not isinstance(cell, (str, int, float, bool, type(None)))
            or isinstance(cell, float)
            and not math.isfinite(cell)
            for cell in row
        ):
            raise ValueError(f"Invalid {field}.")
    return value


def _safe_filename(value):
    filename = Path(str(value or "furnace_single_report.xlsx")).name
    filename = re.sub(r"[^A-Za-z0-9_.-]", "_", filename)
    if not filename.lower().endswith(".xlsx"):
        filename += ".xlsx"
    return filename[:150]


def _add_logo(sheet, path, anchor, width=180):
    logo_path = settings.BASE_DIR / "core" / "static" / "assets" / "images" / path
    if not logo_path.is_file():
        raise FileNotFoundError(f"Report logo is missing: {logo_path.name}")
    image = Image(str(logo_path))
    image.height = width * image.height / image.width
    image.width = width
    sheet.add_image(image, anchor)


def build_single_report_workbook(payload):
    info_rows = _validate_rows(payload.get("info_rows"), "report info", 200)
    header = payload.get("header")
    if (
        not isinstance(header, list)
        or not header
        or len(header) > MAX_COLUMNS
        or any(not isinstance(value, str) for value in header)
    ):
        raise ValueError("Invalid column headers.")
    data_rows = _validate_rows(payload.get("data_rows"), "report data", MAX_ROWS)
    if any(len(row) != len(header) for row in data_rows):
        raise ValueError("Report data must match column headers.")

    header = ["FAN RPM" if value == "RPM" else value for value in header]
    workbook = Workbook()
    info_sheet = workbook.active
    info_sheet.title = "Report Info"
    info_sheet.sheet_view.showGridLines = False
    info_sheet.column_dimensions["A"].width = 24
    info_sheet.column_dimensions["B"].width = 32
    for column in "CDEFG":
        info_sheet.column_dimensions[column].width = 14
    info_sheet.column_dimensions["H"].width = 22
    info_sheet.row_dimensions[1].height = 48

    _add_logo(info_sheet, "LGB_Logo.png", "A1")
    _add_logo(info_sheet, "Rolon Logo.png", "G1")

    title = info_rows[0][0] if info_rows and info_rows[0] else "Furnace Single Report"
    info_sheet.merge_cells("A5:H5")
    title_cell = info_sheet["A5"]
    title_cell.value = title
    title_cell.fill = PatternFill("solid", fgColor=HEADER_FILL)
    title_cell.font = Font(color="FFFFFF", bold=True, size=14)
    title_cell.alignment = Alignment(vertical="center")
    info_sheet.row_dimensions[5].height = 26

    for row in info_rows[1:]:
        info_sheet.append(row)
    for row in info_sheet.iter_rows(min_row=6):
        if row[0].value is not None:
            row[0].font = Font(bold=True)

    data_sheet = workbook.create_sheet("30 Sec Telemetry")
    data_sheet.sheet_view.showGridLines = False
    data_sheet.append(header)
    for row in data_rows:
        data_sheet.append(row)

    for cell in data_sheet[1]:
        cell.fill = PatternFill("solid", fgColor=HEADER_FILL)
        cell.font = Font(color="FFFFFF", bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center")
    data_sheet.row_dimensions[1].height = 24
    data_sheet.freeze_panes = "A2"
    data_sheet.auto_filter.ref = data_sheet.dimensions
    data_sheet.column_dimensions["A"].width = 24
    data_sheet.column_dimensions["B"].width = 13
    data_sheet.column_dimensions["C"].width = 12
    for column_index in range(4, len(header) + 1):
        data_sheet.column_dimensions[get_column_letter(column_index)].width = 16

    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return output


@mongo_login_required
@require_POST
def single_report_excel(request):
    if request.content_type != "application/json":
        return JsonResponse(
            {"error": "Expected an Excel report JSON body."}, status=415
        )
    if len(request.body) > MAX_REQUEST_BYTES:
        return JsonResponse({"error": "Excel report is too large."}, status=413)
    try:
        payload = json.loads(request.body)
        if not isinstance(payload, dict):
            raise ValueError("Invalid Excel report.")
        workbook = build_single_report_workbook(payload)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except OSError:
        return JsonResponse(
            {"error": "Excel logo files could not be loaded."}, status=500
        )

    response = HttpResponse(
        workbook.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = (
        f'attachment; filename="{_safe_filename(payload.get("filename"))}"'
    )
    return response
