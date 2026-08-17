"""Combined press machine dashboards — daily, report, machine on one page."""

from __future__ import annotations

from django.shortcuts import redirect, render

from core.views.mainviews import mongo_login_required
from core.views.pressmachine.daily_dashboard import _parse_date as parse_daily_date
from core.views.pressmachine.report_dashboard import _default_range
from core.views.pressmachine.wo_utils import production_day

VALID_TABS = frozenset({"daily", "report", "machine"})


def _combined_context(active_tab: str = "daily") -> dict:
    selected = parse_daily_date(None)
    from_date, to_date = _default_range()
    return {
        "default_date": selected.strftime("%Y-%m-%d"),
        "display_date": selected.strftime("%d-%m-%Y"),
        "default_from": from_date.strftime("%Y-%m-%d"),
        "default_to": to_date.strftime("%Y-%m-%d"),
        "range_label": (
            f"{from_date.strftime('%d-%m-%Y')} to {to_date.strftime('%d-%m-%Y')}"
        ),
        "active_tab": active_tab,
    }


@mongo_login_required
def combined_dashboard_page(request, tab: str | None = None):
    """Render all press machine dashboards on one tabbed page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")

    active_tab = (tab or request.GET.get("tab") or "daily").strip().lower()
    if active_tab not in VALID_TABS:
        active_tab = "daily"

    context = _combined_context(active_tab)
    context["plant_code"] = plant_code
    return render(request, "pressmachine/combined_dashboard.html", context)
