"""Module for adding, listing machines and fetching SAP Workcenters."""

from datetime import datetime
import json
from django.shortcuts import redirect, render
from django.contrib import messages
from django.http import JsonResponse
from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required
from ..Callbapi import call_bapi
import traceback


@mongo_login_required
def add_machine(request):
    """Add Machine."""
    plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    machine_collection = db["PMS_machine_info"]
    plant_collection = db["sapplant"]
    cell_collection = db["PMS_cellmaster"]  # NEW

    plants = list(plant_collection.find({}))
    cells = list(cell_collection.find({}, {"cell_name": 1, "_id": 0}))  # NEW

    if request.method == "POST":
        serial_numbers = request.POST.getlist("serial_number[]")
        machine_names = request.POST.getlist("machine_name[]")
        machine_types = request.POST.getlist("machine_type[]")
        statuses = request.POST.getlist("status[]")
        installation_dates = request.POST.getlist("installation_date[]")
        last_maintenance_dates = request.POST.getlist("last_maintenance_date[]")
        cell_names = request.POST.getlist("cell_name[]")  # NEW

        for (
            serial_number,
            machine_name,
            machine_type,
            status,
            installation_date,
            last_maintenance_date,
            cell_name,
        ) in zip(
            serial_numbers,
            machine_names,
            machine_types,
            statuses,
            installation_dates,
            last_maintenance_dates,
            cell_names,
        ):

            if machine_collection.find_one({"serial_number": serial_number}):
                messages.error(request, f"Machine ID '{serial_number}' already exists!")
                continue

            try:
                machine_document = {
                    "serial_number": serial_number,
                    "machine_name": machine_name,
                    "machine_type": machine_type,
                    "status": status,
                    "installation_date": (
                        datetime.strptime(installation_date, "%Y-%m-%d")
                        if installation_date
                        else None
                    ),
                    "last_maintenance_date": (
                        datetime.strptime(last_maintenance_date, "%Y-%m-%d")
                        if last_maintenance_date
                        else None
                    ),
                    "cell_name": cell_name,  # NEW
                }

                machine_collection.insert_one(machine_document)

            except Exception as exc:
                messages.error(
                    request, f"Error adding machine '{serial_number}': {exc}"
                )
                continue

        return redirect("machinelist")

    return render(request, "Machine/machine.html", {"plants": plants, "cells": cells})


@mongo_login_required
def Machinelist(request):
    """
    Retrieves all machines from the database and renders the machine list page.
    """
    plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    machine_collection = db["PMS_machine_info"]
    machines = list(machine_collection.find({}))

    return render(request, "Machine/machinelist.html", {"machine": machines})


@mongo_login_required
def get_sap_workcenters(request):
    """Get Sap Workcenters."""
    try:
        plant_code = request.session.get("plant_code")
        print("Session Plant Code:", plant_code)

        if not plant_code:
            return JsonResponse(
                {"status": "error", "message": "Plant not found in session"}, status=400
            )

        db = get_db_connection_machine(plant_code)
        plant_collection = db["sapplant"]
        plant_data = plant_collection.find_one({})

        if not plant_data:
            return JsonResponse(
                {"status": "error", "message": "sapplant not found"}, status=404
            )

        sap_plant_code = plant_data.get("sap_plant_code")

        current_date = datetime.now().strftime("%Y%m%d")
        bapi_response = call_bapi("ZBAPI_WORKCTR_DISP", {"LV_DATE": current_date})

        process_data = []

        if isinstance(bapi_response, dict):
            if "data" in bapi_response:
                data_content = bapi_response["data"]
                if isinstance(data_content, list):
                    process_data = data_content
                elif isinstance(data_content, dict):
                    if "WORKCENTERS" in data_content:
                        process_data = data_content["WORKCENTERS"]
                    else:
                        for value in data_content.values():
                            if isinstance(value, list):
                                process_data.extend(value)
            else:
                for key, value in bapi_response.items():
                    if isinstance(value, list):
                        process_data = value
                        break

        workcenters = []

        if isinstance(process_data, list):
            for item in process_data:
                if isinstance(item, dict):
                    if str(item.get("WERKS")) == str(sap_plant_code):
                        arbpl = item.get("ARBPL", "").strip()
                        if arbpl:
                            workcenters.append(
                                {
                                    "machine_id": arbpl,
                                    "machine_name": item.get("KTEXT", "").strip(),
                                    "machine_type": item.get("KTSCH", "").strip(),
                                    "description": item.get("TXT", ""),
                                    "plant": item.get("WERKS", ""),
                                }
                            )

        workcenters.sort(key=lambda x: x["machine_id"])

        return JsonResponse(
            {
                "status": "success",
                "message": "Workcenters fetched successfully",
                "workcenters": workcenters,
            }
        )

    except Exception as e:
        return JsonResponse(
            {
                "status": "error",
                "message": f"Failed to fetch SAP workcenters: {str(e)}",
            },
            status=500,
        )
