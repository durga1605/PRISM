"""Press Machine Dashboard views package."""

from core.views.pressmachine.dashboard import (
    press_machine_api_dashboard,
    press_machine_api_detail,
    press_machine_api_export,
    press_machine_api_filters,
    press_machine_dashboard,
    press_machine_detail,
)
from core.views.pressmachine.reports import (
    press_reports_api_data,
    press_reports_api_export,
    press_reports_api_filters,
    press_reports_page,
)

__all__ = [
    "press_machine_dashboard",
    "press_machine_detail",
    "press_machine_api_dashboard",
    "press_machine_api_detail",
    "press_machine_api_filters",
    "press_machine_api_export",
    "press_reports_page",
    "press_reports_api_filters",
    "press_reports_api_data",
    "press_reports_api_export",
]
