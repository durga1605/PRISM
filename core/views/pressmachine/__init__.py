"""Press Machine Dashboard views package."""

from core.views.pressmachine.combined_dashboard import combined_dashboard_page
from core.views.pressmachine.daily_dashboard import (
    daily_dashboard_api,
    daily_dashboard_page,
)
from core.views.pressmachine.dashboard import (
    press_machine_api_dashboard,
    press_machine_api_detail,
    press_machine_api_export,
    press_machine_api_filters,
    press_machine_dashboard,
    press_machine_detail,
)
from core.views.pressmachine.machine_board import machine_board_api, machine_board_page
from core.views.pressmachine.report_dashboard import (
    report_dashboard_api,
    report_dashboard_page,
)
from core.views.pressmachine.reports import (
    press_reports_api_data,
    press_reports_api_export,
    press_reports_api_filters,
    press_reports_page,
)
from core.views.pressmachine.downtime_reports import (
    downtime_reports_api_data,
    downtime_reports_api_export,
    downtime_reports_api_filters,
    downtime_reports_page,
)

__all__ = [
    "combined_dashboard_page",
    "daily_dashboard_api",
    "daily_dashboard_page",
    "machine_board_api",
    "machine_board_page",
    "press_machine_dashboard",
    "press_machine_detail",
    "press_machine_api_dashboard",
    "press_machine_api_detail",
    "press_machine_api_filters",
    "press_machine_api_export",
    "report_dashboard_api",
    "report_dashboard_page",
    "press_reports_page",
    "press_reports_api_filters",
    "press_reports_api_data",
    "press_reports_api_export",
    "downtime_reports_page",
    "downtime_reports_api_filters",
    "downtime_reports_api_data",
    "downtime_reports_api_export",
]
