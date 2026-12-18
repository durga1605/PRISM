"""Service, comments, vendor, and process master views."""

import json
from datetime import datetime

from bson import ObjectId
from django.http import JsonResponse
from django.shortcuts import render

from core.decorators.plant_access import (
    block_if_readonly_view,
    require_home_plant_write,
)
from core.mongo_connection import get_db_connection_machine


@require_home_plant_write
def service_master(request):
    """Service Master."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["service_master"]

    # ✅ HANDLE JSON POST
    if request.method == "POST" and request.content_type == "application/json":
        data = json.loads(request.body)
        services = data.get("services", [])

        docs = []
        for s in services:
            name = s.get("service_name", "").strip().upper()
            if name:  # 🔥 PREVENT EMPTY
                docs.append({"service_name": name, "created_at": datetime.utcnow()})

        if docs:
            col.insert_many(docs)

        return JsonResponse({"status": "success"})

    # AJAX request for Tabulator
    if request.GET.get("ajax"):
        data = []
        for i, s in enumerate(col.find()):
            data.append(
                {"id": str(s["_id"]), "sno": i + 1, "service_name": s["service_name"]}
            )
        return JsonResponse({"rows": data})

    return render(request, "ToolCalibration/serviceby_master.html")


@require_home_plant_write
def comments_master(request):
    """Comments Master."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["comments_master"]

    # ================= AJAX LIST =================
    if request.GET.get("ajax"):
        rows = []
        for c in col.find().sort("_id", -1):
            rows.append({"id": str(c["_id"]), "comment": c["comment"]})
        return JsonResponse({"rows": rows})

    # ================= BULK SAVE (JSON) =================
    if request.method == "POST" and request.content_type == "application/json":
        data = json.loads(request.body)
        comments = data.get("comments", [])

        docs = []
        for c in comments:
            val = c.get("comment", "").strip().upper()
            if val:  # 🔥 PREVENT EMPTY
                docs.append({"comment": val, "created_at": datetime.utcnow()})

        if docs:
            col.insert_many(docs)

        return JsonResponse({"status": "success"})

    return render(request, "ToolCalibration/comment_master.html")


@block_if_readonly_view
def update_service(request):
    """Update Service."""
    if request.method == "POST":
        plant_code = request.session.get("plant_code")
        db = get_db_connection_machine(plant_code)
        col = db["service_master"]

        service_id = request.POST.get("id")
        service_name = request.POST.get("service_name")

        col.update_one(
            {"_id": ObjectId(service_id)}, {"$set": {"service_name": service_name}}
        )

        return JsonResponse({"status": "success"})

    return JsonResponse({"status": "error", "msg": "Method not allowed"}, status=405)


@block_if_readonly_view
def delete_service(request):
    """Delete Service."""
    if request.method == "POST":
        plant_code = request.session.get("plant_code")
        db = get_db_connection_machine(plant_code)
        col = db["service_master"]

        service_id = request.POST.get("id")

        col.delete_one({"_id": ObjectId(service_id)})

        return JsonResponse({"status": "deleted"})

    return JsonResponse({"status": "error", "msg": "Method not allowed"}, status=405)


@block_if_readonly_view
def update_comment(request):
    """Update Comment."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["comments_master"]

    if request.method == "POST":
        _id = request.POST.get("id")
        comment = request.POST.get("comment")

        col.update_one({"_id": ObjectId(_id)}, {"$set": {"comment": comment}})

        return JsonResponse({"status": "updated"})

    return JsonResponse({"status": "error", "msg": "Method not allowed"}, status=405)


@block_if_readonly_view
def delete_comment(request):
    """Delete Comment."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["comments_master"]

    if request.method == "POST":
        _id = request.POST.get("id")
        col.delete_one({"_id": ObjectId(_id)})

        return JsonResponse({"status": "deleted"})

    return JsonResponse({"status": "error", "msg": "Method not allowed"}, status=405)


@require_home_plant_write
def vendor_master(request):
    """Vendor Master."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["vendors_master"]

    # ---------- AJAX LIST ----------
    if request.GET.get("ajax"):
        rows = []
        for v in col.find().sort("created_at", -1):
            rows.append(
                {
                    "id": str(v["_id"]),
                    "vendor_name": v["vendor_name"],
                }
            )
        return JsonResponse({"rows": rows})

    # ---------- SAVE MULTIPLE ----------
    if request.method == "POST":
        payload = json.loads(request.body)
        vendors = payload.get("vendors", [])

        docs = []
        for v in vendors:
            name = v.get("vendor_name", "").strip().upper()
            if name:  # ❌ skip empty
                docs.append(
                    {
                        "vendor_name": name,
                        "created_at": datetime.utcnow(),
                    }
                )

        if docs:
            col.insert_many(docs)

        return JsonResponse({"status": "success"})

    return render(request, "ToolCalibration/vendor_master.html")


@block_if_readonly_view
def update_vendor(request):
    """Update Vendor."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["vendors_master"]

    col.update_one(
        {"_id": ObjectId(request.POST["id"])},
        {"$set": {"vendor_name": request.POST["vendor_name"]}},
    )
    return JsonResponse({"status": "updated"})


@block_if_readonly_view
def delete_vendor(request):
    """Update Vendor."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["vendors_master"]

    col.delete_one({"_id": ObjectId(request.POST["id"])})
    return JsonResponse({"status": "deleted"})


@require_home_plant_write
def process_master(request):
    """Delete Vendor."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["process_master"]

    # ---------- AJAX LIST ----------
    if request.GET.get("ajax"):
        rows = []
        for p in col.find().sort("created_at", -1):
            rows.append(
                {
                    "id": str(p["_id"]),
                    "process_name": p["process_name"],  # already uppercase in DB
                }
            )
        return JsonResponse({"rows": rows})

    # ---------- SAVE MULTIPLE ----------
    if request.method == "POST":
        payload = json.loads(request.body)
        processes = payload.get("processes", [])

        docs = []
        for p in processes:
            name = p.get("process_name", "").strip().upper()  # 🔥 FORCE UPPERCASE
            if name:  # ❌ skip empty
                docs.append(
                    {
                        "process_name": name,
                        "created_at": datetime.utcnow(),
                    }
                )

        if docs:
            col.insert_many(docs)

        return JsonResponse({"status": "success"})

    return render(request, "ToolCalibration/process_master.html")


@block_if_readonly_view
def update_process(request):
    """Update Process."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["process_master"]

    process_id = request.POST.get("id")
    name = request.POST.get("process_name", "").strip().upper()

    if name:
        col.update_one({"_id": ObjectId(process_id)}, {"$set": {"process_name": name}})

    return JsonResponse({"status": "success"})


@block_if_readonly_view
def delete_process(request):
    """Delete Process."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    col = db["process_master"]

    col.delete_one({"_id": ObjectId(request.POST["id"])})
    return JsonResponse({"status": "deleted"})
