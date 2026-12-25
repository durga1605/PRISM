"""URL configuration for the core app."""

from django.conf import settings
from django.conf.urls.static import static
from django.urls import path

from core.fanuc.dashboard import (
    fanuc_api_dashboard,
    fanuc_api_machines,
    fanuc_dashboard_page,
)
from core.oee_report_source import oee_report_source as oee_report_source_view
from core.views import (
    addmachine,
    asspack,
    cell,
    cellmaster,
    devicestatus,
    downtime,
    errors,
    finalassembly,
    home,
    hourlyreport,
    machinecost,
    machinedashboard,
    mainviews,
    oeedailyreport,
    oeereport,
    packing,
    partcost,
    partno,
    powerconsumption,
    prepacking,
    project,
    qualityfeeder,
    reportdashboard,
    revtracereport,
    role,
    setup_inspection,
    wip_report,
    wipdashboard,
    wipreport,
)
from core.views.downtime import (
    Planneddowntime,
    Unplanneddowtime,
    add_unplanned_downtime,
    get_unplanned_downtime_data,
)
from core.views.Email import (
    email_config_detail,
    email_config_rows,
    email_config_save,
    email_page,
)
from core.views.module_settings import (
    module_settings_list,
    module_settings_page,
    module_settings_toggle,
)
from core.views.pick2light import pick2light
from core.views.role_module_settings import (
    role_module_settings_list,
    role_module_settings_page,
    role_module_settings_toggle,
)
from core.views.settings.plant_based_nav_settings import (
    page_settings_list,
    page_settings_page,
    page_settings_toggle,
)
from core.views.shift_settings import (
    shift_settings_delete,
    shift_settings_list,
    shift_settings_page,
    shift_settings_save,
)

extraUrls = [
    # path("fileimport", mainviews.fileimport, name="fileimport"),
]

Dashboard_OEEproject = [
    path("", mainviews.SignIn, name="signin"),
    path("auth/", mainviews.Authpage, name="auth"),
    path("logout", mainviews.SignOut, name="logout"),
    path("__error__/500/", errors.preview_server_error, name="preview_server_error"),
    path(
        "project_select/",
        machinedashboard.machine_dashboard_project_select,
        name="project_select",
    ),
    path(
        "machine_dashboard/project_select/",
        machinedashboard.machine_dashboard_project_select,
        name="machine_dashboard_project_select",
    ),
    path(
        "machine_dashboard/",
        machinedashboard.machine_dashboard,
        name="machine_dashboard",
    ),
    path(
        "machine_dashboard/api/kpi/",
        machinedashboard.api_dashboard_kpi,
        name="api_dashboard_kpi",
    ),
    path(
        "oeereport/machines/",
        oeereport.oeereport_machines,
        name="oeereport_machines",
    ),
    path(
        "machine_dashboard/api/chart/oee/",
        machinedashboard.api_dashboard_chart_oee,
        name="api_dashboard_chart_oee",
    ),
    path(
        "machine_dashboard/api/chart/runtime-downtime/",
        machinedashboard.api_dashboard_chart_runtime_downtime,
        name="api_dashboard_chart_runtime_downtime",
    ),
    path(
        "machine_dashboard/api/chart/rejection/",
        machinedashboard.api_dashboard_chart_rejection,
        name="api_dashboard_chart_rejection",
    ),
    path(
        "machine_dashboard/api/chart/counts/",
        machinedashboard.api_dashboard_chart_counts,
        name="api_dashboard_chart_counts",
    ),
    path(
        "machine_dashboard/api/chart/downtime-hours/",
        machinedashboard.api_dashboard_chart_downtime_hours,
        name="api_dashboard_chart_downtime_hours",
    ),
    path(
        "machine_dashboard/api/stroke/",
        machinedashboard.api_dashboard_stroke,
        name="api_dashboard_stroke",
    ),
    path(
        "machine_dashboard/api/planned-actual/",
        machinedashboard.api_dashboard_planned_actual,
        name="api_dashboard_planned_actual",
    ),
    path(
        "machine_dashboard/api/unplanned-reasons/",
        machinedashboard.api_dashboard_unplanned_reasons,
        name="api_dashboard_unplanned_reasons",
    ),
    path(
        "machine_dashboard/hourly-report/",
        hourlyreport.hourly_report_page,
        name="hourly_report_page",
    ),
    path(
        "machine_dashboard/api/hourly-report/",
        hourlyreport.hourly_report_api,
        name="hourly_report_api",
    ),
    path(
        "machine_dashboard/api/hourly-chart/",
        hourlyreport.hourly_chart_data_api,
        name="hourly_chart_data_api",
    ),
    path("project/", project.ProjectCreation, name="project"),
    path("customer_select/", project.customer_select, name="customer_select"),
    path(
        "set_selected_customer/",
        project.set_selected_customer,
        name="set_selected_customer",
    ),
    path("projectlist/", project.Project_list, name="projectlist"),
    path("add_partno/<str:project_id>/", partno.add_partno, name="add_partno"),
    path("partnos/<str:project_id>/", partno.partno_list, name="partno_list"),
    path("add_process/<str:partno_id>/", cell.add_process, name="add_cell_process"),
    path("station/<str:partno_id>/", cell.Station, name="station"),
    path("editstation/<str:partno_id>/", cell.editstation, name="editstation"),
    path(
        "update_process/<str:partno_id>/",
        cell.update_process,
        name="update_cell_process",
    ),
    # path("celllist/<str:cell_id>/", cell.Celllist, name="celllist"),
    path("get_machine_names/", cell.machine_dropdown, name="get_machine_names"),
    path(
        "get_machine_status/<str:machine_name>/",
        cell.machine_status,
        name="get_machine_status",
    ),
    path("plannedlist/", downtime.Plannedlist, name="plannedlist"),
    path("planned_downtime", downtime.Planneddowntime, name="planned_downtime"),
    path(
        "add_planned_downtime/",
        downtime.add_planned_downtime,
        name="add_planned_downtime",
    ),
    path("unplanned_downtime", downtime.Unplanneddowtime, name="unplanned_downtime"),
    path(
        "add-unplanned-downtime/",
        downtime.add_unplanned_downtime,
        name="add_unplanned_downtime",
    ),
    path("unplannedlist/", downtime.Unplannedlist, name="unplannedlist"),
    path("get_short_text/", downtime.get_short_text, name="get_short_text"),
    # path("downtimelist/", downtime.TotalDowntime, name="downtimelist"),
    path("add_cost/", machinecost.add_cost, name="add_cost"),
    path(
        "machinecostreport/", machinecost.machinecost_report, name="machinecostreport"
    ),
    path(
        "calculate_running_hours/",
        machinecost.calculate_running_hours,
        name="calculate_running_hours",
    ),
    path("add_machine/", addmachine.add_machine, name="add_machine"),
    path("machinelist/", addmachine.Machinelist, name="machinelist"),
    path(
        "edit-machine-category/",
        addmachine.edit_machine_category,
        name="edit_machine_category",
    ),
    path("edit-machine/", addmachine.edit_machine, name="edit_machine"),
    path(
        "update-machine-line/",
        addmachine.update_machine_line,
        name="update_machine_line",
    ),
    path("machine-enabled/", addmachine.toggle_machine_status, name="machine_status"),
    path("addpartcost/", partcost.add_part_cost, name="addpartcost"),
    path("partcostreport/", partcost.partcost_report, name="partcostreport"),
    path("createrole/", role.createrole, name="createrole"),
    path("assignrole/", role.assignrole, name="assignrole"),
    path("get-role-name/", role.get_role_name, name="get_role_name"),
    path("wipdashboard/", wipdashboard.wipdasboard, name="wipdashboard"),
    path("wip_report/", wip_report.wip_report, name="wip_report"),
    path("wip_report_detail/", wip_report.wip_report_detail, name="wip_report_detail"),
    path("logs/", mainviews.view_logs, name="view_logs"),
    path(
        "operator-buddy-logs/",
        mainviews.operator_buddy_logs,
        name="operator_buddy_logs",
    ),
    path(
        "kpm-mqtt-logs/",
        mainviews.kpm_mqtt_logs,
        name="kpm_mqtt_logs",
    ),
    path("qualityfeeder/", qualityfeeder.quality_feeder, name="qualityfeeder"),
    path(
        "qualityfeeder/filter/",
        qualityfeeder.qualityfeeder_filter,
        name="qualityfeeder_filter",
    ),
    path(
        "qualityfeeder/approve/",
        qualityfeeder.approve_workorder,
        name="approve_workorder",
    ),
    path(
        "qualityfeeder/lookups/",
        qualityfeeder.qualityfeeder_lookups,
        name="qualityfeeder_lookups",
    ),
    path(
        "setup-inspection-report/",
        setup_inspection.setup_inspection_report,
        name="setup_inspection_report",
    ),
    path(
        "setup-inspection/filter/",
        setup_inspection.setup_inspection_filter,
        name="setup_inspection_filter",
    ),
    path(
        "approve-setup-workorder/",
        setup_inspection.approve_setup_workorder,
        name="approve_setup_workorder",
    ),
    path("wipreport/", wipreport.wipreport, name="wipreport"),
    path("firststage/", wipreport.firststagereport, name="firststage"),
    path(
        "wipreport_filter/filter/",
        wipreport.wipreport_filter,
        name="wipreport_filter",
    ),
    path(
        "firststage/filter/",
        wipreport.firststage_report_filter,
        name="firststage_report_filter",
    ),
    path("parttrace/", wipreport.parttrace, name="parttrace"),
    path("firststage/", wipreport.firststagereport, name="firststage"),
    path(
        "wipreport_filter/filter/",
        wipreport.wipreport_filter,
        name="wipreport_filter",
    ),
    path(
        "firststage/filter/",
        wipreport.firststage_report_filter,
        name="firststage_report_filter",
    ),
    path("home/", home.plant_data_screen, name="plant_data_screen"),
    path("get_plant_data/", home.get_plant_data, name="get_plant_data"),
    path("set_plant_code/", home.set_plant_code, name="set_plant_code"),
    path(
        "fanuc/dashboard/",
        fanuc_dashboard_page,
        name="fanuc_dashboard",
    ),
    path(
        "fanuc/api/dashboard/",
        fanuc_api_dashboard,
        name="fanuc_api_dashboard",
    ),
    path(
        "fanuc/api/machines/",
        fanuc_api_machines,
        name="fanuc_api_machines",
    ),
    # urls.py
    path(
        "getProcessMachineDataURL/",
        cell.get_process_machine_data,
        name="getProcessMachineDataURL",
    ),
    path("oeereport/", oeereport.oeereport, name="oeereport"),
    path("", oeedailyreport.oeedailyreport, name="oeedailyreport"),
    path(
        "oee_report_source/",
        oee_report_source_view,
        name="oee_report_source",
    ),
    path("dbnotconned/", mainviews.Dbnotconned, name="dbnotconned"),
    path("reportdashboard/", reportdashboard.reportdashboard, name="reportdashboard"),
    path(
        "get-sap-workcenters/",
        addmachine.get_sap_workcenters,
        name="get_sap_workcenters",
    ),
    path("cellmaster/", cellmaster.cellmaster, name="cellmaster"),
    path("get_cell_name/", cellmaster.get_cell_name, name="get_cell_name"),
    path("planneddowntime/", Planneddowntime, name="planneddowntime"),
    path("unplanneddowntime/", Unplanneddowtime, name="unplanneddowntime"),
    path(
        "add_unplanned_downtime/",
        add_unplanned_downtime,
        name="add_unplanned_downtime_alt",
    ),
    path(
        "get_unplanned_downtime_data/",
        get_unplanned_downtime_data,
        name="get_unplanned_downtime_data",
    ),
    path(
        "power_consumption/",
        powerconsumption.power_consumption,
        name="power_consumption",
    ),
    path(
        "power/ajax/machine/",
        powerconsumption.power_ajax_machine,
        name="power_ajax_machine",
    ),
    path(
        "power/ajax/hourly/",
        powerconsumption.power_ajax_hourly,
        name="power_ajax_hourly",
    ),
    path(
        "power/ajax/daily/", powerconsumption.power_ajax_daily, name="power_ajax_daily"
    ),
    path("power/live/", powerconsumption.power_ajax_seconds, name="power_ajax_seconds"),
    path("kpi-data/", powerconsumption.power_kpi_data, name="power_kpi_data"),
    path(
        "assemblyreport/filter/",
        asspack.assemblyreport_filter,
        name="assemblyreport_filter",
    ),
    path(
        "prepackingreport_filter/filter/",
        asspack.prepackingreport_filter,
        name="prepackingreport_filter",
    ),
    path(
        "prepackingreport_filter/options/",
        asspack.prepackingreport_filter_options,
        name="prepackingreport_filter_options",
    ),
    path(
        "prepackingreport_pdf/",
        asspack.prepacking_report_pdf,
        name="prepackingreport_pdf",
    ),
    path(
        "asspack/",
        asspack.asspack,
        name="asspack",
    ),
    path(
        "packing_report_filter/filter/",
        asspack.packing_report_filter,
        name="packing_report_filter",
    ),
    path("reprint_packing/", packing.reprint_for_packing, name="packing_print"),
    path(
        "packing_report_excel/",
        asspack.packing_report_excel,
        name="packing_report_excel",
    ),
    path(
        "packing_report_page/", asspack.packing_report_page, name="packing_report_page"
    ),
    path("devices/", devicestatus.DeviceList, name="devices"),
    path("devices/add/", devicestatus.add_device, name="add_device"),
    path("revtrace/", revtracereport.reverse_traceability_view, name="revtrace"),
    path("packing", packing.packing, name="packing"),
    path("add_packing/", packing.add_packing, name="add_packing"),
    path("prepacking_list/", prepacking.prepacking_list, name="prepackinglist"),
    path(
        "view_prepacking/<str:project_id>/",
        prepacking.view_prepacking_process,
        name="view_prepacking",
    ),
    path("packing_list/", packing.packing_list, name="packing_list"),
    path(
        "packing/view/<str:project_id>/",
        packing.view_packing_process,
        name="view_packing_process",
    ),
    path("pre_packing", prepacking.pre_packing, name="pre_packing"),
    path(
        "get_prepacking_processes/",
        prepacking.get_prepacking_processes,
        name="get_prepacking_processes",
    ),
    path(
        "save_prepacking_sequence/",
        prepacking.add_prepacking_sequence,
        name="save_prepacking_sequence",
    ),
    path("subprocesses/", finalassembly.sub_process_list, name="sub_process_list"),
    path(
        "subprocess/edit/<str:project_id>/", finalassembly.processseq, name="processseq"
    ),
    path(
        "subprocess/view/<str:project_id>/",
        finalassembly.view_process,
        name="edit_process",
    ),
    path(
        "subprocess/delete/<str:project_id>/",
        finalassembly.delete_process,
        name="delete_process",
    ),
    path(
        "traceability_logs",
        finalassembly.view_logs,
        name="traceability_logs",
    ),
    path("add_process", finalassembly.add_process, name="add_process"),
    # path("main_processlist/", finalassembly.Process_list, name="main_processlist"),
    path("processseq/<str:project_id>/", finalassembly.processseq, name="processseq"),
    path("addprocesslist/", finalassembly.add_process_list, name="addprocesslist"),
    path(
        "add_process_sequence",
        finalassembly.add_process_sequence,
        name="add_process_sequence",
    ),
    path(
        "get_sap_data_subprocess/<str:object_id>/",
        finalassembly.get_sap_data_subprocess,
        name="get_sap_data_subprocess",
    ),
    path("email/", email_page, name="email"),
    path("email/api/rows/", email_config_rows, name="email_config_rows"),
    path("email/api/detail/", email_config_detail, name="email_config_detail"),
    path("email/api/save/", email_config_save, name="email_config_save"),
    path("settings/module/", module_settings_page, name="module_settings"),
    path(
        "settings/module/api/list/",
        module_settings_list,
        name="module_settings_list",
    ),
    path(
        "settings/module/api/toggle/",
        module_settings_toggle,
        name="module_settings_toggle",
    ),
    # Shift Settings
    path("settings/shift/", shift_settings_page, name="shift_settings"),
    path("settings/shift/api/list/", shift_settings_list, name="shift_settings_list"),
    path("settings/shift/api/save/", shift_settings_save, name="shift_settings_save"),
    path(
        "settings/shift/api/delete/",
        shift_settings_delete,
        name="shift_settings_delete",
    ),
    path(
        "settings/role-module/",
        role_module_settings_page,
        name="role_module_settings",
    ),
    path(
        "settings/role-module/api/list/",
        role_module_settings_list,
        name="role_module_settings_list",
    ),
    path(
        "settings/role-module/api/toggle/",
        role_module_settings_toggle,
        name="role_module_settings_toggle",
    ),
    # ---------- Press Machine ----------
    path("pic2light/report/", pick2light.pic2light_report, name="pic2light_report"),
    path(
        "pic2light/report/api/",
        pick2light.pic2light_report_api,
        name="pic2light_report_api",
    ),
    path("settings/pages/", page_settings_page, name="page_settings"),
    path("settings/pages/api/list/", page_settings_list, name="page_settings_list"),
    path(
        "settings/pages/api/toggle/",
        page_settings_toggle,
        name="page_settings_toggle",
    ),
    path(
        "pic2light/camera-image/",
        pick2light.pic2light_camera_image,
        name="pic2light_camera_image",
    ),
]

urlpatterns = [
    *Dashboard_OEEproject,
    *extraUrls,
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)


if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)


if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
