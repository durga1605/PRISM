"""Package/module `core.views.assemblyreport`."""

from datetime import datetime, time

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine


def assemblyreport(request):
    """Initial page load – shows today's data"""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Session expired. Please login again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    collection = db["assembly_process"]

    today = datetime.now().date()
    query = {
        "createddate": {
            "$gte": datetime.combine(today, time(0, 0, 0)),
            "$lte": datetime.combine(today, time(23, 59, 59)),
        }
    }

    data = list(collection.find(query, {"_id": 0}))
    for r in data:
        if isinstance(r.get("createddate"), datetime):
            r["createddate"] = r["createddate"].strftime("%Y-%m-%d")

    return render(request, "Report/assemblyreport.html", {"report_data": data})


def assemblyreport_filter(request):
    """AJAX filter"""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["assembly_process"]

    operator_id = request.POST.get("operator_id", "").strip()
    machine_id = request.POST.get("machine_id", "").strip()
    work_order = request.POST.get("work_order", "").strip()
    shift = request.POST.get("shift", "").strip()
    startdate = request.POST.get("startdate", "").strip()
    enddate = request.POST.get("enddate", "").strip()

    query = {}

    if operator_id:
        query["operator_id"] = operator_id
    if machine_id:
        query["machine_id"] = machine_id
    if work_order:
        query["work_order"] = work_order
    if shift:
        query["shift"] = shift

    date_filter = {}

    if startdate:
        sd = datetime.strptime(startdate, "%Y-%m-%d")
        date_filter["$gte"] = sd.replace(hour=0, minute=0, second=0)

    if enddate:
        ed = datetime.strptime(enddate, "%Y-%m-%d")
        date_filter["$lte"] = ed.replace(hour=23, minute=59, second=59)

    if not date_filter and not any([operator_id, machine_id, work_order, shift]):
        today = datetime.now().date()
        date_filter = {
            "$gte": datetime.combine(today, time(0, 0, 0)),
            "$lte": datetime.combine(today, time(23, 59, 59)),
        }

    if date_filter:
        query["createddate"] = date_filter

    data = list(collection.find(query, {"_id": 0}))
    for r in data:
        if isinstance(r.get("createddate"), datetime):
            r["createddate"] = r["createddate"].strftime("%Y-%m-%d")

    return JsonResponse({"report_data": data})


def packingassemblyreport(request):
    """Packingassemblyreport."""
    return render(request, "PackingAssemblyreport/packingassemblyreport.html")


"""Packingassemblyreport."""
