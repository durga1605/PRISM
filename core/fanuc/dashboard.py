"""Django views and API endpoints for the FANUC monitoring dashboard."""

import logging
from datetime import datetime

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from core.fanuc.repository import get_all_cells, get_fanuc_machines
from core.fanuc.service import build_dashboard_payload
from core.fanuc.utils.production_day import get_production_window
from core.fanuc.utils.timezone import get_ist_now
from core.views.mainviews import mongo_login_required

logger = logging.getLogger(__name__)


@mongo_login_required
def fanuc_dashboard_page(request):
    """Render the FANUC monitoring dashboard page."""
    from core.fanuc.utils.timezone import get_ist_now

    today = get_ist_now().date().isoformat()
    selected_machine = request.GET.get("machine") or ""
    selected_cell = request.GET.get("cell") or ""
    selected_customer = (request.session.get("selected_customer_name") or "").strip()
    requested_date = request.GET.get("date") or today
    try:
        production_date = (
            datetime.strptime(requested_date, "%Y-%m-%d").date().isoformat()
        )
    except ValueError:
        production_date = today
    return render(
        request,
        "Fanuc/dashboard.html",
        {
            "production_date": production_date,
            "selected_machine": selected_machine,
            "selected_cell": selected_cell,
            "selected_customer": selected_customer,
        },
    )


@mongo_login_required
@require_POST
def fanuc_api_dashboard(request):
    """Return JSON payload for the FANUC dashboard.

    POST fields:
      cell   - optional cell_id filter
      shift  - optional shift name filter
      date   - optional production date (YYYY-MM-DD)
      machine - optional machine name to filter the dashboard to one machine
      shifts_only - if set, return only shift list
    """
    print("FANUC api_dashboard hit")
    logger.info("FANUC api_dashboard hit")
    plant_code = (request.session.get("plant_code") or "").strip()
    print("FANUC api_dashboard plant_code=%s", plant_code)
    logger.info("FANUC api_dashboard plant_code=%s", plant_code)
    cell_filter = request.POST.get("cell") or None
    customer_filter = (
        request.session.get("selected_customer_name") or ""
    ).strip() or None
    machine_name = request.POST.get("machine") or None
    shift_filter = request.POST.get("shift") or None
    shifts_only = request.POST.get("shifts_only")
    date_str = request.POST.get("date")

    try:
        if shifts_only:
            print("FANUC api_dashboard shifts_only branch")
            production_date = None
            if date_str:
                try:
                    production_date = datetime.strptime(date_str, "%Y-%m-%d").date()
                except (ValueError, TypeError):
                    production_date = None
            if production_date is None:
                ref_dt = get_ist_now()
                production_date = ref_dt.date()
            from core.fanuc.utils.shift import get_shift_windows

            shifts = get_shift_windows(production_date, plant_code)
            print("FANUC api_dashboard shifts_only returning %d shifts", len(shifts))
            return JsonResponse(
                {
                    "shifts": [
                        {"name": s["name"], "display_order": s["display_order"]}
                        for s in shifts
                    ]
                }
            )

        reference_dt = get_ist_now()
        print("FANUC api_dashboard reference_dt=%s", reference_dt)
        if date_str:
            try:
                parsed = datetime.strptime(date_str, "%Y-%m-%d").date()
                window_start, window_end = get_production_window(parsed, plant_code)
                if window_start and window_end:
                    reference_dt = window_start
            except (ValueError, TypeError):
                pass

        print("FANUC api_dashboard building payload")
        payload = build_dashboard_payload(
            plant_code=plant_code,
            cell_filter=cell_filter,
            reference_dt=reference_dt,
            machine_filter=machine_name,
            shift_filter=shift_filter,
            customer_filter=customer_filter,
        )
        if machine_name and not payload.get("machines"):
            print("FANUC api_dashboard machine not found")
            return JsonResponse({"error": "Machine not found"}, status=404)
        print(
            "FANUC api_dashboard payload built: machines=%d",
            len(payload.get("machines", [])),
        )
    except Exception as exc:
        print("FANUC api_dashboard EXCEPTION: %s", exc)
        logger.exception("FANUC dashboard payload failed")
        status = 400 if isinstance(exc, ValueError) else 500
        return JsonResponse({"error": str(exc)}, status=status)

    print(
        "FANUC dashboard response: machines=%d runtime=%.1f downtime=%.1f idle=%.1f production=%d",
        payload["summary"]["total_machines"],
        payload["summary"]["runtime_seconds"],
        payload["summary"]["downtime_seconds"],
        payload["summary"]["idle_seconds"],
        payload["summary"]["production_quantity"],
    )
    logger.info(
        "FANUC dashboard response: machines=%d runtime=%.1f downtime=%.1f idle=%.1f production=%d",
        payload["summary"]["total_machines"],
        payload["summary"]["runtime_seconds"],
        payload["summary"]["downtime_seconds"],
        payload["summary"]["idle_seconds"],
        payload["summary"]["production_quantity"],
    )

    return JsonResponse(payload)


@mongo_login_required
@require_POST
def fanuc_api_machines(request):
    """Return JSON list of FANUC machines and distinct cells.

    POST fields:
      cell - optional cell_id filter
    """
    plant_code = (request.session.get("plant_code") or "").strip()
    cell_filter = request.POST.get("cell") or None
    customer_filter = (
        request.session.get("selected_customer_name") or ""
    ).strip() or None
    try:
        cells = get_all_cells(plant_code, customer_filter=customer_filter)
        machines = get_fanuc_machines(
            plant_code,
            cell_filter=cell_filter,
            customer_filter=customer_filter,
        )
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)
    return JsonResponse({"cells": cells, "machines": machines})
