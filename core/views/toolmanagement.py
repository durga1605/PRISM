"""Module for tool management, tool reporting, and tool assembly."""

from datetime import datetime

from bson import ObjectId
from django.contrib import messages
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required


def tool_management_home(request):
    """Tool Management Home."""
    return render(
        request,
        "Tool/tool_mainlayout.html",
    )


@mongo_login_required
def parent_table_view(request):
    """Parent Table View."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    parent_collection = db["tool_management_parent_master"]
    child_collection = db["tool_management_child_master"]

    parents = list(parent_collection.find({"type": "parent"}))

    for p in parents:
        p["id"] = str(p["_id"])

        child_ids = p.get("child_ids", [])

        p["child_tools"] = list(child_collection.find({"_id": {"$in": child_ids}}))

        for c in p["child_tools"]:
            c["id"] = str(c["_id"])

    children = list(child_collection.find({"type": "child"}))
    for c in children:
        c["id"] = str(c["_id"])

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
def add_parent_tool(request):
    """Add Parent Tool."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_parent_master"]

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

    return redirect("parent_table")


@mongo_login_required
def update_parent_tool(request, record_id):
    """Update Parent Tool."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    parent_collection = db["tool_management_parent_master"]
    child_collection = db["tool_management_child_master"]

    if request.method == "POST":

        raw_child_ids = request.POST.getlist("child_ids")
        child_ids = [
            ObjectId(cid) for cid in raw_child_ids if cid and ObjectId.is_valid(cid)
        ]

        parent_collection.update_one(
            {"_id": ObjectId(record_id)},
            {
                "$set": {
                    "name": request.POST.get("name"),
                    "code": request.POST.get("code"),
                    "child_ids": child_ids,
                    "updated_at": datetime.now(),
                }
            },
        )

        # Reset all children parent reference
        child_collection.update_many(
            {"parent_id": ObjectId(record_id)}, {"$set": {"parent_id": None}}
        )

        # Set new children
        if child_ids:
            child_collection.update_many(
                {"_id": {"$in": child_ids}},
                {"$set": {"parent_id": ObjectId(record_id)}},
            )

        messages.success(request, "Parent Tool Updated Successfully!")

    return redirect("parent_table")


@mongo_login_required
def delete_parent_tool(request, parent_id):
    """Delete Parent Tool."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    parent_collection = db["tool_management_parent_master"]
    child_collection = db["tool_management_child_master"]

    # Remove parent reference from children
    child_collection.update_many(
        {"parent_id": ObjectId(parent_id)}, {"$set": {"parent_id": None}}
    )

    parent_collection.delete_one({"_id": ObjectId(parent_id)})

    messages.success(request, "Parent Tool Deleted Successfully!")

    return redirect("parent_table")


@mongo_login_required
def assemble_parent(request, parent_id):
    """Assemble Parent."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    collection = db["tool_management_parent_master"]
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
def assemble_parent_tool(request, record_id):
    """Assemble Parent Tool."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    parent_col = db["tool_management_parent_master"]
    history_col = db["tool_management_assembly_history"]

    if request.method == "POST":

        barcode = request.POST.get("barcode")

        history_col.insert_one(
            {
                "parent_id": ObjectId(record_id),
                "barcode": barcode,
                "assembled_at": datetime.now(),
            }
        )

        parent_col.update_one(
            {"_id": ObjectId(record_id)},
            {
                "$inc": {"tool_count": 1},
                "$set": {"status": "assembled", "updated_at": datetime.now()},
            },
        )

        messages.success(request, "Tool Assembled Successfully!")

    return redirect("parent_table")


@mongo_login_required
def child_table_view(request):
    """Child Table View."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    child_collection = db["tool_management_child_master"]
    item_collection = db["tool_management_child_items"]

    children = list(child_collection.find({"type": "child"}).sort("created_at", -1))

    for c in children:
        child_id = str(c["_id"])
        c["id"] = child_id

        # ✅ COUNT FROM ITEM COLLECTION
        item_count = item_collection.count_documents({"parent_id": child_id})

        c["tool_count"] = item_count

        c["created_at"] = (
            c.get("created_at").strftime("%Y-%m-%d %H:%M:%S")
            if c.get("created_at")
            else "-"
        )
        c["updated_at"] = (
            c.get("updated_at").strftime("%Y-%m-%d %H:%M:%S")
            if c.get("updated_at")
            else "-"
        )

    return render(request, "Tool/tool_child_tabe.html", {"children": children})


@mongo_login_required
def add_child_tool(request):
    """Add Child Tool."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_child_master"]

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

    return redirect("child_table")


@mongo_login_required
def update_child_tool(request, record_id):
    """Update Child Tool."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    collection = db["tool_management_child_master"]

    if request.method == "POST":
        collection.update_one(
            {"_id": ObjectId(record_id)},
            {
                "$set": {
                    "name": request.POST.get("name"),
                    "code": request.POST.get("code"),
                    "updated_at": datetime.now(),
                }
            },
        )

        messages.success(request, "Child Tool Updated Successfully!")

    return redirect("child_table")


@mongo_login_required
def delete_child_tool(request, child_id):
    """Delete Child Tool."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    collection = db["tool_management_child_master"]

    # Remove child from any parent child_ids list
    collection.update_many(
        {"child_ids": ObjectId(child_id)}, {"$pull": {"child_ids": ObjectId(child_id)}}
    )

    # Delete child
    collection.delete_one({"_id": ObjectId(child_id)})

    return redirect("child_table")


@mongo_login_required
def add_child_item(request, record_id):
    """Add Child Item."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_child_items"]

    if request.method == "POST":
        collection.insert_one(
            {
                "type": "item",
                "parent_id": record_id,
                "name": request.POST.get("name"),
                "description": request.POST.get("description"),
                "barcode": request.POST.get("barcode"),
                "max_life_time": int(request.POST.get("lifetime")),
                "used_life_time": 0,
                "remaining_life_time": int(request.POST.get("lifetime")),
                "created_at": datetime.now(),
                "updated_at": datetime.now(),
            }
        )
        messages.success(request, "Item Added Successfully!")

    return redirect("child_items", record_id=record_id)


@mongo_login_required
def update_child_item(request, record_id):
    """Update Child Item."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_child_items"]

    item = collection.find_one({"_id": ObjectId(record_id)})
    parent_id = item.get("parent_id")

    if request.method == "POST":
        lifetime = int(request.POST.get("lifetime"))
        used = item.get("used_life_time", 0)

        collection.update_one(
            {"_id": ObjectId(record_id)},
            {
                "$set": {
                    "name": request.POST.get("name"),
                    "description": request.POST.get("description"),
                    "barcode": request.POST.get("barcode"),
                    "max_life_time": lifetime,
                    "remaining_life_time": lifetime - used,
                    "updated_at": datetime.now(),
                }
            },
        )

        messages.success(request, "Item Updated Successfully!")

    return redirect("child_items", record_id=parent_id)


@mongo_login_required
def child_items_view(request, record_id):
    """Child Items View."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    master_collection = db["tool_management_child_master"]
    item_collection = db["tool_management_child_items"]

    # ✅ Get child tool from master collection
    child_tool = master_collection.find_one({"_id": ObjectId(record_id)})

    if not child_tool:
        return redirect("child_table")  # Safety check

    child_tool["id"] = str(child_tool["_id"])

    # ✅ Get items from item collection
    items = list(item_collection.find({"parent_id": record_id}))

    for i in items:
        i["id"] = str(i["_id"])
        i["created_at"] = (
            i.get("created_at").strftime("%Y-%m-%d %H:%M:%S")
            if i.get("created_at")
            else "-"
        )
        i["updated_at"] = (
            i.get("updated_at").strftime("%Y-%m-%d %H:%M:%S")
            if i.get("updated_at")
            else "-"
        )

    # Optional: left side list
    child_tools = list(master_collection.find({"type": "child"}))
    for c in child_tools:
        c["id"] = str(c["_id"])

    return render(
        request,
        "Tool/chil_tool_items.html",
        {
            "child_tool": child_tool,
            "child_tools": child_tools,
            "items": items,
        },
    )


@mongo_login_required
def delete_child_item(request, record_id):
    """Delete Child Item."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_child_items"]

    item = collection.find_one({"_id": ObjectId(record_id)})
    parent_id = item.get("parent_id")

    collection.delete_one({"_id": ObjectId(record_id)})

    messages.success(request, "Item Deleted Successfully!")

    return redirect("child_items", record_id=parent_id)


@mongo_login_required
def coil_table_view(request):
    """Coil Table View."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_coil_master"]
    item_collection = db["tool_management_coil_items"]

    coils = list(collection.find({"type": "coil"}).sort("created_at", -1))

    for c in coils:
        coil_id = str(c["_id"])
        c["id"] = coil_id

        # 🔥 Count items under this coil
        item_count = item_collection.count_documents({"parent_id": coil_id})

        c["coil_count"] = item_count

        c["created_at"] = (
            c.get("created_at").strftime("%Y-%m-%d %H:%M:%S")
            if c.get("created_at")
            else "-"
        )
        c["updated_at"] = (
            c.get("updated_at").strftime("%Y-%m-%d %H:%M:%S")
            if c.get("updated_at")
            else "-"
        )

    return render(
        request, "Tool/tool_coil_table.html", {"coils": coils, "active_tab": "coil"}
    )


@mongo_login_required
def add_coil(request):
    """Add Coil."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_coil_master"]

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

    return redirect("coil_table")


@mongo_login_required
def update_coil(request, record_id):
    """Update Coil."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_coil_master"]

    if request.method == "POST":
        collection.update_one(
            {"_id": ObjectId(record_id)},
            {
                "$set": {
                    "name": request.POST.get("name"),
                    "code": request.POST.get("code"),
                    "updated_at": datetime.now(),
                }
            },
        )
        messages.success(request, "Coil Updated Successfully!")

    return redirect("coil_table")


@mongo_login_required
def delete_coil(request, coil_id):
    """Delete Coil."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    collection = db["tool_management_coil_master"]

    collection.delete_one({"_id": ObjectId(coil_id)})

    return redirect("coil_table")


@mongo_login_required
def coil_items_view(request, record_id):
    """Coil Items View."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    master_collection = db["tool_management_coil_master"]
    item_collection = db["tool_management_coil_items"]

    # ✅ Get coil from master
    coil = master_collection.find_one({"_id": ObjectId(record_id)})

    if not coil:
        return redirect("coil_table")

    coil["id"] = str(coil["_id"])

    # ✅ Get items under this coil
    items = list(item_collection.find({"parent_id": record_id}))

    for i in items:
        i["id"] = str(i["_id"])
        i["created_at"] = (
            i.get("created_at").strftime("%Y-%m-%d %H:%M:%S")
            if i.get("created_at")
            else "-"
        )
        i["updated_at"] = (
            i.get("updated_at").strftime("%Y-%m-%d %H:%M:%S")
            if i.get("updated_at")
            else "-"
        )

    return render(
        request,
        "Tool/coil_tool_items.html",
        {"coil": coil, "items": items, "active_tab": "coil"},
    )


@mongo_login_required
def add_coil_item(request, record_id):
    """Add Coil Item."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_coil_items"]

    if request.method == "POST":
        lifetime = int(request.POST.get("lifetime"))

        collection.insert_one(
            {
                "type": "coil_item",
                "parent_id": record_id,
                "name": request.POST.get("name"),
                "description": request.POST.get("description"),
                "barcode": request.POST.get("barcode"),
                "max_life_time": lifetime,
                "used_life_time": 0,
                "remaining_life_time": lifetime,
                "created_at": datetime.now(),
                "updated_at": datetime.now(),
            }
        )

        messages.success(request, "Coil Item Added Successfully!")

    return redirect("coil_items", record_id=record_id)


@mongo_login_required
def update_coil_item(request, record_id):
    """Update Coil Item."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_coil_items"]

    item = collection.find_one({"_id": ObjectId(record_id)})
    parent_id = item.get("parent_id")

    if request.method == "POST":
        lifetime = int(request.POST.get("lifetime"))
        used = item.get("used_life_time", 0)

        collection.update_one(
            {"_id": ObjectId(record_id)},
            {
                "$set": {
                    "name": request.POST.get("name"),
                    "description": request.POST.get("description"),
                    "barcode": request.POST.get("barcode"),
                    "max_life_time": lifetime,
                    "remaining_life_time": lifetime - used,
                    "updated_at": datetime.now(),
                }
            },
        )

        messages.success(request, "Coil Item Updated Successfully!")

    return redirect("coil_items", record_id=parent_id)


@mongo_login_required
def delete_coil_item(request, record_id):
    """Delete Coil Item."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)
    collection = db["tool_management_coil_items"]

    item = collection.find_one({"_id": ObjectId(record_id)})
    parent_id = item.get("parent_id")

    collection.delete_one({"_id": ObjectId(record_id)})

    messages.success(request, "Coil Item Deleted Successfully!")

    return redirect("coil_items", record_id=parent_id)


@mongo_login_required
def parent_assemble_view(request, record_id):
    """Parent Assemble View."""
    plant_code = request.session.get("plant_code")
    db = get_db_connection_machine(plant_code)

    parent_col = db["tool_management_parent_master"]
    child_col = db["tool_management_child_master"]
    item_col = db["tool_management_child_items"]

    parent = parent_col.find_one({"_id": ObjectId(record_id)})
    parent["id"] = str(parent["_id"])

    children = list(child_col.find({"_id": {"$in": parent.get("child_ids", [])}}))

    for c in children:
        c["id"] = str(c["_id"])
        c["items"] = list(item_col.find({"parent_id": c["id"]}))

        for i in c["items"]:
            i["id"] = str(i["_id"])

    return render(
        request,
        "Tool/parent_assemble.html",
        {
            "parent": parent,
            "children": children,
        },
    )
