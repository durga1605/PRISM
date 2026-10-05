"""Package/module `core.views.heattreatment`."""

import json
from datetime import datetime

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from core.utils import get_db_connection_machine


def add_heattreatment(request):
    """Add Heattreatment."""
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            heat_data = data.get("heat_data", [])

            plant_code = ""
            if not plant_code:
                plant_code = request.session.get("plant_code")

            if not plant_code:
                messages.error(
                    request, "Your session has expired. Please log in again."
                )
                return redirect("signin")

            db = get_db_connection_machine(plant_code)
            collection = db["PMS_heattreatment"]

            for process in heat_data:
                serial_no = process.get("serial_no")
                process_name = process.get("process_name")
                machines = process.get("machines", [])

                record = {
                    "serial_no": serial_no,
                    "process_name": process_name,
                    "machines": machines,
                }

                collection.insert_one(record)

            return JsonResponse({"message": "Heat treatment data saved successfully!"})
        except Exception as e:
            print("Error:", e)
            return JsonResponse({"error": "Failed to save data"}, status=500)

    return JsonResponse({"error": "Method not allowed"}, status=405)


def heattreatment(request):
    """Heattreatment."""
    plant_code = request.session.get("plant_code")
    machine_names = []

    if plant_code:
        db = get_db_connection_machine(plant_code)
        machine_collection = db["PMS_machine_info"]
        machine_data = machine_collection.find({}, {"machine_name": 1, "_id": 0})
        machine_names = [m["machine_name"] for m in machine_data]

    return render(
        request, "Heattreatment/addheattreatment.html", {"machines": machine_names}
    )


def list_heattreatment(request):
    """Render the report view with saved heat treatment data"""
    plant_code = request.session.get("plant_code")
    heat_data = []

    if plant_code:
        db = get_db_connection_machine(plant_code)
        collection = db["PMS_heattreatment"]
        records = collection.find({})
        for doc in records:
            heat_data.append(
                {
                    "serial_no": doc.get("serial_no"),
                    "process_name": doc.get("process_name"),
                    "machines": doc.get("machines", []),
                }
            )

    return render(
        request, "Heattreatment/heattreatmentlist.html", {"heat_data": heat_data}
    )


def _fmt_dt(value):
    """Format datetime as-is, no timezone conversion."""
    if not value:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return ""


def _extract_batch_nos(raw_batch_no):
    """Extract batch numbers from various possible formats."""
    if raw_batch_no is None:
        return []
    if isinstance(raw_batch_no, str):
        value = raw_batch_no.strip()
        return [value] if value else []
    if isinstance(raw_batch_no, list):
        result = []
        for item in raw_batch_no:
            if isinstance(item, dict):
                value = (
                    item.get("batch_no")
                    or item.get("batch_number")
                    or item.get("batchno")
                    or item.get("batch")
                    or ""
                )
                if not value:
                    for k, v in item.items():
                        if "batch" in str(k).lower() and str(v).strip():
                            value = str(v).strip()
                            break
                if isinstance(value, (list, dict)):
                    value = ""
                value = str(value).strip()
                if value:
                    result.append(value)
            elif isinstance(item, str):
                value = item.strip()
                if value:
                    result.append(value)
        if not result:
            print("[heattreatment] empty batch_no extracted from:", raw_batch_no)
        return result
    if isinstance(raw_batch_no, dict):
        value = (
            raw_batch_no.get("batch_no")
            or raw_batch_no.get("batch_number")
            or raw_batch_no.get("batchno")
            or raw_batch_no.get("batch")
            or ""
        )
        if not value:
            for k, v in raw_batch_no.items():
                if "batch" in str(k).lower() and str(v).strip():
                    value = str(v).strip()
                    break
        if isinstance(value, (list, dict)):
            value = ""
        value = str(value).strip()
        return [value] if value else []
    return []


def _group_records_by_charge(records):
    """Group heat treatment records by charge number."""
    groups = []
    seen = set()

    for rec in records:
        charge_no = rec.get("chargeno", "").strip()
        if not charge_no:
            continue
        if charge_no in seen:
            continue
        seen.add(charge_no)

        charge_records = [
            r for r in records if (r.get("chargeno", "").strip() or "") == charge_no
        ]

        first = charge_records[0]
        work_orders = []
        sap_details = first.get("sap_details", {}) or {}
        for r in charge_records:
            for wo in r.get("work_orders", []):
                if isinstance(wo, dict):
                    wo_no = wo.get("workorder_no") or wo.get("work_order")
                    if wo_no and wo_no not in work_orders:
                        work_orders.append(wo_no)

        work_order_details = []
        for wo_no in work_orders:
            old_material = ""
            wo_sap = sap_details.get(wo_no)
            if isinstance(wo_sap, list) and wo_sap:
                first_sap = wo_sap[0]
                if isinstance(first_sap, dict):
                    old_material = (
                        first_sap.get("OP_OLDMATERIAL")
                        or first_sap.get("OP_OLDMaterial")
                        or first_sap.get("op_oldmaterial")
                        or ""
                    )
                    old_material = str(old_material).strip()
            work_order_details.append(
                {
                    "wo_no": wo_no,
                    "old_material": old_material,
                }
            )

        processes = []
        for r in charge_records:
            raw_batch = r.get("batch_no")
            extracted = _extract_batch_nos(raw_batch)
            if not extracted:
                print(
                    "[heattreatment] charge=%s process=%s raw_batch_no=%s"
                    % (charge_no, r.get("process_name"), raw_batch)
                )
            processes.append(
                {
                    "process_name": r.get("process_name", ""),
                    "start_time": _fmt_dt(r.get("start_time")),
                    "end_time": _fmt_dt(r.get("end_time")),
                    "batch_no": extracted,
                    "scanned_machine": r.get("scanned_machine", ""),
                }
            )

        groups.append(
            {
                "charge_no": charge_no,
                "operator_id": first.get("operator_id", ""),
                "scanned_machine": first.get("scanned_machine", ""),
                "work_orders": [d["wo_no"] for d in work_order_details],
                "work_order_details": work_order_details,
                "processes": processes,
            }
        )

    return groups


def heat_treatment_report(request):
    """Heat Treatment Report."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        raise ValueError("Plant code is required")

    db = get_db_connection_machine(plant_code)
    collection = db["heat_treatment"]

    query = {}

    if request.method == "POST":
        operator_id = request.POST.get("operator_id")
        scanned_machine = request.POST.get("scanned_machine")
        chargeno = request.POST.get("chargeno")
        batch_no = request.POST.get("batch_no")
        process_name = request.POST.get("process_name")
        work_order = request.POST.get("work_order")
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")
    else:
        operator_id = scanned_machine = chargeno = batch_no = process_name = (
            work_order
        ) = None
        start_date = end_date = None

    if operator_id:
        query["operator_id"] = operator_id

    if scanned_machine:
        query["scanned_machine"] = scanned_machine

    if chargeno:
        query["chargeno"] = chargeno

    if process_name:
        query["process_name"] = process_name

    if batch_no:
        query["batch_no.batch_no"] = batch_no

    if work_order:
        query["work_orders.workorder_no"] = {"$regex": work_order, "$options": "i"}

    if not start_date and not end_date:
        today = datetime.now().date()
        start_dt = datetime.combine(today, datetime.min.time())
        end_dt = datetime.combine(today, datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}

    elif start_date and end_date:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        start_dt = datetime.combine(start_dt.date(), datetime.min.time())
        end_dt = datetime.combine(end_dt.date(), datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}

    records = list(collection.find(query))
    for idx, rec in enumerate(records[:3], 1):
        print(
            "[heattreatment] record%s chargeno=%s batch_no=%s"
            % (idx, rec.get("chargeno"), rec.get("batch_no"))
        )
    grouped_records = _group_records_by_charge(records)
    if grouped_records:
        first_group = grouped_records[0]
        print(
            "[heattreatment] first_group charge_no=%s processes=%s"
            % (first_group.get("charge_no"), first_group.get("processes"))
        )
        for p_idx, proc in enumerate(first_group.get("processes", [])[:2], 1):
            print(
                "[heattreatment] first_group process%s process_name=%s batch_no=%s"
                % (p_idx, proc.get("process_name"), proc.get("batch_no"))
            )

    return render(
        request,
        "Heattreatment/heattreatmentreport.html",
        {
            "grouped_records": grouped_records,
            "filters": request.POST if request.method == "POST" else {},
        },
    )


@require_POST
def heat_treatment_report_filter(request):
    """Heat Treatment Report Filter."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["heat_treatment"]

    query = {}

    operator_id = request.POST.get("operator_id")
    scanned_machine = request.POST.get("scanned_machine")
    chargeno = request.POST.get("chargeno")
    batch_no = request.POST.get("batch_no")
    process_name = request.POST.get("process_name")
    work_order = request.POST.get("work_order")
    start_date = request.POST.get("start_date")
    end_date = request.POST.get("end_date")

    if operator_id:
        query["operator_id"] = operator_id
    if scanned_machine:
        query["scanned_machine"] = scanned_machine
    if chargeno:
        query["chargeno"] = chargeno
    if process_name:
        query["process_name"] = process_name
    if batch_no:
        query["batch_no.batch_no"] = batch_no
    if work_order:
        query["work_orders.workorder_no"] = {"$regex": work_order, "$options": "i"}

    # Default → today data
    if not start_date and not end_date:
        today = datetime.now().date()
        start_dt = datetime.combine(today, datetime.min.time())
        end_dt = datetime.combine(today, datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}
    elif start_date and end_date:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        start_dt = datetime.combine(start_dt.date(), datetime.min.time())
        end_dt = datetime.combine(end_dt.date(), datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}

    records = list(collection.find(query))
    print("[heattreatment] filter records count=%s query=%s" % (len(records), query))
    for idx, rec in enumerate(records[:3], 1):
        print(
            "[heattreatment] filter record%s chargeno=%s batch_no=%s"
            % (idx, rec.get("chargeno"), rec.get("batch_no"))
        )
    grouped_records = _group_records_by_charge(records)

    result = []
    for group in grouped_records:
        group_data = {
            "charge_no": group["charge_no"],
            "operator_id": group.get("operator_id", ""),
            "work_orders": group.get("work_orders", []),
            "work_order_details": group.get("work_order_details", []),
            "processes": [],
        }
        for proc in group.get("processes", []):
            group_data["processes"].append(
                {
                    "process_name": proc.get("process_name", ""),
                    "start_time": proc.get("start_time", ""),
                    "end_time": proc.get("end_time", ""),
                    "batch_no": proc.get("batch_no", []),
                    "scanned_machine": proc.get("scanned_machine", ""),
                }
            )
        result.append(group_data)

    return JsonResponse({"records": result})


def heat_treatment_charge_nos(request):
    """Return unique charge numbers for SlimSelect dropdown, filtered by date range."""
    if request.method != "GET":
        return JsonResponse({"error": "Method not allowed"}, status=405)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["heat_treatment"]

    start_date = request.GET.get("start_date")
    end_date = request.GET.get("end_date")

    query = {}

    if not start_date and not end_date:
        today = datetime.now().date()
        start_dt = datetime.combine(today, datetime.min.time())
        end_dt = datetime.combine(today, datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}
    elif start_date and end_date:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        start_dt = datetime.combine(start_dt.date(), datetime.min.time())
        end_dt = datetime.combine(end_dt.date(), datetime.max.time())
        query["start_time"] = {"$gte": start_dt, "$lte": end_dt}
    elif start_date:
        start_dt = datetime.strptime(start_date, "%Y-%m-%d")
        start_dt = datetime.combine(start_dt.date(), datetime.min.time())
        query["start_time"] = {"$gte": start_dt}
    elif end_date:
        end_dt = datetime.strptime(end_date, "%Y-%m-%d")
        end_dt = datetime.combine(end_dt.date(), datetime.max.time())
        query["start_time"] = {"$lte": end_dt}

    try:
        charge_nos = collection.distinct("chargeno", query)
        charge_nos = [str(c).strip() for c in charge_nos if str(c).strip()]
        charge_nos.sort()
    except Exception:
        charge_nos = []

    return JsonResponse({"charge_nos": charge_nos})
