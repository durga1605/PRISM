"""Line Monitoring dashboard — project/line selection and line monitoring.

Follows the same four-step flow as the existing Machine (OEE) Dashboard:

1. Open the dashboard  -> project/line selection screen.
2. Selection screen    -> customer banner + clickable line cards.
3. Line cards          -> read dynamically from the ``PMS_line_master``
                           collection (never hardcoded).
4. Line monitoring     -> the machines assigned to the selected line, resolved
                           against ``PMS_machine_info``.

Uses the project's existing MongoDB connection helper and reuses the existing
project/customer selection session logic.
"""

from django.contrib import messages
from django.shortcuts import redirect, render

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required

LINE_COLLECTION = "PMS_line_master"
MACHINE_COLLECTION = "PMS_machine_info"


def _plant_code_or_signin(request):
    """Return the session plant code, redirecting to sign-in when missing."""
    plant_code = request.session.get("plant_code", "")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return None
    return plant_code


def _line_cards(db):
    """Saved production line names, read live from PMS_line_master."""
    return sorted(
        {
            (doc.get("line_name") or "").strip()
            for doc in db[LINE_COLLECTION].find({}, {"_id": 0, "line_name": 1})
            if (doc.get("line_name") or "").strip()
        }
    )


def _coerce_bool(value):
    """Normalize Mongo stored value to a real Python bool (missing -> True)."""
    if value is True:
        return True
    if value in (False,):
        return False
    return str(value).strip().lower() in ("true", "1", "yes", "on")


def _machines_for_line(db, line_name):
    """Fetch machines whose Line assignment matches the given line name.

    Line assignment is stored in the ``serial_number`` field of
    ``PMS_machine_info`` — the same field shown as the ``Line`` column in
    the existing Machine Report.  All matching records are returned (no
    pagination limit), so machines beyond the first page are included.
    """
    try:
        docs = list(
            db[MACHINE_COLLECTION].find(
                {"serial_number": line_name},
                {
                    "_id": 0,
                    "serial_number": 1,
                    "machine_id": 1,
                    "machine_name": 1,
                    "machine_type": 1,
                    "cell_name": 1,
                    "status": 1,
                    "enabled": 1,
                    "cycle_time": 1,
                    "part_count": 1,
                },
            )
        )
    except Exception:
        return []

    machines = []
    for doc in docs:
        machine_name = (doc.get("machine_name") or "").strip() or (
            doc.get("serial_number") or line_name
        )
        machines.append(
            {
                "id": doc.get("serial_number") or doc.get("machine_id") or "",
                "machine_name": machine_name,
                "machine_type": doc.get("machine_type") or "",
                "cell_id": doc.get("cell_name") or "",
                "status": doc.get("status") or "",
                "enabled": _coerce_bool(doc.get("enabled", True)),
                "cycle_time": doc.get("cycle_time") or 0,
                "part_count": doc.get("part_count") or 0,
            }
        )
    return machines


@mongo_login_required
def line_monitoring_project_select(request):
    """Project/line picker page: choose a saved production line to monitor."""
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return redirect("signin")

    selected_customer = (request.session.get("selected_customer_name") or "").strip()
    if not selected_customer:
        messages.info(request, "Please select a customer first.")
        return redirect("customer_select")

    db = get_db_connection_machine(plant_code)
    line_cards = _line_cards(db)
    if not line_cards:
        messages.warning(request, "No production lines configured yet.")

    return render(
        request,
        "LineMonitoring/line_select.html",
        {
            "line_cards": line_cards,
            "selected_customer_name": selected_customer,
        },
    )


@mongo_login_required
def line_monitoring(request):
    """Monitoring page for the selected production line."""
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return redirect("signin")

    line_name = (request.GET.get("line") or "").strip()
    if not line_name:
        return redirect("line_monitoring_project_select")

    db = get_db_connection_machine(plant_code)
    line_doc = db[LINE_COLLECTION].find_one({"line_name": line_name})
    if not line_doc:
        messages.error(request, f"Line '{line_name}' was not found.")
        return redirect("line_monitoring_project_select")

    if line_name:
        request.session["selected_line_name"] = line_name

    selected_customer = (request.session.get("selected_customer_name") or "").strip()

    machines = _machines_for_line(db, line_name)

    return render(
        request,
        "LineMonitoring/line_monitoring.html",
        {
            "line_name": line_name,
            "line_machine_count": len(machines),
            "machines": machines,
            "selected_customer_name": selected_customer,
        },
    )


@mongo_login_required
def line_monitoring_dashboard(request):
    """Production Monitoring Dashboard for a selected line.

    Shows the reference Live Production Monitor layout:
    header filters, KPI cards, machine production flow, hourly chart,
    part-wise table, summary doughnut, work order table, operator table,
    machine-wise table.

    Actual production/live data sources are not yet connected, so demo
    placeholders are rendered clearly marked for UI review.
    """
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return redirect("signin")

    line_name = (request.GET.get("line") or "").strip()
    if not line_name:
        return redirect("line_monitoring_project_select")

    db = get_db_connection_machine(plant_code)
    line_doc = db[LINE_COLLECTION].find_one({"line_name": line_name})
    if not line_doc:
        messages.error(request, f"Line '{line_name}' was not found.")
        return redirect("line_monitoring_project_select")

    if line_name:
        request.session["selected_line_name"] = line_name

    selected_customer = (request.session.get("selected_customer_name") or "").strip()
    machines = _machines_for_line(db, line_name)

    # --- Demo data placeholders (UI review only; real sources to be wired next) ---
    production_date = "16 Oct 2026"
    current_time = "10:24:18 AM"
    time_range = "Full Day (08:00 - 08:00)"

    total_machines = len(machines)
    running = sum(1 for m in machines if (m.get("status") or "").lower() == "running")
    idle = sum(1 for m in machines if (m.get("status") or "").lower() == "idle")
    stopped = sum(1 for m in machines if (m.get("status") or "").lower() == "stopped")

    demo_operators = 9
    demo_total_production = 2840
    demo_target = 3500
    demo_achievement = (
        round((demo_total_production / demo_target) * 100, 1) if demo_target else 0
    )
    demo_ring_offset = round(100 - demo_achievement, 1)

    # Enrich each machine card with demo placeholders keyed by machine name.
    machine_cards = []
    for idx, m in enumerate(machines):
        status = (m.get("status") or "Running").strip()
        status_lower = status.lower()
        machine_cards.append(
            {
                "key": f"machine-{idx}",
                "machine_name": m.get("machine_name") or m.get("id") or "Machine",
                "machine_type": m.get("machine_type") or "",
                "status": status,
                "status_class": (
                    "running"
                    if status_lower == "running"
                    else (
                        "idle"
                        if status_lower == "idle"
                        else "stopped" if status_lower == "stopped" else "idle"
                    )
                ),
                "work_order": f"WO-{1024 + idx}",
                "part_no": f"AB-{1001 + idx}",
                "operators": 2 if idx % 2 == 0 else 1,
                "operator_ids": ["EMP102", "EMP108"] if idx % 2 == 0 else ["EMP210"],
                "today_production": (
                    420 if idx % 3 == 0 else (365 if idx % 3 == 1 else 120)
                ),
                "current_hour": 85 if idx % 3 == 0 else (72 if idx % 3 == 1 else 0),
                "target": 500 if idx % 3 == 0 else (400 if idx % 3 == 1 else 0),
                "achievement": 84 if idx % 3 == 0 else (91 if idx % 3 == 1 else 0),
            }
        )

    # Demo section data for UI review
    hourly_labels = [
        "08-09",
        "09-10",
        "10-11",
        "11-12",
        "12-13",
        "13-14",
        "14-15",
        "15-16",
        "16-17",
    ]
    hourly_units = [350, 420, 400, 380, 460, 420, 390, 310, 280]
    hourly_operators = [5, 6, 5, 5, 7, 6, 5, 4, 3]

    part_wise = [
        {
            "no": 1,
            "part_no": "AB-1001",
            "name": "Airbag Cover",
            "wo": 3,
            "quantity": 930,
            "target": 1000,
            "achievement": 93,
        },
        {
            "no": 2,
            "part_no": "AB-2001",
            "name": "Cushion Pad",
            "wo": 2,
            "quantity": 745,
            "target": 800,
            "achievement": 93,
        },
        {
            "no": 3,
            "part_no": "CD-3001",
            "name": "Inner Panel",
            "wo": 1,
            "quantity": 410,
            "target": 500,
            "achievement": 82,
        },
        {
            "no": 4,
            "part_no": "EF-4001",
            "name": "Outer Cover",
            "wo": 1,
            "quantity": 365,
            "target": 400,
            "achievement": 91,
        },
        {
            "no": 5,
            "part_no": "XY-5001",
            "name": "Support Plate",
            "wo": 1,
            "quantity": 395,
            "target": 450,
            "achievement": 88,
        },
    ]

    production_summary = [
        {"label": "AB-1001", "count": 930, "share": 32.7, "color": "#06d6a0"},
        {"label": "CD-3001", "count": 745, "share": 26.2, "color": "#4cc9f0"},
        {"label": "EF-4001", "count": 410, "share": 14.4, "color": "#f72585"},
        {"label": "XY-5001", "count": 365, "share": 12.9, "color": "#7209b7"},
        {"label": "Others", "count": 395, "share": 13.9, "color": "#4361ee"},
    ]

    work_order_summary = [
        {
            "no": 1,
            "wo": "WO-1024",
            "part_no": "AB-1001",
            "machines": 2,
            "produced": 420,
            "target": 500,
            "achievement": 84,
        },
        {
            "no": 2,
            "wo": "WO-1025",
            "part_no": "AB-2001",
            "machines": 1,
            "produced": 365,
            "target": 400,
            "achievement": 91,
        },
        {
            "no": 3,
            "wo": "WO-1026",
            "part_no": "CD-3001",
            "machines": 1,
            "produced": 120,
            "target": 500,
            "achievement": 24,
        },
        {
            "no": 4,
            "wo": "WO-1027",
            "part_no": "EF-4001",
            "machines": 1,
            "produced": 380,
            "target": 400,
            "achievement": 95,
        },
        {
            "no": 5,
            "wo": "WO-1028",
            "part_no": "XY-5001",
            "machines": 1,
            "produced": 395,
            "target": 450,
            "achievement": 88,
        },
    ]

    active_operators = [
        {
            "no": 1,
            "emp_id": "EMP102",
            "name": "Ramesh",
            "machine": "M01",
            "since": "10:02",
            "duration": "02:22",
            "status": "Working",
        },
        {
            "no": 2,
            "emp_id": "EMP108",
            "name": "Suresh",
            "machine": "M01",
            "since": "10:05",
            "duration": "02:19",
            "status": "Working",
        },
        {
            "no": 3,
            "emp_id": "EMP210",
            "name": "Dinesh",
            "machine": "M02",
            "since": "10:01",
            "duration": "02:23",
            "status": "Working",
        },
        {
            "no": 4,
            "emp_id": "EMP215",
            "name": "Karthik",
            "machine": "M04",
            "since": "10:01",
            "duration": "02:23",
            "status": "Working",
        },
        {
            "no": 5,
            "emp_id": "EMP211",
            "name": "Arvind",
            "machine": "M07",
            "since": "10:03",
            "duration": "02:21",
            "status": "Working",
        },
    ]

    machine_wise = [
        {
            "no": 1,
            "machine": "M01",
            "wo": "WO-1024",
            "part_no": "AB-1001",
            "quantity": 420,
            "target": 500,
            "achievement": 84,
        },
        {
            "no": 2,
            "machine": "M02",
            "wo": "WO-1025",
            "part_no": "AB-2001",
            "quantity": 365,
            "target": 400,
            "achievement": 91,
        },
        {
            "no": 3,
            "machine": "M03",
            "wo": "WO-1024",
            "part_no": "AB-1001",
            "quantity": 0,
            "target": 500,
            "achievement": 0,
        },
        {
            "no": 4,
            "machine": "M04",
            "wo": "WO-1027",
            "part_no": "EF-4001",
            "quantity": 380,
            "target": 400,
            "achievement": 95,
        },
        {
            "no": 5,
            "machine": "M05",
            "wo": "WO-1028",
            "part_no": "XY-5001",
            "quantity": 0,
            "target": 450,
            "achievement": 0,
        },
        {
            "no": 6,
            "machine": "M06",
            "wo": "WO-1025",
            "part_no": "AB-2001",
            "quantity": 380,
            "target": 400,
            "achievement": 95,
        },
        {
            "no": 7,
            "machine": "M07",
            "wo": "WO-1024",
            "part_no": "AB-1001",
            "quantity": 395,
            "target": 450,
            "achievement": 88,
        },
        {
            "no": 8,
            "machine": "M08",
            "wo": "WO-1028",
            "part_no": "XY-5001",
            "quantity": 390,
            "target": 500,
            "achievement": 78,
        },
    ]

    return render(
        request,
        "LineMonitoring/line_production_dashboard.html",
        {
            "line_name": line_name,
            "selected_customer_name": selected_customer,
            "machines": machines,
            "line_machine_count": len(machines),
            "production_date": production_date,
            "current_time": current_time,
            "time_range": time_range,
            "total_machines": total_machines,
            "running": running,
            "idle": idle,
            "stopped": stopped,
            "demo_operators": demo_operators,
            "demo_total_production": demo_total_production,
            "demo_target": demo_target,
            "demo_achievement": demo_achievement,
            "machine_cards": machine_cards,
            "hourly_labels": hourly_labels,
            "hourly_units": hourly_units,
            "hourly_operators": hourly_operators,
            "part_wise": part_wise,
            "production_summary": production_summary,
            "work_order_summary": work_order_summary,
            "active_operators": active_operators,
            "machine_wise": machine_wise,
            "is_demo_data": True,
        },
    )
