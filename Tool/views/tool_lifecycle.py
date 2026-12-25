"""Tool Life Cycle Management: masters, entries and calculations.

Masters are stored in a single collection with a ``category`` field so the
same add/edit/delete API serves all five master categories. Existing entries
for a category are never re-created when a master list is loaded.
"""

import json
import math
from datetime import datetime

from bson import ObjectId
from bson.errors import InvalidId
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from core.decorators.plant_access import (
    block_if_readonly_view,
    require_home_plant_write,
)
from core.mongo_connection import get_db_connection_machine
from core.views.logs import PMS_logs

MASTER_COLLECTION = "tool_lifecycle_masters"
ENTRY_COLLECTION = "tool_lifecycle_entries"

MASTER_CATEGORIES = {
    "team_leader": "Team Leader",
    "mfg_responsible": "MFG Responsible",
    "week": "Week",
    "cutting_element": "Main Cutting Element Name",
    "starting_stage": "Starting Stage",
}

WEEK_MASTER_VALUES = ["I", "II", "III", "IV", "V"]


def _db(request):
    return get_db_connection_machine(request.session.get("plant_code"))


def _to_int(value, default=None):
    try:
        if value is None or value == "":
            return default
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _calc_monthly_strokes(blanking_qty, cavities):
    """S.No 7: schedule qty divided by cavity count (cavities must be > 0)."""
    blanking_qty = _to_int(blanking_qty, 0) or 0
    cavities = _to_int(cavities, 0) or 0
    if blanking_qty <= 0 or cavities <= 0:
        return 0
    return int(math.ceil(blanking_qty / cavities))


def _calc_spare_required(strokes_qty, avg_life):
    """S.No 11: schedule strokes divided by average element life."""
    strokes_qty = _to_int(strokes_qty, 0) or 0
    avg_life = _to_int(avg_life, 0) or 0
    if strokes_qty <= 0 or avg_life <= 0:
        return 0
    return int(math.ceil(strokes_qty / avg_life))


def _calc_additional_20(spare_required):
    """S.No 12: additional 20% of the required spare quantity."""
    spare_required = _to_int(spare_required, 0) or 0
    if spare_required <= 0:
        return 0
    return int(round(spare_required * 0.20))


def _calc_net_spare(spare_required, additional_20):
    """S.No 13: net spare required for this month."""
    return max(0, (_to_int(spare_required, 0) or 0) + (_to_int(additional_20, 0) or 0))


def _calc_balance(net_spare, finished_stock):
    """S.No 15: net spare minus finished stock available (never negative)."""
    net_spare = _to_int(net_spare, 0) or 0
    finished_stock = _to_int(finished_stock, 0) or 0
    return max(0, net_spare - finished_stock)


def _calc_all(form):
    """Compute every auto-calculated field from raw form values."""
    blanking_qty = _to_int(form.get("monthly_blank_qty"), 0) or 0
    cavities = _to_int(form.get("no_of_cavities") or form.get("cavities"), 0) or 0
    avg_life = _to_int(form.get("avg_element_life"), 0) or 0
    finished_stock = _to_int(form.get("finished_stock"), 0) or 0

    strokes_qty = _calc_monthly_strokes(blanking_qty, cavities)
    spare_required = _calc_spare_required(strokes_qty, avg_life)
    additional_20 = _calc_additional_20(spare_required)
    net_spare = _calc_net_spare(spare_required, additional_20)
    balance = _calc_balance(net_spare, finished_stock)

    return {
        "monthly_blank_strokes": strokes_qty,
        "spare_required_this_month": spare_required,
        "additional_20_spare": additional_20,
        "net_spare_required": net_spare,
        "balance_to_manufacture": balance,
    }


def _clean_master_payload(payload):
    category = (payload.get("category") or "").strip().lower()
    if category not in MASTER_CATEGORIES:
        return None, "Invalid master category."

    raw_name = payload.get("name") or (payload.get("names") or [""])[0]
    if category == "week":
        name = (raw_name or "").strip().upper()
        if name not in WEEK_MASTER_VALUES:
            return None, "Week master only accepts I / II / III / IV / V."
    else:
        name = (raw_name or "").strip().upper()

    if not name:
        return None, "Name is required."

    return {"category": category, "name": name}, None


def _duplicate_check(col, category, name, exclude_id=None):
    query = {"category": category, "name": name}
    if exclude_id is not None:
        query["_id"] = {"$ne": exclude_id}
    return col.find_one(query)


def _format_date(value):
    if not value:
        return "-"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    return str(value)


def _master_docs(col, category):
    docs = list(col.find({"category": category}).sort("name", 1))
    return [
        {"id": str(d["_id"]), "sno": i + 1, "name": d.get("name", "")}
        for i, d in enumerate(docs)
    ]


def _master_name_lookup(col, ids):
    """Resolve a batch of master ids to their names."""
    valid_ids = [i for i in ids if i and ObjectId.is_valid(i)]
    names = {}
    if not valid_ids:
        return names
    for doc in col.find({"_id": {"$in": [ObjectId(i) for i in valid_ids]}}):
        names[str(doc["_id"])] = doc.get("name", "")
    return names


# ---------------------------------------------------------------------------
# Main page
# ---------------------------------------------------------------------------
def tool_lifecycle_main(request):
    """Tool Life Cycle Management landing page."""
    if not request.session.get("plant_code"):
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    return render(request, "Tool_Lifecycle/tool_lifecycle_main.html")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
def tool_lifecycle_dashboard(request):
    """Tool Life Cycle Management dashboard (KPIs + recent activity)."""
    if not request.session.get("plant_code"):
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = _db(request)
    entry_col = db[ENTRY_COLLECTION]
    master_col = db[MASTER_COLLECTION]

    total_entries = entry_col.count_documents({})
    total_masters = master_col.count_documents({})
    draft_entries = entry_col.count_documents({"status": "Draft"})
    approved_entries = entry_col.count_documents({"status": "Approved"})
    completed_entries = entry_col.count_documents({"status": "Completed"})
    rejected_entries = entry_col.count_documents({"status": "Rejected"})

    open_entries = total_entries - completed_entries - rejected_entries

    recent = []
    for doc in entry_col.find({}).sort("created_at", -1).limit(10):
        item = {
            "id": str(doc["_id"]),
            "team_leader": doc.get("team_leader_id", ""),
            "mfg_responsible": doc.get("mfg_responsible_id", ""),
            "week": doc.get("week_id", ""),
            "cutting_element": doc.get("cutting_element_id", ""),
            "net_spare_required": (doc.get("calculated") or {}).get(
                "net_spare_required", 0
            ),
            "balance_to_manufacture": (doc.get("calculated") or {}).get(
                "balance_to_manufacture", 0
            ),
            "target_completion_date": _format_date(doc.get("target_completion_date")),
            "status": doc.get("status", "Draft"),
        }
        recent.append(item)

    ids = [
        value
        for item in recent
        for value in (
            item["team_leader"],
            item["mfg_responsible"],
            item["week"],
            item["cutting_element"],
        )
        if value
    ]
    names = _master_name_lookup(master_col, ids)
    for item in recent:
        item["team_leader_name"] = names.get(item["team_leader"], "-")
        item["mfg_responsible_name"] = names.get(item["mfg_responsible"], "-")
        item["week_name"] = names.get(item["week"], "-")
        item["cutting_element_name"] = names.get(item["cutting_element"], "-")

    category_counts = []
    for key, label in MASTER_CATEGORIES.items():
        category_counts.append(
            {
                "category": key,
                "category_name": label,
                "count": master_col.count_documents({"category": key}),
            }
        )

    context = {
        "total_entries": total_entries,
        "total_masters": total_masters,
        "draft_entries": draft_entries,
        "approved_entries": approved_entries,
        "completed_entries": completed_entries,
        "rejected_entries": rejected_entries,
        "open_entries": open_entries,
        "recent_entries": recent,
        "category_counts": category_counts,
    }

    return render(request, "Tool_Lifecycle/tool_lifecycle_dashboard.html", context)


# ---------------------------------------------------------------------------
# Master Management
# ---------------------------------------------------------------------------
@require_home_plant_write
def master_management(request):
    """Master Management page with the five master categories."""
    if not request.session.get("plant_code"):
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = _db(request)
    col = db[MASTER_COLLECTION]

    if request.method == "POST" and request.content_type == "application/json":
        try:
            payload = json.loads(request.body)
            names = payload.get("names")
            category = (payload.get("category") or "").strip().lower()

            if not names:
                clean, error = _clean_master_payload(payload)
                if error:
                    return JsonResponse({"status": "error", "msg": error}, status=400)
                names = [clean["name"]]
                category = clean["category"]

            if category not in MASTER_CATEGORIES:
                return JsonResponse(
                    {"status": "error", "msg": "Invalid master category."}, status=400
                )

            inserted = 0
            for raw_name in names:
                if category == "week":
                    name = (raw_name or "").strip().upper()
                    if name not in WEEK_MASTER_VALUES:
                        return JsonResponse(
                            {
                                "status": "error",
                                "msg": "Week master only accepts I / II / III / IV / V.",
                            },
                            status=400,
                        )
                else:
                    name = (raw_name or "").strip().upper()

                if not name:
                    continue

                if _duplicate_check(col, category, name):
                    continue

                col.insert_one(
                    {
                        "category": category,
                        "category_name": MASTER_CATEGORIES[category],
                        "name": name,
                        "created_at": datetime.utcnow(),
                    }
                )
                inserted += 1

            if inserted:
                PMS_logs(
                    module="Tool Life Cycle Master",
                    level="INFO",
                    message=f"Masters added: {MASTER_CATEGORIES.get(category, category)}",
                    request=request,
                    extra_data={"category": category, "count": inserted},
                )
            return JsonResponse({"status": "success", "count": inserted})
        except Exception as e:
            PMS_logs(
                module="Tool Life Cycle Master",
                level="ERROR",
                message=f"Failed to add master: {e}",
                request=request,
            )
            return JsonResponse({"status": "error", "msg": str(e)}, status=500)

    if request.GET.get("ajax"):
        try:
            category = request.GET.get("category", "").strip().lower()
            if not category:
                # Return all categories for the master page list.
                rows = []
                for key, label in MASTER_CATEGORIES.items():
                    rows.extend(
                        {
                            "id": row["id"],
                            "sno": row["sno"],
                            "name": row["name"],
                            "category": key,
                            "category_name": label,
                        }
                        for row in _master_docs(col, key)
                    )
                return JsonResponse({"rows": rows, "category": ""})

            if category not in MASTER_CATEGORIES:
                return JsonResponse(
                    {"status": "error", "msg": "Invalid category"}, status=400
                )

            rows = _master_docs(col, category)
            return JsonResponse(
                {
                    "rows": [
                        {
                            **row,
                            "category": category,
                            "category_name": MASTER_CATEGORIES[category],
                        }
                        for row in rows
                    ],
                    "category": category,
                }
            )
        except Exception as e:
            PMS_logs(
                module="Tool Life Cycle Master",
                level="ERROR",
                message=f"Failed to fetch master list: {e}",
                request=request,
            )
            return JsonResponse({"rows": []})

    if request.method == "POST":
        # Traditional form submit fallback (used by the entry form's hidden ids).
        category = (request.POST.get("category") or "").strip().lower()
        name = (request.POST.get("name") or "").strip().upper()
        clean, error = _clean_master_payload({"category": category, "name": name})
        if error:
            messages.error(request, error)
            return redirect("tool_lifecycle_masters")

        if _duplicate_check(col, clean["category"], clean["name"]):
            messages.error(
                request,
                f"{clean['name']} already exists in {MASTER_CATEGORIES[clean['category']]}.",
            )
            return redirect("tool_lifecycle_masters")

        col.insert_one(
            {
                "category": clean["category"],
                "category_name": MASTER_CATEGORIES[clean["category"]],
                "name": clean["name"],
                "created_at": datetime.utcnow(),
            }
        )
        messages.success(request, f"Master '{clean['name']}' added successfully.")
        return redirect("tool_lifecycle_masters")

    return render(request, "Tool_Lifecycle/tool_lifecycle_masters.html")


@block_if_readonly_view
def tool_lifecycle_master_update(request):
    """Update a single master record (AJAX/JSON)."""
    if request.method != "POST":
        return JsonResponse(
            {"status": "error", "msg": "Method not allowed"}, status=405
        )

    try:
        data = (
            json.loads(request.body)
            if request.content_type == "application/json"
            else request.POST
        )
        record_id = (data.get("id") or "").strip()
        if not record_id or not ObjectId.is_valid(record_id):
            return JsonResponse(
                {"status": "error", "msg": "Invalid record ID"}, status=400
            )

        clean, error = _clean_master_payload(data)
        if error:
            return JsonResponse({"status": "error", "msg": error}, status=400)

        db = _db(request)
        col = db[MASTER_COLLECTION]

        if _duplicate_check(col, clean["category"], clean["name"], ObjectId(record_id)):
            return JsonResponse(
                {"status": "error", "msg": "This name already exists in the category."},
                status=400,
            )

        col.update_one(
            {"_id": ObjectId(record_id)},
            {"$set": {"category": clean["category"], "name": clean["name"]}},
        )

        PMS_logs(
            module="Tool Life Cycle Master",
            level="INFO",
            message=f"Master updated: {clean['name']}",
            request=request,
            extra_data={"master_id": record_id, "name": clean["name"]},
        )
        return JsonResponse({"status": "success"})
    except Exception as e:
        PMS_logs(
            module="Tool Life Cycle Master",
            level="ERROR",
            message=f"Failed to update master: {e}",
            request=request,
        )
        return JsonResponse({"status": "error", "msg": str(e)}, status=500)


@block_if_readonly_view
def tool_lifecycle_master_delete(request):
    """Delete a single master record (AJAX/JSON)."""
    if request.method != "POST":
        return JsonResponse(
            {"status": "error", "msg": "Method not allowed"}, status=405
        )

    try:
        data = (
            json.loads(request.body)
            if request.content_type == "application/json"
            else request.POST
        )
        record_id = (data.get("id") or "").strip()
        if not record_id or not ObjectId.is_valid(record_id):
            return JsonResponse(
                {"status": "error", "msg": "Invalid record ID"}, status=400
            )

        db = _db(request)
        col = db[MASTER_COLLECTION]

        if col.delete_one({"_id": ObjectId(record_id)}).deleted_count == 0:
            return JsonResponse(
                {"status": "error", "msg": "Record not found"}, status=404
            )

        PMS_logs(
            module="Tool Life Cycle Master",
            level="WARNING",
            message="Master record deleted",
            request=request,
            extra_data={"master_id": record_id},
        )
        return JsonResponse({"status": "deleted"})
    except Exception as e:
        PMS_logs(
            module="Tool Life Cycle Master",
            level="ERROR",
            message=f"Failed to delete master: {e}",
            request=request,
        )
        return JsonResponse({"status": "error", "msg": str(e)}, status=500)


# ---------------------------------------------------------------------------
# Entry form
# ---------------------------------------------------------------------------
def _load_entry_options(request, record=None):
    """Populate every master dropdown from the masters collection."""
    col = _db(request)[MASTER_COLLECTION]
    options = {}
    for key, label in MASTER_CATEGORIES.items():
        options[key] = _master_docs(col, key)

    if record is None:
        record = {}

    form_values = {
        "team_leader": record.get("team_leader_id", ""),
        "mfg_responsible": record.get("mfg_responsible_id", ""),
        "week": record.get("week_id", ""),
        "cutting_element": record.get("cutting_element_id", ""),
        "starting_stage": record.get("starting_stage_id", ""),
        "monthly_blank_qty": record.get("monthly_blank_qty", ""),
        "week_qty": record.get("week_qty", ""),
        "no_of_cavities": record.get("no_of_cavities", ""),
        "avg_element_life": record.get("average_element_life", ""),
        "running_spare_available_life": record.get("running_spare_available_life", ""),
        "finished_stock": record.get("finished_stock_available", ""),
        "team_leader_confirmation_qty": record.get("team_leader_confirmation_qty", ""),
        "request_date": record.get("request_date", ""),
        "requested_by": record.get("requested_by", ""),
        "starting_date": record.get("starting_date", ""),
        "target_completion_date": record.get("target_completion_date", ""),
        "completion_date": record.get("completion_date", ""),
        "remarks": record.get("remarks", ""),
        "sno": record.get("sno", ""),
        "id": str(record.get("_id", "")) if record.get("_id") else "",
        "status": record.get("status", "Draft"),
    }

    calculated = record.get("calculated") or {}
    form_values.update(calculated)

    # Calculated fields are read-only; keep their server values unless absent.
    for key in (
        "monthly_blank_strokes",
        "spare_required_this_month",
        "additional_20_spare",
        "net_spare_required",
        "balance_to_manufacture",
    ):
        form_values.setdefault(key, "")

    # Resolve master ids to names for display.
    id_fields = {
        "team_leader_id": "team_leader",
        "mfg_responsible_id": "mfg_responsible",
        "week_id": "week",
        "cutting_element_id": "cutting_element",
        "starting_stage_id": "starting_stage",
    }
    ids = [v for v in (record.get(k) for k in id_fields) if v]
    names = _master_name_lookup(col, ids) if ids else {}
    form_values.update(
        {
            "team_leader_name": names.get(record.get("team_leader_id"), ""),
            "mfg_responsible_name": names.get(record.get("mfg_responsible_id"), ""),
            "week_name": names.get(record.get("week_id"), ""),
            "cutting_element_name": names.get(record.get("cutting_element_id"), ""),
            "starting_stage_name": names.get(record.get("starting_stage_id"), ""),
        }
    )

    return options, form_values


@require_home_plant_write
def tool_lifecycle_entry(request):
    """Tool Life Cycle entry form (Add New Entry)."""
    if not request.session.get("plant_code"):
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = _db(request)
    entry_col = db[ENTRY_COLLECTION]

    if request.method == "POST":
        record_id = request.POST.get("record_id", "")
        try:
            record = None
            if record_id:
                if not ObjectId.is_valid(record_id):
                    raise ValueError("Invalid record id")
                record = entry_col.find_one({"_id": ObjectId(record_id)})
                if not record:
                    messages.error(request, "Entry record not found.")
                    return redirect("tool_lifecycle_entry")

            form = request.POST
            calculated = _calc_all(form)

            doc = {
                "team_leader_id": form.get("team_leader", ""),
                "mfg_responsible_id": form.get("mfg_responsible", ""),
                "week_id": form.get("week", ""),
                "cutting_element_id": form.get("cutting_element", ""),
                "starting_stage_id": form.get("starting_stage", ""),
                "monthly_blank_qty": _to_int(form.get("monthly_blank_qty"), 0) or 0,
                "week_qty": _to_int(form.get("week_qty"), 0) or 0,
                "no_of_cavities": _to_int(form.get("no_of_cavities"), 0) or 0,
                "average_element_life": _to_int(form.get("avg_element_life"), 0) or 0,
                "running_spare_available_life": _to_int(
                    form.get("running_spare_available_life"), 0
                )
                or 0,
                "finished_stock_available": _to_int(form.get("finished_stock"), 0) or 0,
                "team_leader_confirmation_qty": _to_int(
                    form.get("team_leader_confirmation_qty"), 0
                )
                or 0,
                "requested_by": form.get("requested_by")
                or request.session.get("employee_name")
                or "",
                "status": record.get("status", "Draft") if record_id else "Draft",
                "request_date": form.get("request_date") or None,
                "starting_date": form.get("starting_date") or None,
                "target_completion_date": form.get("target_completion_date") or None,
                "completion_date": form.get("completion_date") or None,
                "remarks": form.get("remarks", ""),
                "calculated": calculated,
                "updated_at": datetime.utcnow(),
            }

            mandatory = {
                "Team Leader": doc["team_leader_id"],
                "MFG Responsible": doc["mfg_responsible_id"],
                "Monthly Blanking Schedule Qty": doc["monthly_blank_qty"],
                "Week": doc["week_id"],
                "No. of Cavities": doc["no_of_cavities"],
                "Main Cutting Element Name": doc["cutting_element_id"],
                "Average Element Life (Stroke Qty)": doc["average_element_life"],
                "Starting Stage": doc["starting_stage_id"],
            }

            missing = [
                label for label, value in mandatory.items() if value in (None, "")
            ]
            if missing:
                messages.error(
                    request,
                    "Mandatory fields are required: " + ", ".join(missing),
                )
                return redirect(
                    "tool_lifecycle_entry" + (f"?id={record_id}" if record_id else "")
                )

            for key, value in doc.items():
                if key == "calculated":
                    continue
                if isinstance(value, datetime):
                    doc[key] = value

            if record_id:
                entry_col.update_one({"_id": ObjectId(record_id)}, {"$set": doc})
                messages.success(request, "Entry updated successfully.")
                return redirect(f"{reverse('tool_lifecycle_entry')}?id={record_id}")

            doc["created_at"] = datetime.utcnow()
            entry_col.insert_one(doc)
            messages.success(request, "Entry saved successfully.")
            return redirect("tool_lifecycle_entry_list")
        except Exception as e:
            PMS_logs(
                module="Tool Life Cycle Entry",
                level="ERROR",
                message=f"Failed to save entry: {e}",
                request=request,
            )
            messages.error(request, f"Failed to save entry: {e}")
            return redirect(
                "tool_lifecycle_entry" + (f"?id={record_id}" if record_id else "")
            )

    record_id = request.GET.get("id", "")
    record = None
    if record_id:
        try:
            record = entry_col.find_one({"_id": ObjectId(record_id)})
        except InvalidId:
            record = None
        if not record:
            messages.error(request, "Entry record not found.")
            return redirect("tool_lifecycle_entry_list")

    options, form_values = _load_entry_options(request, record)
    form_values["readonly"] = request.GET.get("view") == "1"
    return render(
        request,
        "Tool_Lifecycle/tool_lifecycle_entry.html",
        {"masters": options, "form": form_values},
    )


@block_if_readonly_view
def tool_lifecycle_entry_update(request, record_id):
    """Update an existing entry (AJAX fallback / traditional submit)."""
    if request.method != "POST":
        return JsonResponse(
            {"status": "error", "msg": "Method not allowed"}, status=405
        )

    try:
        data = (
            json.loads(request.body)
            if request.content_type == "application/json"
            else request.POST
        )
        record_id = (data.get("record_id") or "").strip() or (record_id or "").strip()
        if not record_id or not ObjectId.is_valid(record_id):
            return JsonResponse(
                {"status": "error", "msg": "Invalid record ID"}, status=400
            )

        entry_col = _db(request)[ENTRY_COLLECTION]
        if not entry_col.find_one({"_id": ObjectId(record_id)}):
            return JsonResponse(
                {"status": "error", "msg": "Record not found"}, status=404
            )

        calculated = _calc_all(data)
        entry_col.update_one(
            {"_id": ObjectId(record_id)},
            {
                "$set": {
                    "team_leader_id": data.get("team_leader", ""),
                    "mfg_responsible_id": data.get("mfg_responsible", ""),
                    "week_id": data.get("week", ""),
                    "cutting_element_id": data.get("cutting_element", ""),
                    "starting_stage_id": data.get("starting_stage", ""),
                    "monthly_blank_qty": _to_int(data.get("monthly_blank_qty"), 0) or 0,
                    "week_qty": _to_int(data.get("week_qty"), 0) or 0,
                    "no_of_cavities": _to_int(data.get("no_of_cavities"), 0) or 0,
                    "average_element_life": _to_int(data.get("avg_element_life"), 0)
                    or 0,
                    "running_spare_available_life": _to_int(
                        data.get("running_spare_available_life"), 0
                    )
                    or 0,
                    "finished_stock_available": _to_int(data.get("finished_stock"), 0)
                    or 0,
                    "team_leader_confirmation_qty": _to_int(
                        data.get("team_leader_confirmation_qty"), 0
                    )
                    or 0,
                    "requested_by": data.get("requested_by")
                    or request.session.get("employee_name")
                    or "",
                    "request_date": data.get("request_date") or None,
                    "starting_date": data.get("starting_date") or None,
                    "target_completion_date": data.get("target_completion_date")
                    or None,
                    "completion_date": data.get("completion_date") or None,
                    "remarks": data.get("remarks", ""),
                    "calculated": calculated,
                    "updated_at": datetime.utcnow(),
                }
            },
        )
        return JsonResponse({"status": "success"})
    except Exception as e:
        PMS_logs(
            module="Tool Life Cycle Entry",
            level="ERROR",
            message=f"Failed to update entry: {e}",
            request=request,
        )
        return JsonResponse({"status": "error", "msg": str(e)}, status=500)


# ---------------------------------------------------------------------------
# Listing
# ---------------------------------------------------------------------------
def tool_lifecycle_entry_list(request):
    """Listing page with search/filters and Tabulator loading."""
    if not request.session.get("plant_code"):
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    col = _db(request)[MASTER_COLLECTION]

    def options(category):
        return _master_docs(col, category)

    today_year = datetime.utcnow().year
    context = {
        "months": [
            {"value": m, "label": datetime(today_year, m, 1).strftime("%B %Y")}
            for m in range(1, 13)
        ],
        "years": list(range(today_year - 5, today_year + 1)),
        "team_leaders": options("team_leader"),
        "elements": options("cutting_element"),
    }
    return render(request, "Tool_Lifecycle/tool_lifecycle_list.html", context)


def tool_lifecycle_entry_data(request):
    """AJAX payload for the entry listing (with filters)."""
    if request.GET.get("ajax") != "1":
        return JsonResponse({"rows": []})

    try:
        entry_col = _db(request)[ENTRY_COLLECTION]
        master_col = _db(request)[MASTER_COLLECTION]

        month = request.GET.get("month", "").strip()
        year = request.GET.get("year", "").strip()
        team_leader = request.GET.get("team_leader", "").strip()
        element_name = request.GET.get("element_name", "").strip()

        query = {}
        if team_leader:
            query["team_leader_id"] = team_leader
        if element_name:
            query["cutting_element_id"] = element_name

        if month and year:
            start = datetime(int(year), int(month), 1)
            if int(month) == 12:
                next_month = datetime(int(year) + 1, 1, 1)
            else:
                next_month = datetime(int(year), int(month) + 1, 1)
            query["$or"] = [
                {"target_completion_date": {"$gte": start, "$lt": next_month}},
                {"completion_date": {"$gte": start, "$lt": next_month}},
                {"starting_date": {"$gte": start, "$lt": next_month}},
            ]
        elif month:
            query["$or"] = [
                {"target_completion_date": {"$regex": f"-{int(month):02d}-"}},
                {"completion_date": {"$regex": f"-{int(month):02d}-"}},
                {"starting_date": {"$regex": f"-{int(month):02d}-"}},
            ]
        elif year:
            query["$or"] = [
                {"target_completion_date": {"$regex": f"^{year}"}},
                {"completion_date": {"$regex": f"^{year}"}},
                {"starting_date": {"$regex": f"^{year}"}},
            ]

        rows = []
        for d in entry_col.find(query).sort("created_at", -1):
            item = dict(d)
            item["id"] = str(d["_id"])
            item["sno"] = str(len(rows) + 1)
            item["calculated"] = d.get("calculated") or {}
            item["team_leader"] = d.get("team_leader_id") or ""
            item["mfg_responsible"] = d.get("mfg_responsible_id") or ""
            item["week"] = d.get("week_id") or ""
            item["cutting_element"] = d.get("cutting_element_id") or ""
            item["starting_stage"] = d.get("starting_stage_id") or ""
            item["status"] = d.get("status", "Draft")

            calculated = item["calculated"]
            item["monthly_blank_qty"] = d.get("monthly_blank_qty", 0)
            item["net_spare_required"] = calculated.get("net_spare_required", 0)
            item["balance_to_manufacture"] = calculated.get("balance_to_manufacture", 0)
            item["target_completion_date"] = _format_date(
                d.get("target_completion_date")
            )
            item["completion_date"] = _format_date(d.get("completion_date"))

            rows.append(item)

        names = _master_name_lookup(
            master_col,
            [r["team_leader"] for r in rows if r["team_leader"]]
            + [r["mfg_responsible"] for r in rows if r["mfg_responsible"]]
            + [r["week"] for r in rows if r["week"]]
            + [r["cutting_element"] for r in rows if r["cutting_element"]]
            + [r["starting_stage"] for r in rows if r["starting_stage"]],
        )
        for row in rows:
            row["team_leader_name"] = names.get(row["team_leader"], "-")
            row["mfg_responsible_name"] = names.get(row["mfg_responsible"], "-")
            row["week_name"] = names.get(row["week"], "-")
            row["cutting_element_name"] = names.get(row["cutting_element"], "-")

        return JsonResponse({"rows": rows})
    except Exception as e:
        PMS_logs(
            module="Tool Life Cycle Entry",
            level="ERROR",
            message=f"Failed to fetch entry list: {e}",
            request=request,
        )
        return JsonResponse({"rows": []})


@block_if_readonly_view
def tool_lifecycle_entry_delete(request, record_id):
    """Delete an entry record."""
    if request.method != "POST":
        return JsonResponse(
            {"status": "error", "msg": "Method not allowed"}, status=405
        )

    try:
        if not ObjectId.is_valid(record_id):
            return JsonResponse(
                {"status": "error", "msg": "Invalid record ID"}, status=400
            )

        col = _db(request)[ENTRY_COLLECTION]
        if col.delete_one({"_id": ObjectId(record_id)}).deleted_count == 0:
            return JsonResponse(
                {"status": "error", "msg": "Record not found"}, status=404
            )

        PMS_logs(
            module="Tool Life Cycle Entry",
            level="WARNING",
            message="Entry record deleted",
            request=request,
            extra_data={"entry_id": record_id},
        )
        return JsonResponse({"status": "deleted"})
    except Exception as e:
        PMS_logs(
            module="Tool Life Cycle Entry",
            level="ERROR",
            message=f"Failed to delete entry: {e}",
            request=request,
        )
        return JsonResponse({"status": "error", "msg": str(e)}, status=500)
