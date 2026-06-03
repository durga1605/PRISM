"""Package/module `core.backup.planning`."""

import pandas as pd
import json
import traceback
import calendar
from datetime import datetime
from bson import ObjectId
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render, redirect
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from django.core.files.storage import FileSystemStorage
from django.conf import settings
import os
import re

from core.mongo_connection import get_db_connection_machine
from core.utils import log_event

from ..components.excel_parser import (
    parse_planning_file,
    read_excel_file,
    parse_planning_data,
    get_clean_datatable_data,
)
from ..components.planning_parser import (
    parse_machine_planning_file,
)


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
def upload_planning_file(request):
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

        # Validate file extension
        if not uploaded_file.name.endswith((".xlsx", ".xls")):
            return JsonResponse(
                {
                    "status": False,
                    "message": "Please upload a valid Excel file (.xlsx or .xls)",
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
            # Try to extract from filename (e.g., "Timing sprocket capacity planning -JAN-2026")
            match = re.search(r"([A-Za-z]+)-(\d{4})", uploaded_file.name)
            if match:
                planning_month = match.group(1).upper()
                planning_year = match.group(2)
            else:
                planning_month = datetime.now().strftime("%b").upper()
                planning_year = datetime.now().year

        # Convert planning_year to int if it's a string
        if planning_year:
            try:
                planning_year = int(planning_year)
            except (ValueError, TypeError):
                planning_year = datetime.now().year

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
                        "message": "No valid data found in the Excel file. Please check the file format.",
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

        # Store in MongoDB
        planning_collection = db["PMS_timing_sprocket_planning"]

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
        }

        # Insert into MongoDB
        result = planning_collection.insert_one(planning_document)
        planning_id = str(result.inserted_id)

        # Clean up temporary file
        if os.path.exists(file_path):
            os.remove(file_path)

        return JsonResponse(
            {
                "status": True,
                "message": "File uploaded and processed successfully",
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
        except:
            scheduled_qty = 0

        try:
            planned_qty = int(planned_qty)
        except:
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
        from bson import ObjectId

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
        from bson import ObjectId

        obj_id = ObjectId(planning_id)

        result = planning_collection.delete_one({"_id": obj_id})

        if result.deleted_count > 0:
            return JsonResponse(
                {"status": True, "message": "Planning data deleted successfully"}
            )
        else:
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

        from bson import ObjectId

        obj_id = ObjectId(planning_id)

        # Update the specific field in the data array
        update_field = f"data.{row_number - 1}.{field_name}"

        result = planning_collection.update_one(
            {"_id": obj_id}, {"$set": {update_field: field_value}}
        )

        if result.modified_count > 0:
            return JsonResponse({"status": True, "message": "Updated successfully"})
        else:
            return JsonResponse({"status": False, "message": "Update failed"})

    except Exception as e:
        return JsonResponse({"status": False, "message": str(e)})


def get_planning_filter(request):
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

        query = {}

        if planning_month:
            query["planning_month"] = planning_month.upper()
        if planning_year:
            query["planning_year"] = int(planning_year)

        planning_collection = db["PMS_timing_sprocket_planning"]

        # Find matching documents
        plans = list(planning_collection.find(query).sort("uploaded_at", -1))

        # Filter data within documents if needed
        filtered_data = []
        for plan in plans:
            plan["_id"] = str(plan["_id"])
            data = plan.get("data", [])

            # Apply sub-filters
            if machine_id or part_no:
                filtered_rows = []
                for row in data:
                    if machine_id and row.get("Machine_ID") != machine_id:
                        continue
                    if part_no and row.get("Part_No") != part_no:
                        continue
                    filtered_rows.append(row)
                plan["data"] = filtered_rows

            filtered_data.append(plan)

        return JsonResponse({"status": True, "data": filtered_data})

    except Exception as e:
        return JsonResponse({"status": False, "message": str(e)})


def download_planning_template(request):
    """
    Download a blank planning template Excel file.
    """

    try:
        # Excel columns exactly like the template
        columns = [
            "Part No",
            "Customer",
            "Scheduled qty",
            "Machine",
            "Target / Day",
        ]

        # Create empty dataframe (blank template)
        df = pd.DataFrame(columns=columns)

        # Excel response
        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = (
            'attachment; filename="planning_template.xlsx"'
        )

        # Write Excel
        with pd.ExcelWriter(response, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="Planning")

        return response

    except Exception as e:
        messages.error(request, f"Error generating template: {str(e)}")
        return redirect("planning_view")
