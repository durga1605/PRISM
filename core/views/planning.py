"""Package/module `core.views.planning`."""

# pylint: disable=too-many-lines

import calendar
import json
import os
import re
import traceback
from datetime import datetime
from pathlib import Path

import pandas as pd
from bson import ObjectId
from django.conf import settings
from django.contrib import messages
from django.core.files.storage import FileSystemStorage
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability

from ..components.excel_parser import parse_planning_file
from ..components.planning_parser import parse_machine_planning_file

MONTH_VARIANTS = {
    "JAN": ["JAN", "JANUARY"],
    "FEB": ["FEB", "FEBRUARY"],
    "MAR": ["MAR", "MARCH"],
    "APR": ["APR", "APRIL"],
    "MAY": ["MAY"],
    "JUN": ["JUN", "JUNE"],
    "JUL": ["JUL", "JULY"],
    "AUG": ["AUG", "AUGUST"],
    "SEP": ["SEP", "SEPTEMBER"],
    "OCT": ["OCT", "OCTOBER"],
    "NOV": ["NOV", "NOVEMBER"],
    "DEC": ["DEC", "DECEMBER"],
}


def _normalize_month_abbrev(value):
    """Normalize Month Abbrev."""
    month_abbrev = {
        "JANUARY": "JAN",
        "FEBRUARY": "FEB",
        "MARCH": "MAR",
        "APRIL": "APR",
        "MAY": "MAY",
        "JUNE": "JUN",
        "JULY": "JUL",
        "AUGUST": "AUG",
        "SEPTEMBER": "SEP",
        "OCTOBER": "OCT",
        "NOVEMBER": "NOV",
        "DECEMBER": "DEC",
    }
    value = str(value or "").strip().upper()
    return month_abbrev.get(value, value[:3] if len(value) > 3 else value)


def _find_existing_month_upload(planning_collection, month_abbrev, planning_year):
    """Find Existing Month Upload."""
    variants = MONTH_VARIANTS.get(month_abbrev, [month_abbrev])
    return planning_collection.find_one(
        {
            "$or": [{"planning_month": v} for v in variants],
            "planning_year": int(planning_year),
            "status": "processed",
        },
        sort=[("uploaded_at", -1)],
    )


def _is_admin_user(request):
    """Is Admin User."""
    return str(request.session.get("role_id", "")) == "2"


def _validate_machine_plan_required_columns(
    file_path, planning_month=None, planning_year=None
):  # pylint: disable=too-many-statements
    """Validate Machine Plan Required Columns."""
    required_text_fields = {
        "SLNo": ["slno", "sl.no", "sl no"],
        "Machine Number": ["machine number", "machine no", "machine"],
        "Planned Part Number": ["planned part number", "planned part no", "part no"],
        "Schedule Qty": ["schedule qty", "scheduled qty", "schedule"],
        "Output/day": ["output/day", "output / day", "output per day"],
        "PLAN": ["plan"],
        "Total Qty": ["total qty", "total"],
    }

    def normalize(value):
        """Normalize."""
        return re.sub(r"\s+", " ", str(value or "").strip().lower().replace("\n", " "))

    def normalize_key(value):
        """Normalize Key."""
        return re.sub(r"[^a-z0-9]", "", normalize(value))

    def has_variant(headers, variants):
        """Has Variant."""
        header_keys = [normalize_key(h) for h in headers]
        variant_keys = [normalize_key(v) for v in variants]
        for h in header_keys:
            for v in variant_keys:
                if not v:
                    continue
                if v == h or v in h or h in v:
                    return True
        return False

    def extract_day_numbers(headers):
        """Extract Day Numbers."""
        day_numbers = set()
        for h in headers:
            raw = normalize(h)
            key = normalize_key(h)
            # cases like 1, 01, 1.0
            if re.fullmatch(r"\d{1,2}", raw):
                day_numbers.add(int(raw))
                continue
            if re.fullmatch(r"\d{1,2}\.0", raw):
                day_numbers.add(int(float(raw)))
                continue
            if re.fullmatch(r"\d{1,2}", key):
                day_numbers.add(int(key))
                continue
        return day_numbers

    excel_file = pd.ExcelFile(file_path, engine="openpyxl")
    best_headers = []
    best_sheet = None
    best_row = 0
    best_score = -1

    for sheet in excel_file.sheet_names:
        df_raw = pd.read_excel(excel_file, sheet_name=sheet, header=None, nrows=20)
        if df_raw.empty:
            continue
        for row_idx in range(len(df_raw)):
            headers = [
                normalize(v) for v in df_raw.iloc[row_idx].tolist() if pd.notna(v)
            ]
            if not headers:
                continue
            score = 0
            for variants in required_text_fields.values():
                if has_variant(headers, variants):
                    score += 1
            day_numbers = extract_day_numbers(headers)
            day_hits = len([d for d in range(1, 32) if d in day_numbers])
            score += day_hits
            if score > best_score:
                best_score = score
                best_headers = headers
                best_sheet = sheet
                best_row = row_idx

    missing = []
    for display_name, variants in required_text_fields.items():
        if not has_variant(best_headers, variants):
            missing.append(display_name)

    best_day_numbers = extract_day_numbers(best_headers)

    # Determine number of days in the month
    num_days = 31
    if planning_month and planning_year:
        try:
            # planning_month is already normalized to 3-letter abbrev by caller or here
            # but _validate_machine_plan_required_columns might get raw month
            # Let's ensure we have month number
            m_map = {
                "JAN": 1,
                "FEB": 2,
                "MAR": 3,
                "APR": 4,
                "MAY": 5,
                "JUN": 6,
                "JUL": 7,
                "AUG": 8,
                "SEP": 9,
                "OCT": 10,
                "NOV": 11,
                "DEC": 12,
            }
            # If it's full name, we might need to normalize it first
            # But upload_planning_file calls it after normalization.
            # Let's be safe and handle it.
            m_str = str(planning_month).upper()
            if len(m_str) > 3:
                m_str = m_str[:3]

            m_num = m_map.get(m_str)
            if m_num:
                _, num_days = calendar.monthrange(int(planning_year), m_num)
        except Exception:
            num_days = 31

    for d in range(1, num_days + 1):
        if d not in best_day_numbers:
            missing.append(str(d))

    return missing, {
        "sheet": best_sheet,
        "header_row": best_row,
        "headers": best_headers,
    }


def _normalize_machine_code(value):
    """
    Normalize machine codes for robust matching:
    - uppercase
    - trim
    - remove all non-alphanumeric chars
    Example: 'KM-TU-12', 'km tu 12', 'KM_TU_12' => 'KMTU12'
    """
    text = str(value or "").strip().upper()
    return re.sub(r"[^A-Z0-9]", "", text)


def _machine_match_keys(value):
    """
    Build equivalent keys for machine matching.
    Supports data variations like with/without KM prefix.
    """
    base = _normalize_machine_code(value)
    keys = set()
    if not base:
        return keys
    keys.add(base)
    if base.startswith("KM") and len(base) > 4:
        keys.add(base[2:])
    return keys


def _is_row_planned_for_target(row, target_day, target_month_title):
    """Is Row Planned For Target."""
    date_values = row.get("Date_Values", {}) or {}
    dates_list = row.get("Dates", []) or []

    if str(target_day) in date_values or target_day in date_values:
        return True
    if f"{target_day:02d}-{target_month_title}" in date_values:
        return True

    for date_item in dates_list:
        date_str = str(date_item).strip()
        if str(target_day) == date_str.split("-", maxsplit=1)[0]:
            return True
    return False


def _extract_daily_entries_from_rows(rows, target_date):
    """
    Build machine-level daily plan entries from planning rows for a specific date.
    """
    target_day = target_date.day
    target_month_title = target_date.strftime("%b").title()
    target_date_str = target_date.strftime("%Y-%m-%d")

    entries = []
    seen = set()
    for row in rows or []:
        part_no = (
            row.get("Planned_Part_No") or row.get("Part_No") or row.get("Project") or ""
        )
        machine = (
            row.get("Machine_Number")
            or row.get("Machine_ID")
            or row.get("Customer")
            or ""
        )

        part_no = str(part_no).strip()
        machine = str(machine).strip()
        if not part_no:
            continue
        if not _is_row_planned_for_target(row, target_day, target_month_title):
            continue

        schedule_qty = int(row.get("Schedule_Qty") or row.get("Scheduled_Qty") or 0)
        output_per_day = int(
            row.get("Output_Per_Day") or row.get("planned_qty_per_day") or 0
        )
        total_qty = int(row.get("Total_Qty") or row.get("total_planned_qty") or 0)

        key = (target_date_str, part_no.upper(), machine.upper())
        if key in seen:
            continue
        seen.add(key)

        entries.append(
            {
                "plan_date": target_date_str,
                "part_no": part_no,
                "machine": machine or "-",
                "schedule_qty": schedule_qty,
                "output_per_day": output_per_day,
                "total_qty": total_qty,
            }
        )
    return entries


def _sync_daily_planning_for_date(db, plant_code, target_date, rows):
    """
    Replace daily planning rows for one date/plant from planning upload rows.
    """
    daily_plan_collection = db["PMS_daily_planning"]
    target_date_str = target_date.strftime("%Y-%m-%d")
    entries = _extract_daily_entries_from_rows(rows, target_date)

    daily_plan_collection.delete_many(
        {"plant_code": plant_code, "plan_date": target_date_str}
    )

    if entries:
        now = datetime.now()
        docs = []
        for e in entries:
            docs.append(
                {
                    **e,
                    "plant_code": plant_code,
                    "created_at": now,
                    "updated_at": now,
                    "source": "uploaded_planning_sync",
                }
            )
        daily_plan_collection.insert_many(docs)


def planning_view(request):
    """
    Main planning page - displays upload form and existing planning data.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    # Get existing planning data from MongoDB
    planning_collection = db["PMS_timing_sprocket_planning"]

    # Get recent planning entries
    recent_plans = list(planning_collection.find().sort("uploaded_at", -1).limit(10))

    for plan in recent_plans:
        plan["id"] = str(plan.pop("_id"))

    context = {
        "recent_plans": recent_plans,
        "plant_code": plant_code,
    }

    return render(request, "Productionplanning/planningMaster.html", context)


@require_POST
def upload_planning_file(request):  # pylint: disable=too-many-statements
    """
    Handle Excel file upload and processing for timing sprocket capacity planning.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse(
            {"status": False, "message": "Session expired. Please log in again."}
        )

    db = get_db_connection_machine(plant_code)

    try:
        # Check if file is uploaded
        if "planning_file" not in request.FILES:
            return JsonResponse({"status": False, "message": "No file uploaded"})

        uploaded_file = request.FILES["planning_file"]

        # Validate file extension (.xlsx only)
        if not uploaded_file.name.lower().endswith(".xlsx"):
            return JsonResponse(
                {
                    "status": False,
                    "message": "Only .xlsx format is accepted",
                }
            )

        # Save file temporarily
        fs = FileSystemStorage(location=os.path.join(settings.MEDIA_ROOT, "planning"))
        filename = fs.save(uploaded_file.name, uploaded_file)
        file_path = os.path.join(settings.MEDIA_ROOT, "planning", filename)

        # Get the planning month/year from the request or extract from filename
        planning_month = request.POST.get("planning_month", "")
        planning_year = request.POST.get("planning_year", "")

        # Extract month and year from filename if not provided
        if not planning_month or not planning_year:
            # Try to extract from filename (e.g., "MARCH 2026", "MARCH-2026", "JAN-2026")
            # Support both space and hyphen between month and year
            match = re.search(r"([A-Za-z]+)\s*[-]?\s*(\d{4})", uploaded_file.name)
            if match:
                planning_month = match.group(1).upper()
                planning_year = match.group(2)
            else:
                planning_month = datetime.now().strftime("%b").upper()
                planning_year = datetime.now().year

        planning_month = _normalize_month_abbrev(planning_month)

        # Convert planning_year to int if it's a string
        if planning_year:
            try:
                planning_year = int(planning_year)
            except (ValueError, TypeError):
                planning_year = datetime.now().year

        planning_collection = db["PMS_timing_sprocket_planning"]
        existing_doc = _find_existing_month_upload(
            planning_collection, planning_month, planning_year
        )
        if existing_doc:
            if os.path.exists(file_path):
                os.remove(file_path)
            return JsonResponse(
                {
                    "status": False,
                    "message": (
                        f"Plan already uploaded for {planning_month}-{planning_year}. "
                        f"Uploaded file: {existing_doc.get('filename', '-')}"
                    ),
                }
            )

        try:
            missing_fields, validator_meta = _validate_machine_plan_required_columns(
                file_path, planning_month=planning_month, planning_year=planning_year
            )
        except Exception as ve:
            if os.path.exists(file_path):
                os.remove(file_path)
            return JsonResponse(
                {"status": False, "message": f"Failed to validate uploaded file: {ve}"}
            )

        if missing_fields:
            if os.path.exists(file_path):
                os.remove(file_path)
            return JsonResponse(
                {
                    "status": False,
                    "message": f"Missing required field(s): {', '.join(missing_fields)}",
                    "debug": validator_meta,
                }
            )

        # Read and parse Excel file using machine planning parser
        try:
            # Try machine planning parser first
            planning_data, metadata = parse_machine_planning_file(
                file_path, planning_month=planning_month, planning_year=planning_year
            )

            # If machine parser fails, try the original parser
            if not planning_data or metadata.get("status") == "error":
                planning_data, metadata = parse_planning_file(
                    file_path,
                    planning_month=planning_month,
                    planning_year=planning_year,
                )

            sheet_names = metadata.get("sheets", [])

            # Check if parsing was successful
            if metadata.get("status") == "error":
                return JsonResponse(
                    {
                        "status": False,
                        "message": metadata.get("error", "Failed to parse Excel file"),
                        "debug": {
                            "sheets": sheet_names,
                            "detected_sheet": metadata.get("detected_sheet"),
                        },
                    }
                )

            if not planning_data:
                return JsonResponse(
                    {
                        "status": False,
                        "message": (
                            "No valid data found in the Excel file. "
                            "Please check the file format."
                        ),
                        "debug": {
                            "sheets": sheet_names,
                            "detected_sheet": metadata.get("detected_sheet"),
                            "header_row": metadata.get("header_row"),
                            "total_rows": metadata.get("total_rows", 0),
                            "columns_found": metadata.get("columns_found", []),
                        },
                    }
                )

        except Exception as e:
            return JsonResponse(
                {"status": False, "message": f"Error reading Excel file: {str(e)}"}
            )

        # Keep only rows whose machine exists in master list
        try:
            machine_collection = db["PMS_machine_info"]
            master_machine_set = set()
            master_machine_docs = list(
                machine_collection.find(
                    {},
                    {
                        "_id": 0,
                        "serial_number": 1,
                        "machine_name": 1,
                        "machine_id": 1,
                        "machine_no": 1,
                    },
                )
            )
            for doc in master_machine_docs:
                for key in (
                    "serial_number",
                    "machine_name",
                    "machine_id",
                    "machine_no",
                ):
                    master_machine_set.update(_machine_match_keys(doc.get(key, "")))

            valid_planning_data = []
            invalid_machines = set()

            for row in planning_data or []:
                raw_machine = str(row.get("Machine_Number", "")).strip()
                if not raw_machine:
                    continue
                normalized_primary = _normalize_machine_code(raw_machine)
                if not normalized_primary:
                    continue

                if _machine_match_keys(normalized_primary) & master_machine_set:
                    valid_planning_data.append(row)
                else:
                    invalid_machines.add(raw_machine)

            if not valid_planning_data:
                if os.path.exists(file_path):
                    os.remove(file_path)
                invalid_list = sorted(invalid_machines)
                return JsonResponse(
                    {
                        "status": False,
                        "message": "No rows matched machine master list. Nothing saved."
                        + (
                            " Missing machines: " + ", ".join(invalid_list)
                            if invalid_list
                            else ""
                        ),
                    }
                )

            planning_data = valid_planning_data
            invalid_machines = sorted(invalid_machines)
        except Exception as ve:
            if os.path.exists(file_path):
                os.remove(file_path)
            return JsonResponse(
                {"status": False, "message": f"Failed to filter machine names: {ve}"}
            )

        # Store in MongoDB

        # Create document with metadata
        planning_document = {
            "filename": uploaded_file.name,
            "planning_month": planning_month.upper() if planning_month else "JAN",
            "planning_year": (
                int(planning_year) if planning_year else datetime.now().year
            ),
            "uploaded_at": datetime.now(),
            "uploaded_by": request.session.get("employee_name", "Unknown"),
            "total_rows": len(planning_data),
            "data": planning_data,
            "sheet_names": metadata.get("sheets", []),
            "status": "processed",
            "detected_sheet": metadata.get("detected_sheet"),
            "header_row": metadata.get("header_row"),
            "summary_row": metadata.get("summary_row"),  # Store summary totals
        }

        # Insert into MongoDB
        result = planning_collection.insert_one(planning_document)
        planning_id = str(result.inserted_id)

        # Sync today's daily planning table so WIP dashboard gets all machines
        _sync_daily_planning_for_date(
            db, plant_code, datetime.now(), planning_document.get("data", [])
        )

        # Clean up temporary file
        if os.path.exists(file_path):
            os.remove(file_path)

        return JsonResponse(
            {
                "status": True,
                "message": (
                    "File uploaded and processed successfully"
                    if not invalid_machines
                    else "File uploaded. Rows with unknown machines were ignored: "
                    + ", ".join(invalid_machines)
                ),
                "planning_id": planning_id,
                "total_rows": len(planning_data),
                "month": planning_month.upper() if planning_month else "JAN",
                "year": int(planning_year) if planning_year else datetime.now().year,
                "detected_sheet": metadata.get("detected_sheet"),
                "debug": {
                    "header_row": metadata.get("header_row"),
                    "columns_found": metadata.get("columns_found", []),
                },
            }
        )

    except Exception as e:
        traceback.print_exc()
        return JsonResponse(
            {"status": False, "message": f"Error processing file: {str(e)}"}
        )


def process_planning_data(df, planning_month, planning_year):
    """Process Planning Data."""
    processed_data = []

    month_map = {
        "JAN": 1,
        "FEB": 2,
        "MAR": 3,
        "APR": 4,
        "MAY": 5,
        "JUN": 6,
        "JUL": 7,
        "AUG": 8,
        "SEP": 9,
        "OCT": 10,
        "NOV": 11,
        "DEC": 12,
    }

    month_number = month_map.get(planning_month.upper())
    year = int(planning_year)

    row_counter = 1

    for _, row in df.iterrows():

        customer = str(row.get("Customer", "")).strip()
        project = str(row.get("Project", "")).strip()

        scheduled_qty = row.get("Mktg Schedule", 0)
        planned_qty = row.get("Production Commit (No's)", 0)

        if pd.isna(customer) or pd.isna(project):
            continue

        try:
            scheduled_qty = int(scheduled_qty)
        except Exception:
            scheduled_qty = 0

        try:
            planned_qty = int(planned_qty)
        except Exception:
            planned_qty = 0

        if planned_qty <= 0:
            continue

        record = {
            "row_number": row_counter,
            "planning_month": planning_month,
            "planning_year": planning_year,
            "Date": f"{year}-{month_number:02d}-01",
            "Customer": customer,
            "Project": project,
            "Scheduled_Qty": scheduled_qty,
            "Planned_Qty": planned_qty,
            "Mktg Schedule": scheduled_qty,
            "Production Commit": planned_qty,
            "planned_qty_per_day": planned_qty,
            "total_planned_qty": planned_qty,
        }

        processed_data.append(record)
        row_counter += 1

    return processed_data


def check_planning_month_upload(request):
    """Check Planning Month Upload."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    planning_month = _normalize_month_abbrev(request.GET.get("month", ""))
    planning_year = request.GET.get("year", "")

    if not planning_month:
        return JsonResponse({"status": False, "message": "Month is required"})

    try:
        planning_year = int(planning_year) if planning_year else datetime.now().year
    except (ValueError, TypeError):
        planning_year = datetime.now().year

    db = get_db_connection_machine(plant_code)
    planning_collection = db["PMS_timing_sprocket_planning"]
    existing_doc = _find_existing_month_upload(
        planning_collection, planning_month, planning_year
    )

    if not existing_doc:
        return JsonResponse(
            {"status": True, "exists": False, "is_admin": _is_admin_user(request)}
        )

    return JsonResponse(
        {
            "status": True,
            "exists": True,
            "planning_id": str(existing_doc.get("_id", "")),
            "filename": existing_doc.get("filename", ""),
            "uploaded_at": existing_doc.get("uploaded_at"),
            "month": planning_month,
            "year": planning_year,
            "is_admin": _is_admin_user(request),
        }
    )


@require_POST
def remove_planning_month_upload(request):
    """Remove Planning Month Upload."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    if not _is_admin_user(request):
        return JsonResponse(
            {
                "status": False,
                "message": "Only admin users can remove uploaded planning data",
            },
            status=403,
        )

    planning_month = _normalize_month_abbrev(request.POST.get("month", ""))
    planning_year = request.POST.get("year", "")

    if not planning_month:
        return JsonResponse({"status": False, "message": "Month is required"})

    try:
        planning_year = int(planning_year) if planning_year else datetime.now().year
    except (ValueError, TypeError):
        planning_year = datetime.now().year

    db = get_db_connection_machine(plant_code)
    planning_collection = db["PMS_timing_sprocket_planning"]
    variants = MONTH_VARIANTS.get(planning_month, [planning_month])

    existing_cursor = planning_collection.find(
        {
            "$or": [{"planning_month": v} for v in variants],
            "planning_year": planning_year,
            "status": "processed",
        },
        {"filename": 1},
    )
    existing_files = [doc.get("filename", "") for doc in existing_cursor]

    if not existing_files:
        return JsonResponse(
            {
                "status": False,
                "message": f"No uploaded planning file found for {planning_month}-{planning_year}",
            }
        )

    delete_result = planning_collection.delete_many(
        {
            "$or": [{"planning_month": v} for v in variants],
            "planning_year": planning_year,
            "status": "processed",
        }
    )

    return JsonResponse(
        {
            "status": True,
            "message": f"Removed uploaded file for {planning_month}-{planning_year}",
            "deleted_count": delete_result.deleted_count,
            "deleted_files": existing_files,
        }
    )


def get_planning_data(request, planning_id):
    """
    Get specific planning data by ID.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        planning_collection = db["PMS_timing_sprocket_planning"]

        # Convert string ID to ObjectId
        obj_id = ObjectId(planning_id)

        planning_doc = planning_collection.find_one({"_id": obj_id})

        if not planning_doc:
            return JsonResponse({"status": False, "message": "Planning data not found"})

        # Convert ObjectId to string
        planning_doc["_id"] = str(planning_doc["_id"])

        return JsonResponse({"status": True, "data": planning_doc})

    except Exception as e:
        return JsonResponse({"status": False, "message": str(e)})


def get_planning_summary(request):
    """
    Get summary statistics for planning data.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        planning_collection = db["PMS_timing_sprocket_planning"]

        # Get aggregation pipeline for summary
        pipeline = [
            {"$unwind": "$data"},
            {
                "$group": {
                    "_id": {"month": "$planning_month", "year": "$planning_year"},
                    "total_target": {"$sum": "$data.Target_Qty"},
                    "total_actual": {"$sum": "$data.Actual_Qty"},
                    "count": {"$sum": 1},
                }
            },
            {"$sort": {"_id.year": -1, "_id.month": 1}},
        ]

        summary = list(planning_collection.aggregate(pipeline))

        return JsonResponse({"status": True, "summary": summary})

    except Exception as e:
        return JsonResponse({"status": False, "message": str(e)})


@require_POST
def delete_planning_data(request):
    """
    Delete planning data by ID.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        planning_id = request.POST.get("planning_id")

        if not planning_id:
            return JsonResponse({"status": False, "message": "Planning ID required"})

        planning_collection = db["PMS_timing_sprocket_planning"]

        # Convert string ID to ObjectId
        obj_id = ObjectId(planning_id)

        result = planning_collection.delete_one({"_id": obj_id})

        if result.deleted_count > 0:
            return JsonResponse(
                {"status": True, "message": "Planning data deleted successfully"}
            )
        return JsonResponse({"status": False, "message": "Planning data not found"})

    except Exception as e:
        return JsonResponse({"status": False, "message": str(e)})


@require_POST
def update_planning_row(request):
    """
    Update a specific row in planning data.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        planning_id = request.POST.get("planning_id")
        row_number = int(request.POST.get("row_number"))
        field_name = request.POST.get("field_name")
        field_value = request.POST.get("field_value")

        if not all([planning_id, row_number, field_name]):
            return JsonResponse(
                {"status": False, "message": "Missing required parameters"}
            )

        planning_collection = db["PMS_timing_sprocket_planning"]

        obj_id = ObjectId(planning_id)

        # Update the specific field in the data array
        update_field = f"data.{row_number - 1}.{field_name}"

        result = planning_collection.update_one(
            {"_id": obj_id}, {"$set": {update_field: field_value}}
        )

        if result.modified_count > 0:
            return JsonResponse({"status": True, "message": "Updated successfully"})
        return JsonResponse({"status": False, "message": "Update failed"})

    except Exception as e:
        return JsonResponse({"status": False, "message": str(e)})


def get_planning_filter(request):  # pylint: disable=too-many-statements
    """
    Get filtered planning data based on date range, machine, or part.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        planning_month = request.GET.get("month", "")
        planning_year = request.GET.get("year", "")
        machine_id = request.GET.get("machine_id", "")
        part_no = request.GET.get("part_no", "")

        # Month variants to handle both 3-letter and full names
        month_variants = {
            "JAN": ["JAN", "JANUARY"],
            "FEB": ["FEB", "FEBRUARY"],
            "MAR": ["MAR", "MARCH"],
            "APR": ["APR", "APRIL"],
            "MAY": ["MAY"],
            "JUN": ["JUN", "JUNE"],
            "JUL": ["JUL", "JULY"],
            "AUG": ["AUG", "AUGUST"],
            "SEP": ["SEP", "SEPTEMBER"],
            "OCT": ["OCT", "OCTOBER"],
            "NOV": ["NOV", "NOVEMBER"],
            "DEC": ["DEC", "DECEMBER"],
        }

        query = {}

        # If no month/year specified, default to current month/year
        if not planning_month and not planning_year:
            planning_month = datetime.now().strftime("%b").upper()
            planning_year = datetime.now().year

        if planning_month:
            variants = month_variants.get(
                planning_month.upper(), [planning_month.upper()]
            )
            if len(variants) == 1:
                query["planning_month"] = variants[0]
            else:
                query["$or"] = [{"planning_month": variant} for variant in variants]
        if planning_year:
            query["planning_year"] = int(planning_year)

        planning_collection = db["PMS_timing_sprocket_planning"]

        # Find matching documents
        plans = list(planning_collection.find(query).sort("uploaded_at", -1))

        # If no data found for current month/year and no explicit filter was provided,
        # try to find the most recent data available
        if not plans and not request.GET.get("month") and not request.GET.get("year"):
            # Try previous months until we find data or reach a limit
            current_month = datetime.now().month
            current_year = datetime.now().year

            for i in range(1, 13):  # Try up to 12 months back
                check_month = current_month - i
                check_year = current_year

                if check_month <= 0:
                    check_month += 12
                    check_year -= 1

                month_str = datetime(check_year, check_month, 1).strftime("%b").upper()

                fallback_query = {
                    "planning_month": month_str,
                    "planning_year": check_year,
                }

                fallback_plans = list(
                    planning_collection.find(fallback_query).sort("uploaded_at", -1)
                )

                if fallback_plans:
                    plans = fallback_plans
                    break

        # Filter data within documents if needed
        filtered_data = []
        for plan in plans:
            plan["_id"] = str(plan["_id"])
            data = plan.get("data", [])

            # Apply sub-filters
            if machine_id or part_no:
                filtered_rows = []
                for row in data:
                    if machine_id and row.get("Machine_Number") != machine_id:
                        continue
                    if part_no and row.get("Planned_Part_No") != part_no:
                        continue
                    filtered_rows.append(row)
                plan["data"] = filtered_rows

            filtered_data.append(plan)

        return JsonResponse({"status": True, "data": filtered_data})

    except Exception as e:
        return JsonResponse({"status": False, "message": str(e)})


def get_filter_options(request):
    """
    Get unique machines and part numbers for filtering based on selected month/year.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        planning_month = request.GET.get("month", "")
        planning_year = request.GET.get("year", "")
        print(
            f"Received filter options request for month: {planning_month}, year: {planning_year}"
        )

        # Month variants to handle both 3-letter and full names
        month_variants = {
            "JAN": ["JAN", "JANUARY"],
            "FEB": ["FEB", "FEBRUARY"],
            "MAR": ["MAR", "MARCH"],
            "APR": ["APR", "APRIL"],
            "MAY": ["MAY"],
            "JUN": ["JUN", "JUNE"],
            "JUL": ["JUL", "JULY"],
            "AUG": ["AUG", "AUGUST"],
            "SEP": ["SEP", "SEPTEMBER"],
            "OCT": ["OCT", "OCTOBER"],
            "NOV": ["NOV", "NOVEMBER"],
            "DEC": ["DEC", "DECEMBER"],
        }

        query = {}

        # Build query based on available filters
        # If both month and year are provided, filter by both
        # If only month is provided, filter by month only
        # If only year is provided, filter by year only
        # If neither is provided, return all documents
        if planning_month and planning_year:
            variants = month_variants.get(
                planning_month.upper(), [planning_month.upper()]
            )
            query["$or"] = [
                {"planning_month": variant, "planning_year": int(planning_year)}
                for variant in variants
            ]
        elif planning_month:
            variants = month_variants.get(
                planning_month.upper(), [planning_month.upper()]
            )
            query["$or"] = [{"planning_month": variant} for variant in variants]
        elif planning_year:
            query["planning_year"] = int(planning_year)

        planning_collection = db["PMS_timing_sprocket_planning"]

        # Find matching documents
        plans = list(planning_collection.find(query).sort("uploaded_at", -1))
        print(f"Found {len(plans)} plans matching month/year filters")
        # If no data found and no explicit filter was provided
        # (i.e., user didn't select month/year),
        # try to find the most recent data available
        # Only apply fallback if user didn't explicitly provide month/year filter
        if not plans and not request.GET.get("month") and not request.GET.get("year"):
            # Try previous months until we find data or reach a limit
            current_month = datetime.now().month
            current_year = datetime.now().year

            for i in range(1, 13):  # Try up to 12 months back
                check_month = current_month - i
                check_year = current_year

                if check_month <= 0:
                    check_month += 12
                    check_year -= 1

                month_str = datetime(check_year, check_month, 1).strftime("%b").upper()

                fallback_query = {
                    "planning_month": month_str,
                    "planning_year": check_year,
                }

                fallback_plans = list(
                    planning_collection.find(fallback_query).sort("uploaded_at", -1)
                )

                if fallback_plans:
                    plans = fallback_plans
                    break

        # Collect unique machines and parts
        machines = set()
        parts = set()

        for plan in plans:
            data = plan.get("data", [])
            for row in data:
                machine = row.get("Machine_Number") or row.get("Machine_ID")
                if machine:
                    machines.add(str(machine).strip())

                part = row.get("Planned_Part_No") or row.get("Part_No")
                if part:
                    parts.add(str(part).strip())

        return JsonResponse(
            {
                "status": True,
                "machines": sorted(list(machines)),
                "parts": sorted(list(parts)),
            }
        )

    except Exception as e:
        return JsonResponse({"status": False, "message": str(e)})


def download_planning_template(request):
    """
    Download the operator sample planning template Excel file.
    """

    try:
        sample_file_name = "MACHINE LOADING PLAN-BMW PL MAY 2026 work.xlsx"
        sample_file_path = (
            Path(settings.BASE_DIR)
            / "core"
            / "static"
            / "internal"
            / "samples"
            / sample_file_name
        )

        if not sample_file_path.exists() or not sample_file_path.is_file():
            raise Http404("Sample planning template not found")

        return FileResponse(
            open(sample_file_path, "rb"),
            as_attachment=True,
            filename=sample_file_name,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    except Exception as e:
        messages.error(request, f"Error generating template: {str(e)}")
        return redirect("planning_view")


def get_planned_part_nos(request):
    """
    Get unique Planned Part Nos from the uploaded planning data.
    Used for Daily Plan tab filter.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        planning_month = request.GET.get("month", "")
        planning_year = request.GET.get("year", "")

        # Month variants to handle both 3-letter and full names
        month_variants = {
            "JAN": ["JAN", "JANUARY"],
            "FEB": ["FEB", "FEBRUARY"],
            "MAR": ["MAR", "MARCH"],
            "APR": ["APR", "APRIL"],
            "MAY": ["MAY"],
            "JUN": ["JUN", "JUNE"],
            "JUL": ["JUL", "JULY"],
            "AUG": ["AUG", "AUGUST"],
            "SEP": ["SEP", "SEPTEMBER"],
            "OCT": ["OCT", "OCTOBER"],
            "NOV": ["NOV", "NOVEMBER"],
            "DEC": ["DEC", "DECEMBER"],
        }

        query = {}

        # Only add month/year to query if they are specified
        if planning_month:
            variants = month_variants.get(
                planning_month.upper(), [planning_month.upper()]
            )
            if len(variants) == 1:
                query["planning_month"] = variants[0]
            else:
                query["$or"] = [{"planning_month": variant} for variant in variants]
        if planning_year:
            query["planning_year"] = int(planning_year)

        planning_collection = db["PMS_timing_sprocket_planning"]

        # Get the most recent planning data if no month/year specified
        if not planning_month and not planning_year:
            plan = planning_collection.find_one(sort=[("uploaded_at", -1)])
        else:
            plan = planning_collection.find_one(query, sort=[("uploaded_at", -1)])

        if not plan:
            return JsonResponse(
                {"status": True, "part_nos": [], "debug": "No plan found"}
            )

        # Get first row to see field names
        sample_data = plan.get("data", [])[:1]
        field_names = list(sample_data[0].keys()) if sample_data else []

        # Extract unique Planned Part Nos
        part_nos = set()
        for row in plan.get("data", []):
            # Try multiple field names for compatibility
            part_no = (
                row.get("Planned_Part_No")
                or row.get("Planned_Part_No")
                or row.get("Part_No")
                or row.get("Part_No")
                or row.get("Project")
                or row.get("planned_part_no")
            )
            if (
                part_no
                and str(part_no).strip()
                and str(part_no).lower() not in ["nan", "none", ""]
            ):
                part_nos.add(str(part_no).strip())

        return JsonResponse(
            {
                "status": True,
                "part_nos": sorted(list(part_nos)),
                "debug": {
                    "sample_field_names": field_names,
                    "total_rows": len(plan.get("data", [])),
                    "sample_part_no": list(part_nos)[:3] if part_nos else [],
                },
            }
        )

    except Exception as e:
        traceback.print_exc()
        return JsonResponse({"status": False, "message": str(e)})


def get_machines_for_part(request):
    """
    Get machines planned for a specific Planned Part No.
    Returns default machine and all other available machines.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        part_no = request.GET.get("part_no", "")
        planning_month = request.GET.get("month", "")
        planning_year = request.GET.get("year", "")

        if not part_no:
            return JsonResponse({"status": False, "message": "Part No is required"})

        # Month variants to handle both 3-letter and full names
        month_variants = {
            "JAN": ["JAN", "JANUARY"],
            "FEB": ["FEB", "FEBRUARY"],
            "MAR": ["MAR", "MARCH"],
            "APR": ["APR", "APRIL"],
            "MAY": ["MAY"],
            "JUN": ["JUN", "JUNE"],
            "JUL": ["JUL", "JULY"],
            "AUG": ["AUG", "AUGUST"],
            "SEP": ["SEP", "SEPTEMBER"],
            "OCT": ["OCT", "OCTOBER"],
            "NOV": ["NOV", "NOVEMBER"],
            "DEC": ["DEC", "DECEMBER"],
        }

        query = {}

        # If no month/year specified, default to current month/year
        if not planning_month and not planning_year:
            planning_month = datetime.now().strftime("%b").upper()
            planning_year = datetime.now().year

        # Only add month/year to query if both are specified
        # This ensures we don't filter by just one parameter
        if planning_month and planning_year:
            variants = month_variants.get(
                planning_month.upper(), [planning_month.upper()]
            )
            if len(variants) == 1:
                query["planning_month"] = variants[0]
                query["planning_year"] = int(planning_year)
            else:
                query["$or"] = [
                    {"planning_month": variant, "planning_year": int(planning_year)}
                    for variant in variants
                ]

        planning_collection = db["PMS_timing_sprocket_planning"]

        # Get the most recent planning data if no month/year specified
        if not planning_month and not planning_year:
            plan = planning_collection.find_one(sort=["uploaded_at", -1])
        else:
            plan = planning_collection.find_one(query, sort=["uploaded_at", -1])

        if not plan:
            return JsonResponse(
                {
                    "status": True,
                    "default_machine": None,
                    "all_machines": [],
                    "schedule_qty": 0,
                    "total_qty": 0,
                }
            )

        # Find machines for the selected part
        machines_data = []
        for row in plan.get("data", []):
            # Try both field names for compatibility
            row_part_no = (
                row.get("Planned_Part_No") or row.get("Part_No") or row.get("Project")
            )

            if str(row_part_no).strip() == part_no.strip():
                machine = (
                    row.get("Machine_Number")
                    or row.get("Machine_ID")
                    or row.get("Customer")
                )
                schedule_qty = row.get("Schedule_Qty") or row.get("Scheduled_Qty") or 0
                total_qty = row.get("Total_Qty") or row.get("total_planned_qty") or 0
                output_per_day = (
                    row.get("Output_Per_Day") or row.get("planned_qty_per_day") or 0
                )

                machines_data.append(
                    {
                        "machine": str(machine).strip() if machine else "",
                        "schedule_qty": int(schedule_qty) if schedule_qty else 0,
                        "total_qty": int(total_qty) if total_qty else 0,
                        "output_per_day": int(output_per_day) if output_per_day else 0,
                    }
                )

        if not machines_data:
            return JsonResponse(
                {
                    "status": True,
                    "default_machine": None,
                    "all_machines": [],
                    "schedule_qty": 0,
                    "total_qty": 0,
                }
            )

        # Get all unique machines for dropdown
        all_machines = [m["machine"] for m in machines_data if m["machine"]]

        # Default machine is the one with highest total qty (most planned)
        default_machine_data = max(machines_data, key=lambda x: x["total_qty"])
        default_machine = default_machine_data["machine"]

        return JsonResponse(
            {
                "status": True,
                "default_machine": default_machine,
                "all_machines": all_machines,
                "schedule_qty": default_machine_data["schedule_qty"],
                "total_qty": default_machine_data["total_qty"],
                "output_per_day": default_machine_data["output_per_day"],
                "machines_data": machines_data,
            }
        )

    except Exception as e:
        return JsonResponse({"status": False, "message": str(e)})


def get_today_planned_parts(request):  # pylint: disable=too-many-statements
    """
    Get planned part numbers for a specific date.
    ✅ FIXED: Only show parts NOT saved for that specific day
    ✅ Next day same parts should appear again
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        # 🔹 Get params
        date_param = request.GET.get("date", "")
        planning_month = request.GET.get("month", "")
        planning_year = request.GET.get("year", "")

        # 🔹 Parse date - CRITICAL FIX
        if date_param:
            try:
                target_date = datetime.strptime(date_param, "%Y-%m-%d")
            except ValueError:
                target_date = datetime.now()
        else:
            target_date = datetime.now()

        target_day = target_date.day
        target_date_str = target_date.strftime("%Y-%m-%d")  # YYYY-MM-DD format

        print(f"🔍 Target date: {target_date_str}, Day: {target_day}")

        # 🔹 Query latest plan (month/year logic)
        month_variants = {
            "JAN": ["JAN", "JANUARY"],
            "FEB": ["FEB", "FEBRUARY"],
            "MAR": ["MAR", "MARCH"],
            "APR": ["APR", "APRIL"],
            "MAY": ["MAY"],
            "JUN": ["JUN", "JUNE"],
            "JUL": ["JUL", "JULY"],
            "AUG": ["AUG", "AUGUST"],
            "SEP": ["SEP", "SEPTEMBER"],
            "OCT": ["OCT", "OCTOBER"],
            "NOV": ["NOV", "NOVEMBER"],
            "DEC": ["DEC", "DECEMBER"],
        }

        query = {}
        if planning_month and planning_year:
            variants = month_variants.get(
                planning_month.upper(), [planning_month.upper()]
            )
            if len(variants) == 1:
                query["planning_month"] = variants[0]
                query["planning_year"] = int(planning_year)
            else:
                query["$or"] = [
                    {"planning_month": v, "planning_year": int(planning_year)}
                    for v in variants
                ]

        planning_collection = db["PMS_timing_sprocket_planning"]
        plan = planning_collection.find_one(query, sort=[("uploaded_at", -1)])

        if not plan:
            return JsonResponse(
                {
                    "status": True,
                    "parts": [],
                    "date": target_date_str,
                    "message": "No planning data found",
                }
            )

        # 🔹 Get saved parts AND machine counts for EXACT date
        saved_parts = set()
        saved_machines_count = {}  # {part_no: set of machines}
        try:
            daily_planning_collection = db["PMS_daily_planning"]
            saved_query = {"plan_date": target_date_str}  # ✅ EXACT DATE MATCH

            saved_plans = list(daily_planning_collection.find(saved_query))
            print(f"🔍 Found {len(saved_plans)} saved plans for {target_date_str}")

            for plan_doc in saved_plans:
                part_no = str(plan_doc.get("part_no", "")).strip().upper()
                machine = str(plan_doc.get("machine", "")).strip()
                if part_no and part_no not in ["NAN", "NONE", ""]:
                    saved_parts.add(part_no)
                    if part_no not in saved_machines_count:
                        saved_machines_count[part_no] = set()
                    if machine:
                        saved_machines_count[part_no].add(machine)
                    print(f"   Saved: {part_no} -> Machine: {machine}")

        except Exception as e:
            print(f"❌ Saved parts error: {e}")

        print(f"🔍 Saved parts set: {saved_parts}")
        print(f"🔍 Saved machines count: {saved_machines_count}")

        # 🔹 Find planned parts for TODAY - with machine tracking
        # First pass: collect all planned machines for each part
        planned_machines = {}  # {part_no: set of machines}

        for row in plan.get("data", []):
            # ✅ Multiple field name support + CLEANING
            part_no_raw = (
                row.get("Planned_Part_No")
                or row.get("Part_No")
                or row.get("Project")
                or row.get("planned_part_no")
                or ""
            )

            part_no = str(part_no_raw).strip().upper()

            # Skip invalid parts
            if not part_no or part_no in ["NAN", "NONE", "", "NULL"]:
                continue

            machine_raw = (
                row.get("Machine_Number")
                or row.get("Machine_ID")
                or row.get("Customer", "")
            )
            machine = str(machine_raw).strip() if machine_raw else ""

            # Debug: print what we're getting from row
            if part_no:
                print(
                    f"   Raw row: Machine_Number={row.get('Machine_Number')}, "
                    f"Machine_ID={row.get('Machine_ID')}, "
                    f"Customer={row.get('Customer')}, Final machine={machine}"
                )

            # Track all machines for this part
            if part_no not in planned_machines:
                planned_machines[part_no] = set()
            if machine:
                planned_machines[part_no].add(machine)

        print(f"🔍 All planned machines: {planned_machines}")

        # Second pass: now calculate remaining and add parts
        parts = []
        seen_parts = set()

        for row in plan.get("data", []):
            # ✅ Multiple field name support + CLEANING
            part_no_raw = (
                row.get("Planned_Part_No")
                or row.get("Part_No")
                or row.get("Project")
                or row.get("planned_part_no")
                or ""
            )

            part_no = str(part_no_raw).strip().upper()

            # Skip invalid parts
            if not part_no or part_no in ["NAN", "NONE", "", "NULL"]:
                continue

            # Already processed this part?
            if part_no in seen_parts:
                continue

            machine_raw = (
                row.get("Machine_Number")
                or row.get("Machine_ID")
                or row.get("Customer", "")
            )
            machine = str(machine_raw).strip() if machine_raw else ""

            schedule_qty = int(row.get("Schedule_Qty") or row.get("Scheduled_Qty") or 0)
            output_per_day = int(
                row.get("Output_Per_Day") or row.get("planned_qty_per_day") or 0
            )
            total_qty = int(row.get("Total_Qty") or row.get("total_planned_qty") or 0)

            # 🔥 MAIN CHECK: Is this part planned for TODAY?
            is_planned_today = False

            # Check Date_Values dictionary (numeric keys first)
            date_values = row.get("Date_Values", {})
            if str(target_day) in date_values or target_day in date_values:
                is_planned_today = True
            elif f"{target_day:02d}-{planning_month}" in date_values:
                is_planned_today = True

            # Check Dates list
            dates_list = row.get("Dates", [])
            for date_item in dates_list:
                date_str = str(date_item).strip()
                if str(target_day) in date_str.split("-", maxsplit=1)[0]:
                    is_planned_today = True
                    break

            # Calculate remaining machines (NOW we have complete planned_machines)
            total_machine_count = len(planned_machines.get(part_no, set()))
            saved_machine_count = len(saved_machines_count.get(part_no, set()))
            remaining_machines = total_machine_count - saved_machine_count

            print(
                f"🔍 {part_no}: Planned {total_machine_count} machines, "
                f"Saved {saved_machine_count} machines, Remaining: {remaining_machines}"
            )

            if is_planned_today and remaining_machines > 0:
                seen_parts.add(part_no)
                parts.append(
                    {
                        "part_no": part_no,
                        "machine": machine,
                        "schedule_qty": schedule_qty,
                        "output_per_day": output_per_day,
                        "total_qty": total_qty,
                        "total_machines": total_machine_count,
                        "saved_machines": saved_machine_count,
                        "remaining_machines": remaining_machines,
                    }
                )
                print(
                    f"✅ Added: {part_no} (planned today, {remaining_machines} machines remaining)"
                )

        print(f"🔍 Final parts to show: {len(parts)}")

        return JsonResponse(
            {
                "status": True,
                "parts": parts,
                "date": target_date_str,
                "day": target_day,
                "saved_count": len(saved_parts),
                "total_planned_today": len(parts) + len(saved_parts),
                "saved_machines_by_part": {
                    k: list(v) for k, v in saved_machines_count.items()
                },
                "debug": {
                    "target_date": target_date_str,
                    "planned_machines": {
                        k: list(v) for k, v in planned_machines.items()
                    },
                    "saved_parts": list(saved_parts),
                    "saved_machines": {
                        k: list(v) for k, v in saved_machines_count.items()
                    },
                    "found_parts": [p["part_no"] for p in parts],
                },
            }
        )

    except Exception as e:
        traceback.print_exc()
        return JsonResponse({"status": False, "message": str(e)})


def get_machines_from_pms(request):
    """
    Get all machines from PMS_machine_info collection for the selected plant.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        machine_collection = db["PMS_machine_info"]

        # Get all machines - use distinct to get unique machine names
        all_machines = machine_collection.distinct("machine_name")

        # Also get full documents for additional info
        machines = list(
            machine_collection.find(
                {}, {"_id": 0, "machine_name": 1, "cell_id": 1, "machine_type": 1}
            ).sort("machine_name", 1)
        )

        machine_list = []
        # Use machines from the full documents
        for m in machines:
            machine_name = m.get("machine_name", "")
            cell_id = m.get("cell_id", "")
            machine_type = m.get("machine_type", "")

            if machine_name:
                machine_list.append(
                    {
                        "machine_id": machine_name,
                        "machine_name": machine_name,
                        "cell_id": cell_id,
                        "machine_type": machine_type,
                        "display_name": machine_name,
                    }
                )

        # If no machines found with full documents, use distinct
        if not machine_list and all_machines:
            for machine_name in all_machines:
                if machine_name:
                    machine_list.append(
                        {
                            "machine_id": machine_name,
                            "machine_name": machine_name,
                            "cell_id": "",
                            "machine_type": "",
                            "display_name": machine_name,
                        }
                    )

        return JsonResponse(
            {"status": True, "machines": machine_list, "total": len(machine_list)}
        )

    except Exception as e:
        traceback.print_exc()
        return JsonResponse({"status": False, "message": str(e)})


@require_POST
def save_daily_plan(request):
    """Save Daily Plan."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        data = json.loads(request.body.decode("utf-8"))

        part_no = data.get("part_no", "")
        machine = data.get("machine", "")
        schedule_qty = data.get("schedule_qty", 0)
        output_per_day = data.get("output_per_day", 0)
        total_qty = data.get("total_qty", 0)

        today_str = datetime.now().strftime("%Y-%m-%d")

        print(
            f"💾 Saving: part_no='{part_no}', machine='{machine}', date='{today_str}'"
        )

        daily_plan_collection = db["PMS_daily_planning"]

        # ✅ FIXED CHECK
        existing = daily_plan_collection.find_one(
            {"plan_date": today_str, "part_no": part_no, "machine": machine}
        )

        if existing:
            daily_plan_collection.update_one(
                {"_id": existing["_id"]},
                {
                    "$set": {
                        "schedule_qty": int(schedule_qty),
                        "output_per_day": int(output_per_day),
                        "total_qty": int(total_qty),
                        "updated_at": datetime.now(),
                    }
                },
            )

            return JsonResponse(
                {"status": True, "message": "Daily plan updated successfully"}
            )

        daily_plan_doc = {
            "plan_date": today_str,  # 🔥 MAIN FIX
            "part_no": part_no,
            "machine": machine,
            "schedule_qty": int(schedule_qty),
            "output_per_day": int(output_per_day),
            "total_qty": int(total_qty),
            "created_at": datetime.now(),
            "plant_code": plant_code,
        }

        daily_plan_collection.insert_one(daily_plan_doc)

        return JsonResponse(
            {"status": True, "message": "Daily plan saved successfully"}
        )

    except Exception as e:
        traceback.print_exc()
        return JsonResponse({"status": False, "message": str(e)})


def get_daily_plan_entries(request):
    """Get Daily Plan Entries."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        date_param = (request.GET.get("date") or "").strip()
        month_param = (request.GET.get("month") or "").strip().upper()

        # Target date defaults to today
        if date_param:
            target_date = datetime.strptime(date_param, "%Y-%m-%d")
        else:
            target_date = datetime.now()
            date_param = target_date.strftime("%Y-%m-%d")

        target_year = target_date.year

        planning_collection = db["PMS_timing_sprocket_planning"]

        # Prefer requested month for requested/target year; else latest upload
        planning_doc = None
        if month_param:
            planning_doc = planning_collection.find_one(
                {"planning_month": month_param, "planning_year": target_year},
                sort=[("uploaded_at", -1)],
            )
        if not planning_doc:
            planning_doc = planning_collection.find_one(sort=[("uploaded_at", -1)])

        if not planning_doc:
            return JsonResponse({"status": True, "entries": [], "total": 0})

        base_entries = _extract_daily_entries_from_rows(
            planning_doc.get("data", []), target_date
        )
        entries = []
        for e in base_entries:
            entries.append(
                {
                    "_id": f"{e['plan_date']}|{e['part_no']}|{e['machine']}",
                    "date": e["plan_date"],
                    **e,
                }
            )

        # Keep PMS_daily_planning in sync for WIP dashboard charts
        _sync_daily_planning_for_date(
            db, plant_code, target_date, planning_doc.get("data", [])
        )

        return JsonResponse({"status": True, "entries": entries, "total": len(entries)})

    except Exception as e:
        traceback.print_exc()
        return JsonResponse({"status": False, "message": str(e)})


@require_POST
def update_daily_plan_machine(request):  # pylint: disable=too-many-statements
    """
    Update machine in an existing daily plan row.
    Used by Edit Machine popup in Daily Plan tab.
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)
    daily_plan_collection = db["PMS_daily_planning"]
    planning_collection = db["PMS_timing_sprocket_planning"]
    history_collection = db["PMS_daily_plan_machine_edit_log"]

    try:
        payload = json.loads(request.body.decode("utf-8"))
        entry_id = (payload.get("entry_id") or "").strip()
        new_machine = (payload.get("new_machine") or "").strip()

        if not entry_id or not new_machine:
            return JsonResponse(
                {"status": False, "message": "entry_id and new_machine required"}
            )

        edited_by_id = request.session.get("employee_code", "")
        edited_by_name = request.session.get("employee_name", "")

        def write_history(plan_date, part_no, old_machine, current_machine, source):
            """Write History."""
            history_collection.insert_one(
                {
                    "entry_id": entry_id,
                    "plan_date": plan_date,
                    "part_no": part_no,
                    "old_machine": old_machine,
                    "new_machine": current_machine,
                    "edited_at": datetime.now(),
                    "edited_by_id": edited_by_id,
                    "edited_by_name": edited_by_name,
                    "plant_code": plant_code,
                    "source": source,
                }
            )

        # 1) Support legacy daily-plan ObjectId row update
        if ObjectId.is_valid(entry_id):
            existing = daily_plan_collection.find_one({"_id": ObjectId(entry_id)})
            if not existing:
                return JsonResponse(
                    {"status": False, "message": "Daily plan row not found"}
                )

            old_machine = str(existing.get("machine", "")).strip()
            update_result = daily_plan_collection.update_one(
                {"_id": ObjectId(entry_id)},
                {"$set": {"machine": new_machine, "updated_at": datetime.now()}},
            )
            if update_result.matched_count == 0:
                return JsonResponse(
                    {"status": False, "message": "Daily plan row not found"}
                )
            write_history(
                existing.get("plan_date", ""),
                str(existing.get("part_no", "")).strip(),
                old_machine,
                new_machine,
                "daily_plan",
            )
            return JsonResponse(
                {"status": True, "message": "Machine updated successfully"}
            )

        # 2) Support uploaded-planning synthetic id: YYYY-MM-DD|PART|MACHINE
        parts = entry_id.split("|", 2)
        if len(parts) != 3:
            return JsonResponse({"status": False, "message": "Invalid row id format"})

        target_date_str, part_no, old_machine = [p.strip() for p in parts]
        try:
            target_date = datetime.strptime(target_date_str, "%Y-%m-%d")
        except ValueError:
            return JsonResponse({"status": False, "message": "Invalid row date in id"})

        target_day = target_date.day
        target_month_title = target_date.strftime("%b").title()
        target_month = target_date.strftime("%b").upper()
        target_year = target_date.year

        planning_doc = planning_collection.find_one(
            {"planning_month": target_month, "planning_year": target_year},
            sort=[("uploaded_at", -1)],
        )
        if not planning_doc:
            planning_doc = planning_collection.find_one(sort=[("uploaded_at", -1)])
        if not planning_doc:
            return JsonResponse({"status": False, "message": "Planning data not found"})

        data_rows = planning_doc.get("data", [])
        updated = False

        for row in data_rows:
            row_part_no = (
                row.get("Planned_Part_No")
                or row.get("Part_No")
                or row.get("Project")
                or ""
            )
            row_machine = (
                row.get("Machine_Number")
                or row.get("Machine_ID")
                or row.get("Customer")
                or ""
            )

            row_part_no = str(row_part_no).strip()
            row_machine = str(row_machine).strip()

            if row_part_no.upper() != part_no.upper():
                continue
            if row_machine.upper() != old_machine.upper():
                continue

            date_values = row.get("Date_Values", {}) or {}
            dates_list = row.get("Dates", []) or []

            is_planned_for_target = False
            if str(target_day) in date_values or target_day in date_values:
                is_planned_for_target = True
            elif f"{target_day:02d}-{target_month_title}" in date_values:
                is_planned_for_target = True
            else:
                for date_item in dates_list:
                    date_str = str(date_item).strip()
                    if str(target_day) == date_str.split("-", maxsplit=1)[0]:
                        is_planned_for_target = True
                        break

            if not is_planned_for_target:
                continue

            if "Machine_Number" in row:
                row["Machine_Number"] = new_machine
            elif "Machine_ID" in row:
                row["Machine_ID"] = new_machine
            else:
                row["Customer"] = new_machine

            updated = True
            break

        if not updated:
            return JsonResponse(
                {"status": False, "message": "Matching planning row not found"}
            )

        planning_collection.update_one(
            {"_id": planning_doc["_id"]},
            {"$set": {"data": data_rows, "updated_at": datetime.now()}},
        )

        # Keep PMS_daily_planning aligned for this date after machine switch
        try:
            _sync_daily_planning_for_date(
                db, plant_code, target_date, planning_doc.get("data", [])
            )
        except Exception:
            log_traceability(
                request, level=2, message="Error occurred while syncing daily planning"
            )

        write_history(
            target_date_str,
            part_no,
            old_machine,
            new_machine,
            "uploaded_planning",
        )

        return JsonResponse({"status": True, "message": "Machine updated successfully"})
    except Exception as e:
        return JsonResponse({"status": False, "message": str(e)})


def get_daily_plan_machine_edit_history(request):
    """Get Daily Plan Machine Edit History."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)
    history_collection = db["PMS_daily_plan_machine_edit_log"]

    try:
        entry_id = (request.GET.get("entry_id") or "").strip()
        part_no = (request.GET.get("part_no") or "").strip()
        plan_date = (request.GET.get("plan_date") or "").strip()

        query = {"plant_code": plant_code}
        # Stable lookup first: part + date (entry_id changes when machine changes)
        if part_no:
            query["part_no"] = part_no
        if plan_date:
            query["plan_date"] = plan_date
        # Fallback only when part/date not provided
        if entry_id and "part_no" not in query and "plan_date" not in query:
            query["entry_id"] = entry_id

        rows = list(history_collection.find(query).sort("edited_at", -1).limit(200))
        for row in rows:
            row["_id"] = str(row.get("_id"))
            row["edited_at"] = (
                row.get("edited_at").strftime("%Y-%m-%d %H:%M:%S")
                if row.get("edited_at")
                else "-"
            )

        return JsonResponse({"status": True, "rows": rows})
    except Exception as e:
        return JsonResponse({"status": False, "message": str(e)})
