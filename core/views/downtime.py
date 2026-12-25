"""Module for planned and unplanned downtime management."""

import json
import traceback
from collections import defaultdict
from datetime import datetime

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.utility.shift_utils import get_shift_dropdown_options
from core.utils import log_event
from core.views.logs import PMS_logs


def _planned_minutes_int(raw):
    """Mongo/UI may store minutes as '', None, or str — never crash int()."""
    if raw is None or raw == "":
        return 0
    try:
        return int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return 0


def Planneddowntime(request):
    """
    Renders the planned downtime entry page with a list of all machine processes.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    machine_collection = db["PMS_machine_info"]
    process = list(machine_collection.find({}))
    return render(request, "Downtime/planneddowntime.html", {"process_list": process})


def Plannedlist(request):
    """
    Renders a list of planned downtimes, optionally filtered by date range.
    Aggregates downtime minutes and details for each process and date.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    collection = db["PMS_downtime"]
    downtime_data = defaultdict(lambda: {"total_minutes": 0, "entries": []})

    start_date = None
    end_date = None

    if request.method == "POST":
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")

    for process in collection.find():
        entry_date = process.get("date")

        if start_date and end_date:
            if not start_date <= entry_date <= end_date:
                continue

        key = (process["process_name"], entry_date)

        for downtime in process.get("planned_downtime", []):
            minutes = _planned_minutes_int(downtime.get("minutes", 0))
            downtime_data[key]["total_minutes"] += minutes
            downtime_data[key]["entries"].append(
                {"break_name": downtime.get("break_name", ""), "minutes": minutes}
            )

    downtime_list = []
    for (process_name, date), data in downtime_data.items():
        downtime_list.append(
            {
                "process_name": process_name,
                "date": date,
                "total_minutes": data["total_minutes"],
                "total_hours": round(data["total_minutes"] / 60, 2),
                "entries": data["entries"],
            }
        )

    return render(
        request,
        "Downtime/plannedlist.html",
        {
            "downtime_list": downtime_list,
            "start_date": start_date,
            "end_date": end_date,
        },
    )


def add_planned_downtime(request):
    """
    Handles POST requests to add or retrieve planned downtime entries for a process.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    collection = db["PMS_downtime"]

    if request.method == "POST":
        try:
            data = json.loads(request.body)

            process_name = data.get("process_name")
            break_names = data.get("break_name")
            time_minutes = data.get("time_minutes")

            if break_names is None and time_minutes is None:
                # Just retrieve existing downtime
                existing_record = collection.find_one({"process_name": process_name})
                if existing_record:
                    return JsonResponse(
                        {
                            "success": True,
                            "data": existing_record.get("planned_downtime", []),
                        }
                    )
                return JsonResponse({"success": True, "data": []})

            # Add new downtime entries (skip empty pairs; store minutes as int)
            downtime_entries = []
            for name, minutes in zip(break_names or [], time_minutes or []):
                n = (str(name) if name is not None else "").strip()
                m = _planned_minutes_int(minutes)
                if not n or m <= 0:
                    continue
                downtime_entries.append({"break_name": n, "minutes": m})

            if not downtime_entries:
                return JsonResponse(
                    {
                        "success": False,
                        "error": "At least one break with name and positive minutes required.",
                    },
                    status=400,
                )

            existing_record = collection.find_one({"process_name": process_name})

            if existing_record:
                collection.update_one(
                    {"process_name": process_name},
                    {"$push": {"planned_downtime": {"$each": downtime_entries}}},
                )
                PMS_logs(
                    module="Downtime",
                    level="INFO",
                    message=f"Planned downtime updated for process '{process_name}'",
                    request=request,
                    extra_data={
                        "process_name": process_name,
                        "entry_count": len(downtime_entries),
                    },
                )
            else:
                new_record = {
                    "process_name": process_name,
                    "planned_downtime": downtime_entries,
                }
                collection.insert_one(new_record)
                PMS_logs(
                    module="Downtime",
                    level="INFO",
                    message=f"Planned downtime created for process '{process_name}'",
                    request=request,
                    extra_data={
                        "process_name": process_name,
                        "entry_count": len(downtime_entries),
                    },
                )

            return JsonResponse({"success": True, "redirect_url": "/plannedlist/"})

        except (json.JSONDecodeError, TypeError, ValueError) as e:
            PMS_logs(
                module="Downtime",
                level="ERROR",
                message=f"Invalid input while adding planned downtime for process '{process_name}': {e}",
                request=request,
                extra_data={"process_name": process_name},
            )
            log_event(
                request,
                2,
                f"Invalid input while adding downtime for process '{process_name}': {e}",
            )
            return JsonResponse(
                {"success": False, "error": f"Invalid input: {e}"}, status=400
            )
        except Exception:
            PMS_logs(
                module="Downtime",
                level="ERROR",
                message=f"Error adding planned downtime for process '{process_name}': {traceback.format_exc()}",
                request=request,
                extra_data={"process_name": process_name},
            )
            log_event(request, 3, traceback.format_exc())
            return JsonResponse(
                {"success": False, "error": str(traceback.format_exc())}, status=400
            )

    return JsonResponse({"success": False, "error": "Invalid method"}, status=405)


def Unplanneddowtime(request):
    """
    Renders the unplanned downtime entry page with process and reason lists.
    Provides unique code groups for filtering reasons.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    machine_collection = db["PMS_machine_info"]
    reason_collection = db["PMS_unplannedreason"]
    process = list(machine_collection.find({}))
    reason = list(reason_collection.find({}))

    unique_code_groups = list(reason_collection.distinct("CodeGroup"))
    all_shifts = get_shift_dropdown_options(plant_code, db=db)

    return render(
        request,
        "Downtime/unplanneddowntime.html",
        {
            "process_list": process,
            "reason": reason,
            "unique_code_groups": unique_code_groups,
            "all_shifts": all_shifts,
        },
    )


def get_short_text(request):
    """
    Handles POST requests to fetch short text descriptions for a given code group.
    Returns a JSON list of short texts.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    collection = db["PMS_unplannedreason"]
    if request.method == "POST":
        code_group = None
        try:
            code_group = request.POST.get("code_group")
            results = collection.find(
                {"CodeGroup": code_group}, {"_id": 0, "Text_for_Code": 1}
            )
            short_texts = [
                {"short_text": doc.get("Text_for_Code", "")} for doc in results
            ]
            return JsonResponse(short_texts, safe=False)
        except Exception as e:
            PMS_logs(
                module="Downtime",
                level="ERROR",
                message=f"Failed to fetch short text for code group '{code_group}': {e}",
                request=request,
                extra_data={"code_group": code_group},
            )
            return JsonResponse({"error": str(traceback.format_exc())}, status=500)
    return JsonResponse({"error": "Invalid request"}, status=400)


def add_unplanned_downtime(request):
    """
    Handles POST requests to add unplanned downtime entries for a process and date.
    Accepts JSON data with codes, code groups, short texts, and time in minutes.
    Updates or inserts unplanned downtime records in the database.
    Returns a JSON response indicating success or failure.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    downtime_collection = db["PMS_unplanneddowntime"]

    if request.method == "POST":
        process_name = None
        date = None
        try:
            data = json.loads(request.body)

            process_name = data.get("process_name")
            date = data.get("date")
            code_list = data.get("code", [])
            code_group_list = data.get("code_group", [])
            short_text_list = data.get("short_text", [])
            shift_list = data.get("shift", [])
            time_minutes_list = data.get("time_minutes", [])

            # Reduce local variables by grouping related calculations
            if (
                len(code_list) != len(code_group_list)
                or len(code_list) != len(short_text_list)
                or len(code_list) != len(shift_list)
                or len(code_list) != len(time_minutes_list)
            ):
                return JsonResponse(
                    {"success": False, "error": "Mismatch in data lengths"}, status=400
                )

            unplanned_downtime_entries = []
            total_minutes = 0

            for code, code_group, short_text, shift, minutes in zip(
                code_list,
                code_group_list,
                short_text_list,
                shift_list,
                time_minutes_list,
            ):

                unplanned_downtime_entries.append(
                    {
                        "code": code,
                        "code_group": code_group,
                        "short_text": short_text,
                        "shift": shift,
                        "minutes": int(minutes),
                    }
                )
                total_minutes += int(minutes)

            unplanned_downtime_hours = total_minutes / 60

            existing_doc = downtime_collection.find_one(
                {"process_name": process_name, "date": date}
            )

            if existing_doc:
                downtime_collection.update_one(
                    {"process_name": process_name, "date": date},
                    {
                        "$push": {
                            "unplanned_downtime": {"$each": unplanned_downtime_entries}
                        }
                    },
                )
                PMS_logs(
                    module="Downtime",
                    level="INFO",
                    message=f"Updated unplanned downtime for process '{process_name}' on {date}",
                    request=request,
                    extra_data={
                        "process_name": process_name,
                        "date": date,
                        "entry_count": len(unplanned_downtime_entries),
                    },
                )
                log_event(
                    request,
                    1,
                    f"Updated unplanned downtime for process '{process_name}' on {date}",
                )
            else:
                new_record = {
                    "process_name": process_name,
                    "date": date,
                    "unplanned_downtime": unplanned_downtime_entries,
                    "createdat": datetime.now(),
                }
                downtime_collection.insert_one(new_record)
                PMS_logs(
                    module="Downtime",
                    level="INFO",
                    message=f"Created unplanned downtime for process '{process_name}' on {date}",
                    request=request,
                    extra_data={
                        "process_name": process_name,
                        "date": date,
                        "entry_count": len(unplanned_downtime_entries),
                    },
                )
                log_event(
                    request,
                    1,
                    f"Created unplanned downtime for process '{process_name}' on {date}",
                )

            return JsonResponse(
                {
                    "success": True,
                    "message": "Unplanned downtime saved successfully",
                    "planned_downtime": round(unplanned_downtime_hours, 2),
                    "redirect_url": "/unplannedlist/",
                }
            )

        except (json.JSONDecodeError, TypeError, ValueError) as e:
            PMS_logs(
                module="Downtime",
                level="ERROR",
                message=f"Invalid input error for unplanned downtime: {e}",
                request=request,
                extra_data={"process_name": process_name, "date": date},
            )
            log_event(
                request, 2, f"Invalid input error for unplanned downtime: {str(e)}"
            )
            return JsonResponse(
                {"success": False, "error": f"Invalid input: {e}"}, status=500
            )
        except Exception:
            PMS_logs(
                module="Downtime",
                level="ERROR",
                message=f"Failed to save unplanned downtime: {traceback.format_exc()}",
                request=request,
                extra_data={"process_name": process_name, "date": date},
            )
            log_event(request, 3, traceback.format_exc())
            return JsonResponse(
                {"success": False, "error": str(traceback.format_exc())}, status=500
            )

    return JsonResponse({"error": "Invalid request method"}, status=400)


def Unplannedlist(request):
    """Unplannedlist."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    process_collection = db["PMS_unplanneddowntime"]
    downtime_data = defaultdict(lambda: {"total_minutes": 0, "entries": []})

    today = datetime.today().date()
    start_date_obj = today
    end_date_obj = today
    selected_machine = None
    selected_shift = None

    if request.method == "POST":
        start_date = request.POST.get("start_date")
        end_date = request.POST.get("end_date")
        selected_machine = request.POST.get("machine_name")
        selected_shift = request.POST.get("shift")

        if start_date:
            start_date_obj = datetime.strptime(start_date, "%Y-%m-%d").date()
        if end_date:
            end_date_obj = datetime.strptime(end_date, "%Y-%m-%d").date()

    processes = list(process_collection.find())

    machine_names_set = set()

    for process in processes:
        process_name = process.get("process_name")
        entry_date_str = process.get("date")

        if process_name:
            machine_names_set.add(process_name)
        if not entry_date_str:
            continue

        try:
            entry_date = datetime.strptime(entry_date_str, "%Y-%m-%d").date()
        except ValueError:
            continue

        if entry_date < start_date_obj or entry_date > end_date_obj:
            continue

        if selected_machine and selected_machine != process_name:
            continue

        for downtime in process.get("unplanned_downtime", []):
            entry_shift = downtime.get("shift", "")
            if selected_shift and selected_shift != entry_shift:
                continue

            try:
                minutes = int(downtime.get("minutes", 0))
            except (ValueError, TypeError):
                minutes = 0

            key = (process_name, entry_date_str, entry_shift)
            downtime_data[key]["total_minutes"] += minutes
            downtime_data[key]["entries"].append(
                {
                    "code": downtime.get("code"),
                    "code_group": downtime.get("code_group"),
                    "short_text": downtime.get("short_text"),
                    "shift": entry_shift,
                    "minutes": minutes,
                }
            )

    downtime_list = [
        {
            "process_name": process_name,
            "date": date,
            "shift": shift,
            "total_minutes": data["total_minutes"],
            "total_hours": round(data["total_minutes"] / 60, 2),
            "entries": data["entries"],
        }
        for (process_name, date, shift), data in downtime_data.items()
    ]

    machine_names = sorted(machine_names_set)
    all_shifts = get_shift_dropdown_options(plant_code, db=db)

    return render(
        request,
        "Downtime/unplannedlist.html",
        {
            "downtime_list": downtime_list,
            "start_date": start_date_obj.strftime("%Y-%m-%d"),
            "end_date": end_date_obj.strftime("%Y-%m-%d"),
            "machine_names": machine_names,
            "selected_machine": selected_machine,
            "selected_shift": selected_shift,
            "all_shifts": all_shifts,
        },
    )


def get_unplanned_downtime_data(request):
    """
    AJAX endpoint to fetch filtered unplanned downtime data.
    Returns JSON with downtime list and machine names.
    """
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"success": False, "error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    process_collection = db["PMS_unplanneddowntime"]
    downtime_data = defaultdict(lambda: {"total_minutes": 0, "entries": []})

    today = datetime.today().date()
    start_date_obj = today
    end_date_obj = today
    selected_machine = None
    selected_shift = None

    if request.method == "POST":
        start_date = request.POST.get("start_date", "")
        end_date = request.POST.get("end_date", "")
        selected_machine = request.POST.get("machine_name", "")
        selected_shift = request.POST.get("shift", "")

        if start_date:
            start_date_obj = datetime.strptime(start_date, "%Y-%m-%d").date()
        if end_date:
            end_date_obj = datetime.strptime(end_date, "%Y-%m-%d").date()

    processes = list(process_collection.find())
    machine_names_set = set()

    for process in processes:
        process_name = process.get("process_name")
        entry_date_str = process.get("date")

        if process_name:
            machine_names_set.add(process_name)
        if not entry_date_str:
            continue

        try:
            entry_date = datetime.strptime(entry_date_str, "%Y-%m-%d").date()
        except ValueError:
            continue

        if entry_date < start_date_obj or entry_date > end_date_obj:
            continue

        if selected_machine and selected_machine != process_name:
            continue

        for downtime in process.get("unplanned_downtime", []):
            entry_shift = downtime.get("shift", "")
            if selected_shift and selected_shift != entry_shift:
                continue

            try:
                minutes = int(downtime.get("minutes", 0))
            except (ValueError, TypeError):
                minutes = 0

            key = (process_name, entry_date_str, entry_shift)
            downtime_data[key]["total_minutes"] += minutes
            downtime_data[key]["entries"].append(
                {
                    "code": downtime.get("code"),
                    "code_group": downtime.get("code_group"),
                    "short_text": downtime.get("short_text"),
                    "shift": entry_shift,
                    "minutes": minutes,
                }
            )

    downtime_list = [
        {
            "process_name": process_name,
            "date": date,
            "shift": shift,
            "total_minutes": data["total_minutes"],
            "total_hours": round(data["total_minutes"] / 60, 2),
            "entries": data["entries"],
        }
        for (process_name, date, shift), data in downtime_data.items()
    ]

    machine_names = sorted(machine_names_set)
    all_shifts = get_shift_dropdown_options(plant_code, db=db)

    return JsonResponse(
        {
            "success": True,
            "downtime_list": downtime_list,
            "machine_names": machine_names,
            "all_shifts": [{"id": s[0], "label": s[1]} for s in all_shifts],
            "start_date": start_date_obj.strftime("%Y-%m-%d"),
            "end_date": end_date_obj.strftime("%Y-%m-%d"),
            "selected_machine": selected_machine,
            "selected_shift": selected_shift,
        }
    )
