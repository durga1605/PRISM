"""Package/module `core.views.wip_report`."""

import json
import logging
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

import requests
from django.conf import settings
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine

logger = logging.getLogger(__name__)
FI_COUNT_API_URL = f"{settings.SFQA_API}/api/v1/fi_count/"
_WIP_DETAIL_PART_FIELDS = ("part_no", "part_number")


def _get_wip_detail_part_options(db):
    parts_by_key = {}
    trace_collection = db["PCB_Trace"]
    for field in _WIP_DETAIL_PART_FIELDS:
        for value in trace_collection.distinct(field):
            part = str(value or "").strip()
            if part:
                parts_by_key.setdefault(part.casefold(), part)
    return sorted(parts_by_key.values(), key=str.casefold)


def _wip_detail_page_context(db, plant_code):
    today = datetime.now().date()
    sap_plant_data = db["sapplant"].find_one({}) or {}
    return {
        "start_date": (today - timedelta(days=7)).strftime("%Y-%m-%d"),
        "end_date": today.strftime("%Y-%m-%d"),
        "part_options": _get_wip_detail_part_options(db),
        "sap_plant_code": str(
            sap_plant_data.get("sap_plant_code") or plant_code
        ).strip(),
    }


def _trace_input_rows(document):
    sap_response = document.get("sap_response") or {}
    if not isinstance(sap_response, dict):
        sap_response = {}
    sap_data = sap_response.get("sap_data") or document.get("sap_data") or {}
    if not isinstance(sap_data, dict):
        return []
    input_rows = sap_data.get("INPUT2") or document.get("INPUT2") or []
    if isinstance(input_rows, dict):
        return [input_rows]
    return input_rows if isinstance(input_rows, list) else []


def _json_count(value):
    return int(value) if value == value.to_integral_value() else float(value)


def _is_final_inspection(process):
    return any(
        str(process.get(field) or "").strip().upper().endswith("FINAL INSPECTION")
        for field in ("description", "process_name")
    )


def _get_wip_detail_trace_counts(
    db, plant_code, part_number, start_date, end_date, processes
):
    process_keys = {}
    for process_key, process in processes.items():
        for name in (process.get("process_name"), process.get("description")):
            normalized_name = str(name or "").strip().casefold()
            if normalized_name:
                process_keys.setdefault(normalized_name, process_key)

    start_datetime = datetime.combine(start_date, datetime.min.time())
    end_datetime = datetime.combine(end_date + timedelta(days=1), datetime.min.time())
    trace_filter = {
        "plant_code": str(plant_code).strip(),
        "$or": [{field: part_number} for field in _WIP_DETAIL_PART_FIELDS],
        "timestamp": {"$gte": start_datetime, "$lt": end_datetime},
    }
    projection = {
        "_id": 0,
        "process_name": 1,
        "process_selected": 1,
        "WO_ORDER": 1,
        "LOT_QTY": 1,
        "sap_response.sap_data.INPUT2": 1,
        "sap_data.INPUT2": 1,
        "INPUT2": 1,
    }
    counts = {process_key: Decimal(0) for process_key in processes}
    trace_count_process_keys = {
        process_key
        for process_key, process in processes.items()
        if not _is_final_inspection(process)
    }
    work_orders = {process_key: [] for process_key in processes}

    for document in db["PCB_Trace"].find(trace_filter, projection):
        process_key = None
        for field in ("process_name", "process_selected"):
            normalized_name = str(document.get(field) or "").strip().casefold()
            if normalized_name in process_keys:
                process_key = process_keys[normalized_name]
                break
        if process_key is None:
            continue

        input_rows = _trace_input_rows(document)
        if not input_rows and (
            document.get("WO_ORDER") is not None or document.get("LOT_QTY") is not None
        ):
            input_rows = [document]

        for input_row in input_rows:
            work_order = str(input_row.get("WO_ORDER") or "").strip()
            if work_order and work_order not in work_orders[process_key]:
                work_orders[process_key].append(work_order)

            if process_key not in trace_count_process_keys:
                continue
            lot_qty = input_row.get("LOT_QTY")
            if lot_qty in (None, ""):
                continue
            try:
                quantity = Decimal(str(lot_qty))
            except (InvalidOperation, TypeError, ValueError) as exc:
                logger.exception(
                    "Invalid LOT_QTY in PCB_Trace for process=%s work_order=%s",
                    document.get("process_name"),
                    work_order,
                )
                raise ValueError(
                    "PCB_Trace contains an invalid LOT_QTY value."
                ) from exc
            if not quantity.is_finite():
                logger.error(
                    "Non-finite LOT_QTY in PCB_Trace for process=%s work_order=%s",
                    document.get("process_name"),
                    work_order,
                )
                raise ValueError("PCB_Trace contains an invalid LOT_QTY value.")
            counts[process_key] += quantity

    return (
        counts,
        work_orders,
    )


def wip_report(request):
    """
    Renders the WIP Daily Report with filter options and saved data.
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    wip_collection = db["PMS_wip_daily"]

    query = {}
    start_date = end_date = None

    # Default: show last 7 days
    today = datetime.now().date()
    default_start = (today - timedelta(days=7)).strftime("%Y-%m-%d")
    default_end = today.strftime("%Y-%m-%d")

    if request.method == "POST":
        start_date = request.POST.get("start_date") or default_start
        end_date = request.POST.get("end_date") or default_end
    else:
        start_date = default_start
        end_date = default_end

    # Query for date range
    if start_date and end_date:
        query["business_date"] = {"$gte": start_date, "$lte": end_date}

    # Add plant_code filter
    query["plant_code"] = plant_code

    # Fetch WIP records
    records = list(wip_collection.find(query).sort("business_date", -1))

    # Convert Mongo results into clean dicts
    wip_data = []
    total_work_order = 0
    total_production = 0
    total_planned_qty = 0
    total_fg = 0

    for r in records:
        wip_data.append(
            {
                "business_date": r.get("business_date"),
                "total_work_order": r.get("total_work_order", 0),
                "total_rejected": r.get("total_rejected", 0),
                "total_production": r.get("total_production", 0),
                "planned_qty": r.get("planned_qty", 0),
                "total_fg": r.get("total_fg", 0),
                "total_revenue_loss": r.get("total_revenue_loss", 0),
            }
        )
        total_work_order += r.get("total_work_order", 0)
        total_production += r.get("total_production", 0)
        total_planned_qty += r.get("planned_qty", 0)
        total_fg += r.get("total_fg", 0)

    summary = {
        "total_work_order": total_work_order,
        "total_production": total_production,
        "planned_qty": total_planned_qty,
        "total_fg": total_fg,
    }

    return render(
        request,
        "Report/wip_report.html",
        {
            "wip_data": wip_data,
            "summary": summary,
            "start_date": start_date,
            "end_date": end_date,
        },
    )


def wip_report_detail(request):
    """
    Renders the WIP Detail Report filter and process mapping page.
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"error": "Session expired"}, status=401)
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    page_context = _wip_detail_page_context(db, plant_code)
    part_options = page_context["part_options"]
    sap_plant_code = page_context["sap_plant_code"]
    if request.method == "GET" and request.GET.get("part_options") == "1":
        return JsonResponse({"part_options": part_options})

    if request.method == "POST":
        try:
            filters = json.loads(request.body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"error": "Invalid filter request"}, status=400)

        if not isinstance(filters, dict):
            return JsonResponse({"error": "Invalid filter request"}, status=400)

        selected_part = str(filters.get("part_number") or "").strip()
        available_parts = {part.casefold() for part in part_options}
        if not selected_part or selected_part.casefold() not in available_parts:
            return JsonResponse(
                {"error": "Select a valid Part Number."},
                status=400,
            )

        start_date = str(filters.get("start_date") or "").strip()
        end_date = str(filters.get("end_date") or "").strip()
        try:
            start_date_value = datetime.strptime(start_date, "%Y-%m-%d").date()
            end_date_value = datetime.strptime(end_date, "%Y-%m-%d").date()
        except ValueError:
            return JsonResponse({"error": "Invalid date range"}, status=400)
        if start_date_value > end_date_value:
            return JsonResponse(
                {"error": "To Date cannot be earlier than From Date"},
                status=400,
            )

        bapi_processes = filters.get("machine_data")
        if not isinstance(bapi_processes, list):
            return JsonResponse(
                {"error": "Process data from SAP is invalid"},
                status=400,
            )

        processes_by_name = {}
        for process in bapi_processes:
            if not isinstance(process, dict):
                return JsonResponse(
                    {"error": "Process data from SAP is invalid"},
                    status=400,
                )

            process_name = process.get("process_name")
            if not isinstance(process_name, str) or not process_name.strip():
                return JsonResponse(
                    {"error": "Process data from SAP is invalid"},
                    status=400,
                )

            process_key = process_name.strip().casefold()
            if process_key not in processes_by_name:
                processes_by_name[process_key] = dict(process)
                processes_by_name[process_key]["process_name"] = process_name.strip()
                processes_by_name[process_key]["machine_nos"] = []

            machine_nos = process.get("machine_nos")
            if isinstance(machine_nos, list):
                for machine_no in machine_nos:
                    machine_no = str(machine_no or "").strip()
                    if (
                        machine_no
                        and machine_no
                        not in processes_by_name[process_key]["machine_nos"]
                    ):
                        processes_by_name[process_key]["machine_nos"].append(machine_no)

            if not processes_by_name[process_key].get("description") and process.get(
                "description"
            ):
                processes_by_name[process_key]["description"] = process["description"]

        try:
            process_counts, process_work_orders = _get_wip_detail_trace_counts(
                db,
                plant_code,
                selected_part,
                start_date_value,
                end_date_value,
                processes_by_name,
            )
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=500)

        process_results = []
        total_count = Decimal(0)
        for process_key, process in processes_by_name.items():
            count = process_counts[process_key]
            if _is_final_inspection(process):
                payload = {
                    "plantcode": str(plant_code).strip(),
                    "materialcode": selected_part,
                    "operation_name": process["process_name"],
                    "start_date": start_date,
                    "end_date": end_date,
                }
                try:
                    response = requests.post(
                        FI_COUNT_API_URL,
                        json=payload,
                        headers={"Content-Type": "application/json"},
                        timeout=30,
                    )
                    response.raise_for_status()
                    api_result = response.json()
                    if not isinstance(api_result, dict):
                        raise ValueError("FI Count response must be an object")
                    api_count = api_result["total_count"]
                    if isinstance(api_count, bool):
                        raise ValueError("FI Count must be a non-negative integer")
                    count = Decimal(str(api_count))
                    if (
                        not count.is_finite()
                        or count < 0
                        or count != count.to_integral_value()
                    ):
                        raise ValueError("FI Count must be a non-negative integer")
                except (
                    KeyError,
                    InvalidOperation,
                    OverflowError,
                    TypeError,
                    ValueError,
                    requests.RequestException,
                ) as exc:
                    logger.exception(
                        "FI Count request failed for process=%s plantcode=%s "
                        "materialcode=%s dates=%s..%s: %s",
                        process["process_name"],
                        plant_code,
                        selected_part,
                        start_date,
                        end_date,
                        exc,
                    )
                    return JsonResponse(
                        {"error": "Unable to load Final Inspection count."},
                        status=502,
                    )
            result = dict(process)
            print("hiiiii")
            result.update(
                {
                    "count": _json_count(count),
                    "work_orders": process_work_orders[process_key],
                }
            )
            total_count += count
            process_results.append(result)

        return JsonResponse(
            {
                "processes": process_results,
                "total_count": _json_count(total_count),
            }
        )

    return render(
        request,
        "Report/wip_report_detail.html",
        page_context,
    )
