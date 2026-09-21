"""
URL routes for Furnace Data Logger Report.

Wire into the project (one-time) in core/urls.py:

    from django.urls import include, path
    path(
        "furnace/data-logger/",
        include("core.views.furnace.data_logger_report.urls"),
    ),
"""

from django.urls import path

from core.views.furnace.data_logger_report import views

app_name = "furnace_data_logger"

urlpatterns = [
    path("", views.data_logger_report_page, name="page"),
    path("query/", views.data_logger_report_query, name="query"),
    path("export/excel/", views.data_logger_report_export_excel, name="export_excel"),
    path("export/pdf/", views.data_logger_report_export_pdf, name="export_pdf"),
]
