"""
Views for handling packing operations in the Traceability application.

Provides endpoints for displaying packing page and adding packing details.
"""

import json
import logging
import socket
import traceback

from bson import ObjectId
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse

from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability
from core.views.logs import PMS_logs
from PMS import settings

from .mainviews import mongo_login_required


@mongo_login_required
def packing(request):
    """
    Render the packing page with the list of available processes.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["PMS_project"]
    data = [
        {"$project": {"_id": 0, "process_id": {"$toString": "$_id"}, "project_name": 1}}
    ]
    try:
        process = list(collection.aggregate(data))

    except Exception as e:
        PMS_logs(
            module="Packing",
            level="ERROR",
            message=f"Failed to load packing page: {e}",
            request=request,
        )
        process = []
    return render(request, "packing/packing_inspection.html", {"process": process})


def add_packing(request):
    """
    Handle POST requests to add packing details for a process.
    Validates input and returns JSON response.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["packing"]
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            process_name = data.get("process_name")
            packings = data.get("packings")
            inspection_type = data.get("inspection_type")
            existing_process = collection.find_one({"process_name": process_name})
            if existing_process:
                PMS_logs(
                    module="Packing",
                    level="WARNING",
                    message=f"Duplicate packing process attempted: {process_name}",
                    request=request,
                    extra_data={"process_name": process_name},
                )
                log_traceability(
                    request,
                    0,
                    f"This '{process_name}' Already Exist",
                )
                return JsonResponse(
                    {
                        "status": "error",
                        "message": "Process Already Exist",
                    },
                    status=400,
                )

            if not process_name or not packings:
                PMS_logs(
                    module="Packing",
                    level="WARNING",
                    message="Add packing failed: missing required fields",
                    request=request,
                    extra_data={
                        "process_name": process_name,
                        "has_packings": bool(packings),
                    },
                )
                return JsonResponse(
                    {
                        "status": "error",
                        "message": "Process name and packing data are required.",
                    },
                    status=400,
                )

            if not isinstance(packings, list) or any(
                "type" not in p or "count" not in p for p in packings
            ):
                PMS_logs(
                    module="Packing",
                    level="WARNING",
                    message="Add packing failed: invalid packing data format",
                    request=request,
                    extra_data={"process_name": process_name, "packings": packings},
                )
                return JsonResponse(
                    {
                        "status": "error",
                        "message": "Each packing item must contain type and count.",
                    },
                    status=400,
                )

            packing_details = []
            for p in packings:
                packing_details.append(
                    {
                        "type": p.get("type"),
                        "count": p.get("count"),
                        "ip_address": p.get("ip_address", ""),
                    }
                )

            collection.insert_one(
                {
                    "process_name": process_name,
                    "inspection_type": inspection_type,
                    "packing_details": packing_details,
                }
            )
            PMS_logs(
                module="Packing",
                level="INFO",
                message=f"Packing details saved for {process_name}",
                request=request,
                extra_data={
                    "process_name": process_name,
                    "inspection_type": inspection_type,
                    "packing_count": len(packing_details),
                },
            )
            log_traceability(
                request,
                1,
                f"Success '{process_name}' Packing details saved successfully {packings}",
            )
            return JsonResponse(
                {
                    "status": "success",
                    "message": "Packing details saved successfully.",
                    "redirect_url": reverse("packing_list"),
                }
            )
        except Exception as e:
            PMS_logs(
                module="Packing",
                level="ERROR",
                message=f"Error adding packing details: {e}",
                request=request,
                extra_data={
                    "process_name": (
                        data.get("process_name") if "data" in locals() else "unknown"
                    )
                },
            )
            log_traceability(
                request,
                2,
                traceback.format_exc(),
            )
            return JsonResponse(
                {"status": "error", "message": "Invalid JSON data."}, status=400
            )
    return JsonResponse(
        {"status": "error", "message": "Invalid request method."}, status=405
    )


@mongo_login_required
def packing_list(request):
    """Render the packing list page with all packing processes."""
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["packing"]

    # Fetch all documents and add 'id' (string version of ObjectId)
    try:
        raw_processes = list(collection.find())
        for p in raw_processes:
            p["id"] = str(p["_id"])  # required for reverse URL to work

    except Exception as e:
        PMS_logs(
            module="Packing",
            level="ERROR",
            message=f"Failed to load packing list: {e}",
            request=request,
        )
        raw_processes = []

    return render(request, "packing/packing_list.html", {"processes": raw_processes})


@mongo_login_required
def view_packing_process(request, project_id):
    """Render the view for a specific packing process by project ID."""
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")
    db = get_db_connection_machine(plant_code)
    collection = db["packing"]

    try:
        # Check ObjectId validity
        if not ObjectId.is_valid(project_id):
            raise ValueError("Invalid ObjectId format")

        object_id = ObjectId(project_id)

        process = collection.find_one({"_id": object_id})
    except Exception as e:
        PMS_logs(
            module="Packing",
            level="ERROR",
            message=f"Error viewing packing process {project_id}: {e}",
            request=request,
            extra_data={"project_id": project_id},
        )
        log_traceability(
            request,
            2,
            traceback.format_exc(),
        )
        process = None

    return render(request, "packing/packing_view.html", {"process": process})


def send_to_zebra_printer(zpl_string, printer_ip, port=9100):
    """
    Send ZPL string to a Zebra printer at the specified IP and port.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.connect((printer_ip, port))
            s.sendall(zpl_string.encode("utf-8"))
    except Exception as e:
        print("Printer connection failed:", e)
        raise


def _get_printer_ip_from_packing(packing_doc, pack_type=None):
    """
    Safely extract printer IP from packing document.

    """
    if not packing_doc:
        return settings.PRINTER_IP

    details = packing_doc.get("packing_details", [])
    if not details:
        return settings.PRINTER_IP

    # If packing_type is stored in session, match it
    if pack_type:
        for item in details:
            if item.get("type", "").lower() == pack_type.lower():
                return item.get("ip_address", settings.PRINTER_IP)

    # Default → first entry
    return details[0].get("ip_address", settings.PRINTER_IP)


def reprint_for_packing(request):
    """Reprint packing labels for a selected packing record."""

    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        raise ValueError("Plant code is required for logging traceability")

    db = get_db_connection_machine(plant_code)
    collection = db["Packing_Trace"]
    packing_collection = db["packing"]

    if request.method == "POST":
        try:
            data = json.loads(request.body)
            doc = collection.find_one({"gen_label_qr": data.get("label_code")})
            if doc:
                process_name = doc.get("process_name")
                print(process_name)
            else:
                return JsonResponse({"error": "Label code not found"}, status=404)

            data_value = packing_collection.find_one({"process_name": process_name})
            count = data_value["packing_details"][0]["count"]
            print("count", count)
            created_date = doc["created_date"]
            date_of_label = created_date.strftime("%d-%m-%Y")

            # ----------------------------------------------------
            # CREATE ZPL
            # ----------------------------------------------------
            zpl_data = f"""
            ^XA
            ^PW640
            ^LL400
            ^CF0,30
            ^FO20,20^FDPART NO: {process_name}^FS
            ^FO20,60^FDDATE: {date_of_label}^FS
            ^FO20,100^FDQTY: {count}^FS
            ^FO20,140^FDSERIAL NO: ^FS
            ^FO180,140^FD{doc['gen_label_qr']}^FS
            ^FO400,20^BQN,2,4^FDLA,{doc['gen_label_qr']}^FS
            ^XZ
            """

            data_value = packing_collection.find_one({"process_name": process_name})

            if data_value and data_value.get("part_valid", False):

                teeth_count = data_value.get("teeth_count", "N/A")

                zpl_data = f"""
                        ^XA

                        ^PW800
                        ^LL1200
                        ^LH0,0

                        ^FO16,16^GB768,1168,2^FS

                        ^CF0,40

                        ^FO40,60^FDPART NAME^FS
                        ^FO300,60^FD:^FS

                        ^CF0,45
                        ^FO330,60^FDLU Sprocket Carrier {teeth_count}T^FS

                        ^CF0,40
                        ^FO40,140^FDPART NUMBER^FS
                        ^FO300,140^FD:^FS

                        ^CF0,45
                        ^FO330,140^FD{process_name}^FS

                        ^CF0,40
                        ^FO40,220^FDCUSTOMER^FS
                        ^FO300,220^FD:^FS

                        ^CF0,45
                        ^FO330,220^FDBMW^FS

                        ^CF0,40
                        ^FO40,300^FDBOX QTY^FS
                        ^FO300,300^FD:^FS

                        ^CF0,45
                        ^FO330,300^FD{count}^FS

                        ^CF0,40
                        ^FO40,380^FDDate^FS
                        ^FO300,380^FD:^FS

                        ^CF0,45
                        ^FO330,380^FD{date_of_label}^FS

                        ^CF0,40
                        ^FO40,460^FDSERIAL NUMBER:  ^FS
                        ^FO300,460^FD:^FS

                        ^CF0,45
                        ^FO330,460^FD{doc['gen_label_qr']}^FS

                        ^FO220,620^BQN,2,8
                        ^FDLA,{doc['gen_label_qr']}^FS

                        ^XZ
                        """

            packing_doc = packing_collection.find_one(
                {"process_name": {"$regex": f"^{process_name}$", "$options": "i"}}
            )

            printer_ip = _get_printer_ip_from_packing(
                packing_doc, data_value["packing_details"][0]["type"]
            )

            send_to_zebra_printer(zpl_data, printer_ip)

            PMS_logs(
                module="Packing",
                level="INFO",
                message=f"Label reprinted for {process_name}",
                request=request,
                extra_data={
                    "label_code": data.get("label_code"),
                    "process_name": process_name,
                    "printer_ip": printer_ip,
                },
            )

            return JsonResponse(
                {"success": f"Label {doc} sent to printer ({printer_ip})."}
            )

        except Exception as e:
            PMS_logs(
                module="Packing",
                level="ERROR",
                message=f"Error reprinting label: {e}",
                request=request,
                extra_data={
                    "label_code": (
                        data.get("label_code") if "data" in locals() else "unknown"
                    )
                },
            )
            logging.critical("Unexpected error: %s\n%s", str(e), traceback.format_exc())

            return JsonResponse(
                {"error": "An unexpected server error occurred."}, status=500
            )

    return JsonResponse({"error": "Invalid request method"}, status=405)
