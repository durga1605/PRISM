"""Views for part cost management."""

from datetime import datetime  # standard library

from django.contrib import messages  # third-party
from django.shortcuts import redirect, render

from core.views.mainviews import mongo_login_required  # first-party
from core.mongo_connection import get_db_connection_machine


@mongo_login_required
def add_part_cost(request):
    """
    Handles the addition of part cost information.
    On GET: Renders the add part cost form with available machines.
    On POST: Validates and inserts part cost data, or shows error messages.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    partcost_collection = db["PMS_partcosting"]
    part_collection = db["PMS_partno"]
    parts = list(part_collection.find({}, {"_id": 0, "part_name": 1}))

    if request.method == "POST":
        part_name = request.POST.get("part_name")
        partcost = request.POST.get("partcost")

        if part_name and partcost:
            if partcost_collection.find_one({"part_name": part_name}):
                messages.error(
                    request, "Part cost for this part has already been added."
                )
            else:
                partcost_collection.insert_one(
                    {
                        "part_name": part_name,
                        "partcost": float(partcost),
                        "timestamp": datetime.now(),
                    }
                )
                messages.success(request, "Part cost added successfully!")
                return redirect("partcostreport")
        else:
            messages.error(request, "All fields are required.")

    return render(request, "PartCost/addpartcost.html", {"parts": parts})


@mongo_login_required
def partcost_report(request):
    """
    Renders the part cost report page.
    Handles POST requests to filter the report by part name and date range.
    Passes the filtered data to the template for rendering.
    """
    plant_code = ""
    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        # Cannot log without knowing which DB to use
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")
    db = get_db_connection_machine(plant_code)
    partcost_collection = db["PMS_partcosting"]
    part_collection = db["PMS_partno"]
    parts = list(part_collection.find({}, {"_id": 0, "part_name": 1}))
    selected_part = None
    partcosts = []

    start_date = None
    end_date = None
    query = {}

    if request.method == "POST":
        selected_part = request.POST.get("part_name")
        start_date_str = request.POST.get("start_date")
        end_date_str = request.POST.get("end_date")

        # Convert date strings to datetime objects
        if start_date_str and end_date_str:
            try:
                start_date = datetime.strptime(start_date_str, "%Y-%m-%d")
                end_date = datetime.strptime(end_date_str, "%Y-%m-%d")
                # Adjust end_date to include the full day
                end_date = end_date.replace(hour=23, minute=59, second=59)
                query["updated_date"] = {"$gte": start_date, "$lte": end_date}
            except Exception as e:
                print("Invalid date format:", e)

        if selected_part:
            query["part_name"] = selected_part

        partcosts = list(partcost_collection.find(query))
    else:
        partcosts = list(partcost_collection.find({}))

    return render(
        request,
        "PartCost/partcostreport.html",
        {
            "parts": parts,
            "partcosts": partcosts,
            "selected_part": selected_part,
            "start_date": start_date_str if request.method == "POST" else "",
            "end_date": end_date_str if request.method == "POST" else "",
        },
    )
