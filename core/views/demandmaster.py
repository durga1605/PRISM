"""Package/module `core.views.demandmaster`."""

import json
import traceback
from datetime import datetime, timedelta

from bson import ObjectId
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt

from core.mongo_connection import get_db_connection_machine
from core.utils import log_event
from core.views.mainviews import mongo_login_required

from ..Callbapi import call_bapi


def demand_master(request):
    """Demand Master."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    plants_col = db["sapplant"]

    plants = list(plants_col.find({}, {"_id": 0}))
    return render(request, "Productionplanning/demandmaster.html", {"plants": plants})


def get_demand_master_data(request):
    """Demand Master."""
    if request.method != "POST":
        return JsonResponse({"status": False}, status=400)

    sapplant_code = request.POST.get("sap_plant_code")

    print(f"Received SAP Plant Code: {sapplant_code}")

    bapi_response = call_bapi(
        "ZPP_FM_MATWORKCENTER_DET", {"PLANT": sapplant_code, "LV_FLAG": "P"}
    )

    demand_data = bapi_response.get("data", {}).get("IT_PROD_PLAN_DET", [])

    result = []
    for item in demand_data:
        result.append(
            {
                "plant": item.get("WERKS"),
                "material": item.get("MATNR"),
                "old_material": item.get("BISMT"),
                "material_desc": item.get("MAKTX"),
                "month": item.get("MONTH"),
                "pdatu": item.get("PDATU"),
                "creation_date": item.get("DATE_CREATION"),
                "customer_name": item.get("CUST_NAME"),
                "req_plan_no": item.get("REQ_PLAN_NO"),
                "planned_qty": item.get("ACQTY", 0),
                "safety_stock": item.get("SAFETY_STK", 0),
                "openfgstock": item.get("OPEN_FGSTOCK", 0),
                "openwipstock": item.get("OPEN_WIPSTOCK", 0),
                "input_material": item.get("INPUT_MATERIAL", 0),
            }
        )
    print(f"Formatted Result: {result}")
    return JsonResponse({"status": True, "data": result})


@mongo_login_required
def save_demand_master_data(request):
    """Save Demand Master Data."""
    try:
        payload = json.loads(request.body)
        data = payload.get("data", [])
        demand_date_str = payload.get("demand_date")

        demand_date = datetime.strptime(demand_date_str, "%Y-%m-%d")

        plant_code = request.session.get("plant_code")
        db = get_db_connection_machine(plant_code)

        ppcdemand = db["ppc_demandmaster"]
        rmdemand = db["rm_demandmaster"]

        already_saved = []

        for item in data:
            sap_created = datetime.strptime(item["creation_date"], "%Y%m%d")

            # 🔑 3-month split logic
            three_months_before = demand_date - timedelta(days=90)

            if sap_created < three_months_before:
                target_col = ppcdemand
            else:
                target_col = rmdemand

            # 🔒 Duplicate check
            existing = target_col.find_one(
                {
                    "plant": item["plant"],
                    "material": item["material"],
                    "sap_plan_no": item["req_plan_no"],
                }
            )

            if existing:
                already_saved.append(f"{item['material']} - {item['req_plan_no']}")
                continue

            target_col.insert_one(
                {
                    "sap_plant": item["plant"],
                    "plant": item["plant"],
                    "material": item["material"],
                    "old_material": item["old_material"],
                    "material_desc": item["material_desc"],
                    "customer": item["customer_name"],
                    "planned_qty": float(item["planned_qty"]),
                    "safety_stock": float(item["safety_stock"]),
                    "open_fg_stock": float(item["openfgstock"]),
                    "open_wip_stock": float(item["openwipstock"]),
                    "input_material": float(item["input_material"]),
                    "planning_month": item["month"],
                    "sap_creation_date": sap_created,
                    "sap_plan_no": item["req_plan_no"],
                    "status": "OPEN",
                    "created_at": datetime.now(),
                }
            )

        if already_saved:
            return JsonResponse(
                {
                    "status": False,
                    "message": "Some records already exist",
                    "duplicates": already_saved,
                }
            )

        return JsonResponse({"status": True, "message": "Demand saved successfully"})

    except Exception:
        traceback.print_exc()
        return JsonResponse(
            {"status": False, "message": "Server error while saving"}, status=500
        )


@mongo_login_required
def ppcdemand(request):
    """Ppcdemand."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    ppcdemand_master = db["ppc_demandmaster"]

    ppcdemand = list(ppcdemand_master.find({}))

    # ✅ Convert Mongo _id to string id
    for row in ppcdemand:
        row["id"] = str(row["_id"])

    return render(
        request,
        "Productionplanning/ppcdemand.html",
        {"ppcdemand": ppcdemand},
    )


@mongo_login_required
def ppc_blankreq(request, id):
    """Ppc Blankreq."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    data = db["ppc_demandmaster"].find_one({"_id": ObjectId(id)})

    return render(request, "Productionplanning/ppc_blankreq.html", {"data": data})


@mongo_login_required
def rmdemand(request):
    """Ppc Blankreq."""
    """
    Retrieves all machines from the database and renders the machine list page.
    """
    plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    rmdemand_master = db["rm_demandmaster"]
    rmdemand = list(rmdemand_master.find({}))

    return render(request, "Productionplanning/rmdemand.html", {"rmdemand": rmdemand})
