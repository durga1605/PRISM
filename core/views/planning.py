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

        query = {}
        if planning_month:
            query["planning_month"] = planning_month.upper()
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
        import traceback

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

        query = {}
        if planning_month:
            query["planning_month"] = planning_month.upper()
        if planning_year:
            query["planning_year"] = int(planning_year)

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


def get_today_planned_parts(request):
    """
    Get planned part numbers for a specific date or month (defaults to today).
    Reads the Excel date columns (1,2,3...31) and finds parts planned for the given date/month.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        # Get date and month from request
        date_param = request.GET.get("date", "")
        planning_month = request.GET.get("month", "")
        planning_year = request.GET.get("year", "")

        # Check if only month is provided (no specific date)
        month_only = bool(planning_month and not date_param)

        # Parse the date or use today
        if date_param:
            try:
                target_date = datetime.strptime(date_param, "%Y-%m-%d")
            except ValueError:
                target_date = datetime.now()
        else:
            target_date = datetime.now()

        target_day = target_date.day
        target_date_str = target_date.strftime("%Y-%m-%d")

        query = {}
        if planning_month:
            query["planning_month"] = planning_month.upper()
        if planning_year:
            query["planning_year"] = int(planning_year)

        planning_collection = db["PMS_timing_sprocket_planning"]

        # Get the most recent planning data
        plan = planning_collection.find_one(query, sort=[("uploaded_at", -1)])

        if not plan:
            return JsonResponse(
                {
                    "status": True,
                    "parts": [],
                    "date": target_date_str,
                    "day": target_day,
                    "month_only": month_only,
                    "message": "No planning data found",
                }
            )

        # Find parts planned for target date or month
        parts = []
        seen_parts = set()

        # Calculate totals
        total_qty_month = 0
        total_qty_date = 0

        for row in plan.get("data", []):
            part_no = (
                row.get("Planned_Part_No") or row.get("Part_No") or row.get("Project")
            )
            machine = (
                row.get("Machine_Number")
                or row.get("Machine_ID")
                or row.get("Customer", "")
            )
            schedule_qty = row.get("Schedule_Qty") or row.get("Scheduled_Qty") or 0
            output_per_day = (
                row.get("Output_Per_Day") or row.get("planned_qty_per_day") or 0
            )
            total_qty = row.get("Total_Qty") or row.get("total_planned_qty") or 0

            # Add to monthly total (use output_per_day as daily planned qty)
            try:
                output_val = int(output_per_day) if output_per_day else 0
                total_qty_month += output_val
            except (ValueError, TypeError):
                pass

            # For month-only filter, include all parts in that month
            if month_only:
                if part_no and str(part_no).strip():
                    part_str = str(part_no).strip()
                    if part_str not in seen_parts:
                        seen_parts.add(part_str)
                        parts.append(
                            {
                                "part_no": part_str,
                                "machine": str(machine).strip() if machine else "",
                                "schedule_qty": (
                                    int(schedule_qty) if schedule_qty else 0
                                ),
                                "output_per_day": (
                                    int(output_per_day) if output_per_day else 0
                                ),
                                "total_qty": int(total_qty) if total_qty else 0,
                            }
                        )
            else:
                # For specific date, check if that date is planned
                # Get dates array - check if target date is in the dates list
                dates_list = row.get("Dates", [])

                # Check if target day is in the dates list (could be int or string)
                target_in_dates = False
                if dates_list:
                    target_in_dates = target_day in dates_list or str(target_day) in [
                        str(d) for d in dates_list
                    ]

                # Also check numeric columns in the row
                if not target_in_dates:
                    date_cols = [
                        int(c)
                        for c in row.keys()
                        if str(c).isdigit() and 1 <= int(str(c)) <= 31
                    ]
                    if target_day in date_cols:
                        target_in_dates = True

                if part_no and target_in_dates:
                    # Add to date-specific total
                    try:
                        output_val = int(output_per_day) if output_per_day else 0
                        total_qty_date += output_val
                    except (ValueError, TypeError):
                        pass

                    part_str = str(part_no).strip()
                    if part_str not in seen_parts:
                        seen_parts.add(part_str)
                        parts.append(
                            {
                                "part_no": part_str,
                                "machine": str(machine).strip() if machine else "",
                                "schedule_qty": (
                                    int(schedule_qty) if schedule_qty else 0
                                ),
                                "output_per_day": (
                                    int(output_per_day) if output_per_day else 0
                                ),
                                "total_qty": int(total_qty) if total_qty else 0,
                            }
                        )

        # Get saved daily plans for the same month/date to know which parts are already saved
        saved_parts = []
        try:
            daily_planning_collection = db["PMS_daily_planning"]
            saved_query = {}
            if planning_month:
                saved_query["planning_month"] = planning_month.upper()
            if planning_year:
                saved_query["planning_year"] = int(planning_year)
            if date_param:
                saved_query["plan_date"] = target_date_str

            saved_plans = list(daily_planning_collection.find(saved_query))
            saved_parts = [
                plan.get("part_no", "") for plan in saved_plans if plan.get("part_no")
            ]
        except Exception as e:
            saved_parts = []
            print(f"Error fetching saved parts: {e}")

        return JsonResponse(
            {
                "status": True,
                "parts": parts,
                "date": target_date_str,
                "day": target_day,
                "month": plan.get("planning_month", ""),
                "year": plan.get("planning_year", ""),
                "month_only": month_only,
                "total_count": len(parts),
                "saved_parts": saved_parts,
                "total_qty_month": total_qty_month,
                "total_qty_date": total_qty_date,
            }
        )

    except Exception as e:
        import traceback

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
        import traceback

        traceback.print_exc()
        return JsonResponse({"status": False, "message": str(e)})


@require_POST
def save_daily_plan(request):
    """
    Save the daily plan entry when user selects a machine and clicks Update.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        import json

        data = json.loads(request.body.decode("utf-8"))

        part_no = data.get("part_no", "")
        machine = data.get("machine", "")
        schedule_qty = data.get("schedule_qty", 0)
        output_per_day = data.get("output_per_day", 0)
        total_qty = data.get("total_qty", 0)
        planning_month = data.get("planning_month", "")
        planning_year = data.get("planning_year", datetime.now().year)

        if not part_no or not machine:
            return JsonResponse(
                {"status": False, "message": "Part No and Machine are required"}
            )

        # Get today's date
        today = datetime.now()

        # Create or update daily plan collection
        daily_plan_collection = db["PMS_daily_planning"]

        # Check if entry exists for today, part_no, machine
        existing = daily_plan_collection.find_one(
            {"date": today.strftime("%Y-%m-%d"), "part_no": part_no, "machine": machine}
        )

        if existing:
            # Update existing entry
            daily_plan_collection.update_one(
                {"_id": existing["_id"]},
                {
                    "$set": {
                        "schedule_qty": int(schedule_qty),
                        "output_per_day": int(output_per_day),
                        "total_qty": int(total_qty),
                        "updated_at": datetime.now(),
                        "updated_by": request.session.get("employee_name", "Unknown"),
                    }
                },
            )
            return JsonResponse(
                {
                    "status": True,
                    "message": "Daily plan updated successfully",
                    "id": str(existing["_id"]),
                }
            )
        else:
            # Create new entry
            daily_plan_doc = {
                "date": today.strftime("%Y-%m-%d"),
                "planning_month": (
                    planning_month.upper()
                    if planning_month
                    else today.strftime("%b").upper()
                ),
                "planning_year": int(planning_year) if planning_year else today.year,
                "part_no": part_no,
                "machine": machine,
                "schedule_qty": int(schedule_qty) if schedule_qty else 0,
                "output_per_day": int(output_per_day) if output_per_day else 0,
                "total_qty": int(total_qty) if total_qty else 0,
                "created_at": datetime.now(),
                "created_by": request.session.get("employee_name", "Unknown"),
                "plant_code": plant_code,
            }

            result = daily_plan_collection.insert_one(daily_plan_doc)
            return JsonResponse(
                {
                    "status": True,
                    "message": "Daily plan saved successfully",
                    "id": str(result.inserted_id),
                }
            )

    except Exception as e:
        import traceback

        traceback.print_exc()
        return JsonResponse({"status": False, "message": str(e)})


def get_daily_plan_entries(request):
    """
    Get daily plan entries with optional date and month filtering.
    """
    db = plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        return JsonResponse({"status": False, "message": "Session expired"})

    db = get_db_connection_machine(plant_code)

    try:
        # Get filter parameters
        date_param = request.GET.get("date", "")
        month_param = request.GET.get("month", "")

        daily_plan_collection = db["PMS_daily_planning"]

        # Build query based on filters
        query = {}

        if date_param:
            query["date"] = date_param
        elif not month_param:
            # Default to today if no filters
            query["date"] = datetime.now().strftime("%Y-%m-%d")

        if month_param:
            query["planning_month"] = month_param.upper()

        entries = list(daily_plan_collection.find(query).sort("created_at", -1))

        for entry in entries:
            entry["_id"] = str(entry.pop("_id"))

        return JsonResponse({"status": True, "entries": entries, "total": len(entries)})

    except Exception as e:
        import traceback

        traceback.print_exc()
        return JsonResponse({"status": False, "message": str(e)})
