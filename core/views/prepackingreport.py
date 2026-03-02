from django.shortcuts import render, redirect
from django.contrib import messages
from django.http import JsonResponse
from datetime import datetime, time
from core.mongo_connection import get_db_connection_machine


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
    startdate = request.POST.get("startdate", "").strip()
    enddate = request.POST.get("enddate", "").strip()

    query = {}

    if operator_id:
        query["operator_id"] = operator_id
    if machine_id:
        query["machine_id"] = machine_id
    if part_qr:
        query["qr_code"] = part_qr

    date_filter = {}
    try:
        if startdate:
            sd = datetime.strptime(startdate, "%Y-%m-%d")
            date_filter["$gte"] = sd.replace(hour=0, minute=0, second=0)

        if enddate:
            ed = datetime.strptime(enddate, "%Y-%m-%d")
            date_filter["$lte"] = ed.replace(hour=23, minute=59, second=59)
    except ValueError:
        pass

    #  Default → today
    if not date_filter and not any([operator_id, machine_id, part_qr]):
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

    return JsonResponse({"documents": documents})
