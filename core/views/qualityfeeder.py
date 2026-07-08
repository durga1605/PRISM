"""Package/module `core.views.qualityfeeder`."""

import calendar
import json
import traceback
from datetime import date, datetime, timedelta

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.Callbapi import call_bapi
from core.mongo_connection import get_db_connection_machine


def quality_feeder(request):
    """Quality Feeder."""
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    # Default to current month
    today = date.today()
    start_date = datetime(today.year, today.month, 1)
    last_day = calendar.monthrange(today.year, today.month)[1]
    end_date = datetime(today.year, today.month, last_day, 23, 59, 59)

    filters = {"timestamp": {"$gte": start_date, "$lte": end_date}}

    # Get data with descending order
    data = list(db["Quality_Feeder"].find(filters, {"_id": 0}).sort("timestamp", -1))

    # Convert timestamp for template
    for item in data:
        if isinstance(item.get("timestamp"), datetime):
            item["timestamp"] = item["timestamp"].strftime("%Y-%m-%d %H:%M:%S")

    return render(
        request,
        "Quality/qualityfeeder.html",
        {
            "wipreport": data,
            "start_date": start_date.strftime("%Y-%m-%d"),
            "end_date": end_date.strftime("%Y-%m-%d"),
        },
    )


def qualityfeeder_filter(request):
    """Qualityfeeder Filter."""
    if request.method == "POST":
        plant_code = request.session.get("plant_code")
        if not plant_code:
            messages.error(request, "Your session has expired. Please log in again.")
            return redirect("signin")

        db = get_db_connection_machine(plant_code)
        collection = db["Quality_Feeder"]

        filters = {}
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")
        work_order = request.POST.get("work_order")

        # Handle date filtering
        if start_date or end_date:
            date_filter = {}
            if start_date:
                start_dt = datetime.strptime(start_date, "%Y-%m-%d")
                # Set to beginning of the day
                start_dt = start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
                date_filter["$gte"] = start_dt
            if end_date:
                end_dt = datetime.strptime(end_date, "%Y-%m-%d")
                # Set to end of the day
                end_dt = end_dt.replace(
                    hour=23, minute=59, second=59, microsecond=999999
                )
                date_filter["$lte"] = end_dt
            filters["timestamp"] = date_filter

        if work_order:
            filters["work_order"] = work_order

        data = list(collection.find(filters, {"_id": 0}))
        for item in data:
            if isinstance(item.get("timestamp"), datetime):
                item["timestamp"] = item["timestamp"].strftime("%Y-%m-%d %H:%M:%S")
        return JsonResponse({"wipreport": data})
    else:
        return JsonResponse({"error": "Invalid request"}, status=400)


def approve_workorder(request):
    """Approve Workorder."""
    try:
        if request.method == "POST":
            print(request.POST, "qqqqqqqqqqqqqqqqqqqq")
            plant_code = request.session.get("plant_code")
            if not plant_code:
                return JsonResponse(
                    {"error": "Your session has expired. Please log in again."},
                    status=400,
                )

            # Get data from the request
            work_order = request.POST.get("work_order")
            wo_qty = request.POST.get("wo_qty")
            machine_id = request.POST.get("machine_id")
            plant = request.POST.get("plant")
            material = request.POST.get("material")
            date = request.POST.get("date")
            rejected_count = request.POST.get("rejected_count", 0)
            partial_qty = request.POST.get("partial_qty", 0)
            rework_count = request.POST.get("rework_count", 0)
            rejection_qty = request.POST.get("rejection_qty", 0)

            # Validate required fields
            if not all([work_order, plant, material, date]):
                return JsonResponse({"error": "Missing required fields"}, status=400)

            employee_code = request.session.get("employee_name", "Unknown")

            # Connect to the database
            db = get_db_connection_machine(plant_code)
            collection = db["PCB_Trace"]  # Change to your PCB Trace collection name

            # Update existing PCB Trace document
            pcb_trace_filter = {
                "work_order": work_order,
                "machine_id": machine_id,
                "sap_plant_code": plant,
            }
            pcb_trace_update = {
                "$set": {
                    "wo_qty": int(wo_qty),
                    "partial_qty": int(partial_qty),
                    "rework_count": int(rework_count),
                    "rejected_count": int(rejection_qty),
                    "approval_timestamp": datetime.now(),
                    "approved_by": employee_code,
                }
            }
            print(pcb_trace_filter, pcb_trace_update, "ppppppppppppppppppppp")
            result = collection.update_one(pcb_trace_filter, pcb_trace_update)

            # Optionally update the Quality_Feeder collection to mark as approved
            quality_collection = db["Quality_Feeder"]
            quality_collection.update_one(
                {"work_order": work_order},
                {
                    "$set": {
                        "status": "Approved",
                        "approved_at": datetime.now(),
                        "rework_count": int(rework_count),
                        "rejected_count": int(rejected_count),
                        "rejection_by_qa": int(rejection_qty),
                    }
                },
            )
            print(quality_collection, "lllllllllllllllllllllllll")

            return JsonResponse(
                {
                    "message": "Work order approved successfully and saved to PCB Trace",
                    "modified_count": result.modified_count,
                }
            )
        else:
            return JsonResponse({"error": "Invalid request method"}, status=400)
    except Exception as e:
        return JsonResponse({"error": f"Server error: {str(e)}"}, status=500)


# def approve_workorder(request):
#     """
#     View to approve a work order and send data to SAP BAPI.
#     """
#     try:
#         # Collect data from POST request
#         work_order = request.POST.get("work_order")
#         plant = request.POST.get("plant")
#         material = request.POST.get("material")
#         date_raw = request.POST.get("date")
#         date_only = date_raw[:10]
#         date_obj = datetime.strptime(date_only, "%Y-%m-%d")
#         date = date_obj.strftime("%Y%m%d")
#         description = request.POST.get("description")
#         ok_qty = request.POST.get("ok_qty")
#         rejected_qty = request.POST.get("rejected_qty")
#         cflag = "X"

#         # print(
#         #     "Received data:",
#         #     work_order,
#         #     plant,
#         #     material,
#         #     date,
#         #     description,
#         #     ok_qty,
#         #     rejected_qty,
#         # )

#         if not work_order or not plant:
#             return JsonResponse({"error": "Missing required data"}, status=400)

#         # Build INPUT structure
#         # print(date, "dateeeeeeeeeeeeeeeeeeeeee")
#         bapi_params = {
#             "INPUT": {
#                 "WERKS": plant,
#                 "CFLAG": cflag,
#             },
#             "IT_DATA": [
#                 {
#                     "WERKS": plant,
#                     "MATNR": material,
#                     "DATUM": date,
#                     "WONUM": work_order,
#                     "LABST": ok_qty,
#                     "INSME": rejected_qty,
#                     "SPEME": "0",
#                     "LABST1": "0",
#                     "INSME1": "0",
#                     "SPEME1": "0",
#                     "BWART": "",
#                     "REASN": "",
#                     "BWART1": "",
#                     "REASN1": "",
#                     "REASN2": "",
#                     "DATUM1": date.replace("-", ""),
#                     "MAKTX": description,
#                     "BISMT": "",
#                     "LGORT": "",
#                     "SMDEF": "",
#                     "SMCAU": "",
#                 }
#             ],
#         }

#         # print("BAPI Parameters:", bapi_params)

#         # Call BAPI
#         bapi_response = call_bapi("ZBAPI_WO_QUALITY_MOVEMENTS", bapi_params)
#         print(bapi_response, "repomseeeeeeeeeeeeee")
#         # print("BAPI Response:", bapi_response)

#         if bapi_response.get("status"):
#             data = bapi_response.get("data", {})
#             imp_return = data.get("RETURN", {})
#             if imp_return.get("TYPE") == "E":
#                 return JsonResponse({"error": imp_return.get("MESSAGE")}, status=500)

#             # Success
#             return JsonResponse(
#                 {
#                     "message": "Approval sent to SAP successfully.",
#                     "docno": data.get("LS_DOCNO1"),
#                     "sap_response": data,
#                 }
#             )

#         else:
#             return JsonResponse({"error": str(bapi_response.get("data"))}, status=500)

#     except Exception as e:
#         traceback.print_exc()
#         return JsonResponse({"error": f"Server error: {str(e)}"}, status=500)
