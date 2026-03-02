"""Module for tool management, tool reporting, and tool assembly."""

from datetime import datetime
from urllib import request
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required
from bson import ObjectId
from datetime import datetime


def tool_management_home(request):
    return render(
        request,
        "Tool/tool_mainlayout.html",
    )


@mongo_login_required
def parent_table_view(request):
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    collection = db["tool_management_master"]

    parents = list(collection.find({"type": "parent"}))

    for p in parents:
        p["id"] = str(p["_id"])  # ✅ Convert _id to id
        p["child_tools"] = list(
            collection.find({"_id": {"$in": p.get("child_ids", [])}})
        )

    children = list(collection.find({"type": "child"}))

    return render(
        request,
        "Tool/tool_parent_table.html",
        {
            "parents": parents,
            "all_children": children,
            "active_tab": "parent",
        },
    )


@mongo_login_required
def child_table_view(request):
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    collection = db["tool_management_master"]

    children = list(collection.find({"type": "child"}))
    for c in children:
        c["id"] = str(c["_id"])
    return render(
        request,
        "Tool/tool_child_tabe.html",
        {"children": children, "active_tab": "child"},
    )


@mongo_login_required
def coil_table_view(request):
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    collection = db["tool_management_master"]

    coils = list(collection.find({"type": "coil"}))
    for c in coils:
        c["id"] = str(c["_id"])
    return render(
        request, "Tool/tool_coil_table.html", {"coils": coils, "active_tab": "coil"}
    )


@csrf_exempt
@mongo_login_required
def add_parent_tool(request):
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_master"]

    if request.method == "POST":
        name = request.POST.get("name")
        code = request.POST.get("code")

        raw_child_ids = request.POST.getlist("child_ids")

        # ✅ Remove empty values
        child_ids = [
            ObjectId(cid) for cid in raw_child_ids if cid and ObjectId.is_valid(cid)
        ]

        parent_doc = {
            "type": "parent",
            "name": name,
            "code": code,
            "parent_id": None,
            "child_ids": child_ids,
            "tool_count": 0,
            "barcode": code,
            "status": "not_assembled",
            "created_at": datetime.now(),
            "updated_at": datetime.now(),
        }

        result = collection.insert_one(parent_doc)
        parent_id = result.inserted_id

        # Update children safely
        if child_ids:
            collection.update_many(
                {"_id": {"$in": child_ids}},
                {"$set": {"parent_id": parent_id}},
            )

        return redirect("parent_table")


@csrf_exempt
@mongo_login_required
def add_child_tool(request):
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_master"]

    if request.method == "POST":
        name = request.POST.get("name")
        code = request.POST.get("code")

        collection.insert_one(
            {
                "type": "child",
                "name": name,
                "code": code,
                "parent_id": None,
                "child_ids": [],
                "tool_count": 0,
                "barcode": code,
                "status": "not_assembled",
                "created_at": datetime.now(),
                "updated_at": datetime.now(),
            }
        )

        return redirect("child_table")


@csrf_exempt
@mongo_login_required
def add_coil(request):
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_master"]

    if request.method == "POST":
        name = request.POST.get("name")
        code = request.POST.get("code")

        collection.insert_one(
            {
                "type": "coil",
                "name": name,
                "code": code,
                "parent_id": None,
                "child_ids": [],
                "tool_count": 0,
                "barcode": code,
                "status": "not_assembled",
                "created_at": datetime.now(),
                "updated_at": datetime.now(),
            }
        )

        return redirect("coil_table")


@mongo_login_required
def assemble_parent(request, parent_id):
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    collection = db["tool_management_master"]
    history = db["tool_management_assembly_history"]

    collection.update_one(
        {"_id": ObjectId(parent_id)},
        {
            "$inc": {"tool_count": 1},
            "$set": {"status": "assembled", "updated_at": datetime.now()},
        },
    )

    history.insert_one(
        {"parent_id": ObjectId(parent_id), "assembled_at": datetime.now()}
    )

    return redirect("parent_table")


@mongo_login_required
def delete_parent_tool(request, parent_id):
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    collection = db["tool_management_master"]

    # Remove parent reference from children
    collection.update_many(
        {"parent_id": ObjectId(parent_id)}, {"$set": {"parent_id": None}}
    )

    # Delete parent
    collection.delete_one({"_id": ObjectId(parent_id)})

    return redirect("parent_table")


@mongo_login_required
def delete_child_tool(request, child_id):
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    collection = db["tool_management_master"]

    # Remove child from any parent child_ids list
    collection.update_many(
        {"child_ids": ObjectId(child_id)}, {"$pull": {"child_ids": ObjectId(child_id)}}
    )

    # Delete child
    collection.delete_one({"_id": ObjectId(child_id)})

    return redirect("child_table")


@mongo_login_required
def delete_coil(request, coil_id):
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    collection = db["tool_management_master"]

    collection.delete_one({"_id": ObjectId(coil_id)})

    return redirect("coil_table")
