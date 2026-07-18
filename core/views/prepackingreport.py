"""Package/module `core.views.prepackingreport`."""

from datetime import datetime, time

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability
from core.views.asspack import _dedupe_prepacking_documents


def prepackingreport(request):
    """
    Page load → show TODAY data
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Session expired")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    collection = db["pre_packing"]

    today = datetime.now().date()
    query = {
        "submitted_at": {
            "$gte": datetime.combine(today, time(0, 0, 0)),
            "$lte": datetime.combine(today, time(23, 59, 59)),
        }
    }

    documents = list(collection.find(query).sort("submitted_at", -1))

    for doc in documents:
        if isinstance(doc.get("submitted_at"), datetime):
            doc["submitted_at"] = doc["submitted_at"].strftime("%d-%m-%Y %H:%M")

    documents = _dedupe_prepacking_documents(documents)

    return render(
        request,
        "Report/prepackingreport.html",
        {"documents": documents},
    )


def prepackingreport_filter(request):
    """
    AJAX POST filter
    """
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["pre_packing"]

    operator_id = request.POST.get("operator_id", "").strip()
    machine_id = request.POST.get("machine_id", "").strip()
    part_qr = request.POST.get("part_qr", "").strip()
    process_name = request.POST.get("process_name", "").strip()
    startdate = request.POST.get("startdate", "").strip()
    starttime = request.POST.get("starttime", "").strip()
    enddate = request.POST.get("enddate", "").strip()
    endtime = request.POST.get("endtime", "").strip()

    query = {}

    if operator_id:
        query["operator_id"] = operator_id
    if machine_id:
        query["machine_id"] = machine_id
    if part_qr:
        query["qr_code"] = part_qr
    if process_name:
        query["process_name"] = process_name

    date_filter = {}
    try:
        start_dt = None
        end_dt = None

        if startdate:
            sd = datetime.strptime(startdate, "%Y-%m-%d").date()
            if starttime:
                st = datetime.strptime(starttime, "%H:%M").time()
            else:
                st = time(0, 0, 0)
            start_dt = datetime.combine(sd, st)

        if enddate:
            ed = datetime.strptime(enddate, "%Y-%m-%d").date()
            if endtime:
                et = datetime.strptime(endtime, "%H:%M").time()
            else:
                et = time(23, 59, 59)
            end_dt = datetime.combine(ed, et)

        if start_dt and end_dt:
            date_filter["$gte"] = start_dt
            date_filter["$lte"] = end_dt
        elif start_dt:
            date_filter["$gte"] = start_dt
        elif end_dt:
            date_filter["$lte"] = end_dt

    except ValueError:
        log_traceability(
            request=None,
            level=2,
            message=(
                "Invalid date/time format in filter: "
                f"{startdate} {starttime}, {enddate} {endtime}"
            ),
        )

    #  Default → today
    if not date_filter and not any([operator_id, machine_id, part_qr, process_name]):
        today = datetime.now().date()
        date_filter = {
            "$gte": datetime.combine(today, time(0, 0, 0)),
            "$lte": datetime.combine(today, time(23, 59, 59)),
        }

    if date_filter:
        query["submitted_at"] = date_filter

    documents = list(collection.find(query, {"_id": 0}).sort("submitted_at", -1))

    for doc in documents:
        if isinstance(doc.get("submitted_at"), datetime):
            doc["submitted_at"] = doc["submitted_at"].strftime("%d-%m-%Y %H:%M")

    documents = _dedupe_prepacking_documents(documents)

    return JsonResponse({"documents": documents})
