"""Section endpoints for the PLC snapshot dashboard.

Each endpoint returns one logical part of the dashboard payload.  All sections
share a single cached, fully computed payload (computed in
``Linemonitoring.views.plc_montorning._plc_compute_plc_snapshot_dashboard``
and cached via ``_plc_get_plc_payload``), so only the first request for a
filter combination touches MongoDB.
"""

import logging
from datetime import datetime
from time import perf_counter

from django.http import JsonResponse
from django.views.decorators.http import require_GET

from core.customer_selection import get_selected_customer_for_user
from core.views.mainviews import mongo_login_required
from Linemonitoring.views.line_monitoring import PLANT_TIMEZONE, _plant_code_or_signin

logger = logging.getLogger(__name__)

SECTION_KEYS = {
    "status": (
        "machine",
        "machine_options",
        "selected_machine",
        "shift_options",
        "selected_shift",
        "current_shift",
        "shift_schedule",
        "production_day_start_time",
        "production_day_end_time",
        "production_day_seconds",
        "connection_status",
        "fresh_machines_count",
        "configured_machines_total",
        "line_machine_status",
        "selected_line_status",
        "selected_customer_name",
        "cobo_total",
        "cobo_active_count",
        "cobo_configured_active_count",
        "cobo_offline_count",
        "plc_signals",
        "snapshot_age_seconds",
        "last_update",
        "has_data",
        "source",
        "plc_ip",
        "machine_cards",
    ),
    "kpis": (
        "machine",
        "production_summary",
        "actual_cycle_time",
        "planned_cycle_time",
        "planned_cycles_by_cobo",
        "total_runtime",
        "total_idle",
        "cobot_running_seconds",
        "cobot_idle_seconds",
        "cobot_performance",
        "cobot_cycle",
        "machine_cards",
    ),
    "hourly": (
        "hourly_counts",
        "hourly_labels",
        "cycle_trend",
        "oee",
        "total_production",
    ),
    "shift": (
        "current_shift_table",
        "previous_shift_table",
        "shift_chart",
    ),
    "extra": (
        "production_summary",
        "shift_chart",
        "cobot_cycle",
        "machine_cycle_rows",
        "cobot_performance",
        "oee",
        "plc_signals",
    ),
}

PERIODS = (
    "current",
    "today",
    "yesterday",
    "7days",
    "month",
    "year",
    "custom",
)


class PayloadLockTimeout(Exception):
    """Another worker is still computing the shared dashboard payload."""

    def __init__(self, section):
        super().__init__("payload lock timeout: %s" % section)
        self.section = section


def section_payload(payload, section, started_at, cache_hit):
    """Build the JSON contract for one dashboard section."""
    keys = SECTION_KEYS.get(section, ())
    result = {key: payload.get(key) for key in keys}
    result["selected_line_name"] = payload.get("selected_line_name", "")
    result["selected_customer_name"] = payload.get("selected_customer_name", "")
    result["performance"] = {
        "cache_hit": bool(cache_hit),
        "section": section,
        "total_seconds": round(perf_counter() - started_at, 3),
    }
    return result


def parse_snapshot_request(request):
    """Shared validation/parameter parsing for page and section endpoints."""
    plant_code = _plant_code_or_signin(request)
    if not plant_code:
        return (
            None,
            None,
            None,
            None,
            None,
            JsonResponse(
                {"success": False, "error": "Plant is not selected."},
                status=400,
            ),
        )

    raw_date = (request.GET.get("date") or "").strip()
    production_date = raw_date or datetime.now(PLANT_TIMEZONE).strftime("%Y-%m-%d")
    try:
        parsed_date = datetime.strptime(production_date, "%Y-%m-%d")
    except ValueError:
        return (
            None,
            None,
            None,
            None,
            None,
            JsonResponse(
                {"success": False, "error": "Date must use YYYY-MM-DD format."},
                status=400,
            ),
        )
    if parsed_date.strftime("%Y-%m-%d") != production_date:
        return (
            None,
            None,
            None,
            None,
            None,
            JsonResponse(
                {"success": False, "error": "Date must use YYYY-MM-DD format."},
                status=400,
            ),
        )

    raw_end_date = (request.GET.get("end_date") or "").strip()
    end_date = None
    if raw_end_date:
        try:
            parsed_end_date = datetime.strptime(raw_end_date, "%Y-%m-%d")
        except ValueError:
            return (
                None,
                None,
                None,
                None,
                None,
                JsonResponse(
                    {"success": False, "error": "End date must use YYYY-MM-DD format."},
                    status=400,
                ),
            )
        if parsed_end_date.strftime("%Y-%m-%d") != raw_end_date:
            return (
                None,
                None,
                None,
                None,
                None,
                JsonResponse(
                    {"success": False, "error": "End date must use YYYY-MM-DD format."},
                    status=400,
                ),
            )
        end_date = raw_end_date

    if end_date and end_date < production_date:
        return (
            None,
            None,
            None,
            None,
            None,
            JsonResponse(
                {
                    "success": False,
                    "error": "End date cannot be earlier than start date.",
                },
                status=400,
            ),
        )

    period = str(request.GET.get("period") or "custom").strip().casefold()
    if period not in PERIODS:
        return (
            None,
            None,
            None,
            None,
            None,
            JsonResponse(
                {"success": False, "error": "Unsupported dashboard period."},
                status=400,
            ),
        )
    shift_filter = "current" if period == "current" else request.GET.get("shift", "all")

    return (
        plant_code,
        production_date,
        end_date,
        shift_filter,
        period,
        None,
    )


def make_section_view(get_payload, section):
    """Build a cached, single-section API view for ``section``.

    ``get_payload`` is the view's cached payload loader (it owns the heavy
    compute callable and the Redis lock logic).
    """

    @mongo_login_required
    @require_GET
    def view(request):
        started_at = perf_counter()
        (
            plant_code,
            production_date,
            end_date,
            shift_filter,
            period,
            error_response,
        ) = parse_snapshot_request(request)
        if error_response is not None:
            return error_response

        selected_machine = request.GET.get("machine") or "__all__"
        try:
            selected_line = (
                str(request.GET.get("line") or "").strip()
                or str(request.session.get("selected_line_name") or "").strip()
            )
            selected_customer = get_selected_customer_for_user(request)
            payload = get_payload(
                plant_code,
                production_date,
                selected_machine,
                end_date,
                shift_filter,
                period,
                section=section,
                selected_line=selected_line,
                selected_customer=selected_customer,
            )
        except PayloadLockTimeout:
            logger.warning(
                "PLC section %s busy (lock wait timeout) | plant=%s machine=%s period=%s",
                section,
                plant_code,
                selected_machine,
                period,
            )
            response = JsonResponse(
                {
                    "success": False,
                    "error": "Dashboard is still loading. Please retry.",
                    "busy": True,
                },
                status=503,
            )
            response["Retry-After"] = "2"
            response["Cache-Control"] = "no-store"
            return response
        except Exception:
            logger.exception(
                "PLC snapshot section %s query failed for plant %s",
                section,
                plant_code,
            )
            return JsonResponse(
                {"success": False, "error": "Could not load PLC snapshot data."},
                status=503,
            )

        payload["selected_line_name"] = (
            str(request.GET.get("line") or "").strip()
            or str(request.session.get("selected_line_name") or "").strip()
        )
        result = section_payload(
            payload,
            section,
            started_at,
            bool((payload.get("performance") or {}).get("cache_hit")),
        )
        logger.info(
            "PLC section ok | section=%s plant=%s machine=%s period=%s "
            "cache_hit=%s total_ms=%.1f",
            section,
            plant_code,
            selected_machine,
            period,
            result["performance"]["cache_hit"],
            result["performance"]["total_seconds"] * 1000,
        )
        if section == "hourly" and not result.get("hourly_counts"):
            logger.warning(
                "PLC hourly slice empty | plant=%s period=%s machine=%s",
                plant_code,
                period,
                selected_machine,
            )
        if section == "shift" and not result.get("current_shift_table"):
            logger.warning(
                "PLC shift slice empty | plant=%s period=%s machine=%s",
                plant_code,
                period,
                selected_machine,
            )
        response = JsonResponse({"success": True, "dashboard": result})
        response["Cache-Control"] = "no-store"
        return response

    view.__name__ = "plc_snapshot_dashboard_%s_api" % section
    return view
