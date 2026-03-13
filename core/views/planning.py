"""
Views for Timing Sprocket Capacity Planning module.
Handles Excel upload, processing, and data visualization.
"""

import pandas as pd
import json
import traceback
from datetime import datetime
from bson import ObjectId
from django.http import JsonResponse
from django.shortcuts import render, redirect
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from django.core.files.storage import FileSystemStorage
from django.conf import settings
import os

from core.mongo_connection import get_db_connection_machine
from core.utils import log_event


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

        # Read Excel file
        try:
            # Try to read all sheets from the Excel file
            excel_file = pd.ExcelFile(file_path)
            sheet_names = excel_file.sheet_names

            # Process the first sheet or the main planning sheet
            df = pd.read_excel(
                file_path, sheet_name=sheet_names[0] if sheet_names else 0
            )

            # Clean column names (remove extra spaces)
            df.columns = df.columns.str.strip()

            # Get the planning month/year from the request or extract from filename
            planning_month = request.POST.get("planning_month", "")
            planning_year = request.POST.get("planning_year", "")

            # Extract month and year from filename if not provided
            if not planning_month or not planning_year:
                # Try to extract from filename (e.g., "Timing sprocket capacity planning -JAN-2026")
                import re

                match = re.search(r"([A-Za-z]+)-(\d{4})", uploaded_file.name)
                if match:
                    planning_month = match.group(1).upper()
                    planning_year = match.group(2)
                else:
                    planning_month = datetime.now().strftime("%b").upper()
                    planning_year = datetime.now().year

        except Exception as e:
            return JsonResponse(
                {"status": False, "message": f"Error reading Excel file: {str(e)}"}
            )

        # Process the data
        planning_data = process_planning_data(df, planning_month, planning_year)

        if not planning_data:
            return JsonResponse(
                {"status": False, "message": "No valid data found in the Excel file"}
            )

        # Store in MongoDB
        planning_collection = db["PMS_timing_sprocket_planning"]

        # Create document with metadata
        planning_document = {
            "filename": uploaded_file.name,
            "planning_month": planning_month,
            "planning_year": int(planning_year),
            "uploaded_at": datetime.now(),
            "uploaded_by": request.session.get("employee_name", "Unknown"),
            "total_rows": len(planning_data),
            "data": planning_data,
            "sheet_names": sheet_names,
            "status": "processed",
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
                "month": planning_month,
                "year": planning_year,
            }
        )

    except Exception as e:
        traceback.print_exc()
        return JsonResponse(
            {"status": False, "message": f"Error processing file: {str(e)}"}
        )


def process_planning_data(df, planning_month, planning_year):
    """
    Process and validate the planning data from DataFrame.
    """
    processed_data = []

    # Expected columns for timing sprocket capacity planning
    # Adjust based on actual Excel structure
    expected_columns = [
        "Date",
        "Day",
        "Shift",
        "Machine_ID",
        "Machine_Name",
        "Part_No",
        "Part_Name",
        "Target_Qty",
        "Actual_Qty",
        "Efficiency",
        "Status",
    ]

    # Try to match columns (case-insensitive)
    column_mapping = {}
    for col in df.columns:
        col_lower = col.lower().strip()
        for expected in expected_columns:
            if expected.lower() in col_lower:
                column_mapping[col] = expected
                break

    # If no mapping found, use the columns as-is
    if not column_mapping:
        column_mapping = {col: col for col in df.columns}

    # Process each row
    for index, row in df.iterrows():
        try:
            # Skip empty rows
            if row.isna().all():
                continue

            # Create record
            record = {
                "row_number": index + 1,
                "planning_month": planning_month,
                "planning_year": planning_year,
            }

            # Map columns to expected fields
            for original_col, expected_col in column_mapping.items():
                value = row[original_col]

                # Handle NaN values
                if pd.isna(value):
                    value = None
                elif isinstance(value, (int, float)):
                    if expected_col in ["Target_Qty", "Actual_Qty"]:
                        value = int(value) if not pd.isna(value) else 0
                    elif expected_col == "Efficiency":
                        value = round(float(value), 2) if not pd.isna(value) else 0.0
                    else:
                        value = value
                else:
                    value = str(value).strip() if value else ""

                record[expected_col] = value

            # Add computed fields
            if record.get("Target_Qty") and record.get("Actual_Qty"):
                if record["Target_Qty"] > 0:
                    record["achievement_percentage"] = round(
                        (record["Actual_Qty"] / record["Target_Qty"]) * 100, 2
                    )
                else:
                    record["achievement_percentage"] = 0

            # Determine status based on achievement
            achievement = record.get("achievement_percentage", 0)
            if achievement >= 100:
                record["performance_status"] = "Completed"
            elif achievement >= 80:
                record["performance_status"] = "In Progress"
            else:
                record["performance_status"] = "Pending"

            processed_data.append(record)

        except Exception as e:
            print(f"Error processing row {index}: {str(e)}")
            continue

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
    from django.http import HttpResponse

    try:
        # Create a DataFrame with the expected columns
        columns = [
            "Date",
            "Day",
            "Shift",
            "Machine_ID",
            "Machine_Name",
            "Part_No",
            "Part_Name",
            "Target_Qty",
            "Actual_Qty",
            "Efficiency",
            "Status",
        ]

        # Create sample data
        sample_data = []
        for i in range(1, 6):  # 5 sample rows
            sample_data.append(
                {
                    "Date": f"2026-01-{i:02d}",
                    "Day": (
                        ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"][i - 1]
                        if i <= 5
                        else "Monday"
                    ),
                    "Shift": "A",
                    "Machine_ID": f"MC{100+i}",
                    "Machine_Name": f"Machine {i}",
                    "Part_No": f"P{i:03d}",
                    "Part_Name": f"Part {i}",
                    "Target_Qty": 100 * i,
                    "Actual_Qty": 0,
                    "Efficiency": 0.0,
                    "Status": "Pending",
                }
            )

        df = pd.DataFrame(sample_data, columns=columns)

        # Create Excel response
        response = HttpResponse(
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = (
            'attachment; filename="planning_template.xlsx"'
        )

        # Write to Excel
        with pd.ExcelWriter(response, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="Planning")

        return response

    except Exception as e:
        messages.error(request, f"Error generating template: {str(e)}")
        return redirect("planning_view")
