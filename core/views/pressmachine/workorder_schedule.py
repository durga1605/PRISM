"""WorkOrder Schedule module — independent of workorder.py.

Renders the dedicated Work Order Schedule page (machine sidebar + schedule
table). This view is intentionally separate from the existing WorkOrder
view; it does not share business logic, URL, or template.
"""

from __future__ import annotations

from django.shortcuts import redirect, render

from core.views.mainviews import mongo_login_required


@mongo_login_required
def workorder_schedule_page(request):
    """Render the Work Order Schedule page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    return render(request, "pressmachine/workorder_schedule.html")


@mongo_login_required
def workorder_schedule_add_page(request):
    """Render the Add Work Order (planning rows) page for the Schedule module."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    return render(request, "pressmachine/workorder_schedule_form.html", {"mode": "add"})


@mongo_login_required
def workorder_schedule_edit_page(request, workorder_id):
    """Render the Edit Schedule Row page for the Schedule module."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    return render(
        request,
        "pressmachine/workorder_schedule_form.html",
        {"mode": "edit", "workorder": {"id": workorder_id}},
    )
