from django.urls import path

from Planning.views import dailyplan, demandmaster, planning

urlpatterns = [
    # Planning Module URLs
    path("", planning.planning_view, name="planning_view"),
    path(
        "upload-planning-file/",
        planning.upload_planning_file,
        name="upload_planning_file",
    ),
    path(
        "check-planning-month-upload/",
        planning.check_planning_month_upload,
        name="check_planning_month_upload",
    ),
    path(
        "remove-planning-month-upload/",
        planning.remove_planning_month_upload,
        name="remove_planning_month_upload",
    ),
    path(
        "get-planning-data/<str:planning_id>/",
        planning.get_planning_data,
        name="get_planning_data",
    ),
    path(
        "get-planning-summary/",
        planning.get_planning_summary,
        name="get_planning_summary",
    ),
    path(
        "delete-planning-data/",
        planning.delete_planning_data,
        name="delete_planning_data",
    ),
    path(
        "update-planning-row/", planning.update_planning_row, name="update_planning_row"
    ),
    path(
        "get-planning-filter/", planning.get_planning_filter, name="get_planning_filter"
    ),
    path("get-filter-options/", planning.get_filter_options, name="get_filter_options"),
    path(
        "download-planning-template/",
        planning.download_planning_template,
        name="download_planning_template",
    ),
    path(
        "get-planned-part-nos/",
        planning.get_planned_part_nos,
        name="get_planned_part_nos",
    ),
    path(
        "get-machines-for-part/",
        planning.get_machines_for_part,
        name="get_machines_for_part",
    ),
    path(
        "get-today-planned-parts/",
        planning.get_today_planned_parts,
        name="get_today_planned_parts",
    ),
    path(
        "get-machines-from-pms/",
        planning.get_machines_from_pms,
        name="get_machines_from_pms",
    ),
    path(
        "save-daily-plan/",
        planning.save_daily_plan,
        name="save_daily_plan",
    ),
    path(
        "get-daily-plan-entries/",
        planning.get_daily_plan_entries,
        name="get_daily_plan_entries",
    ),
    path(
        "update-daily-plan-machine/",
        planning.update_daily_plan_machine,
        name="update_daily_plan_machine",
    ),
    path(
        "daily-plan-machine-edit-history/",
        planning.get_daily_plan_machine_edit_history,
        name="daily_plan_machine_edit_history",
    ),
    path(
        "save_demand_master_data/",
        demandmaster.save_demand_master_data,
        name="save_demand_master_data",
    ),
    path(
        "get_demand_master_data/",
        demandmaster.get_demand_master_data,
        name="get_demand_master_data",
    ),
    path("demandmaster/", demandmaster.demand_master, name="demandmaster"),
    path("ppcdemand/", demandmaster.ppcdemand, name="ppcdemand"),
    path("rmdemand/", demandmaster.rmdemand, name="rmdemand"),
    path(
        "ppc-blankreq/<str:record_id>/", demandmaster.ppc_blankreq, name="ppc_blankreq"
    ),
    path("dailyplan/", dailyplan.Dailyplanproduction, name="dailyplan"),
    path("daily_planlist/", dailyplan.daily_planlist, name="daily_planlist"),
    path("policy/", dailyplan.policy, name="policy"),
    path(
        "update-plan-status/", dailyplan.update_plan_status, name="update_plan_status"
    ),
    path("get-processes/", dailyplan.get_processes_by_part, name="get_processes"),
    path("get-machines/", dailyplan.get_machines_by_process, name="get_machines"),
    path(
        "get_machines_by_partname/",
        dailyplan.get_machines_by_partname,
        name="get_machines_by_partname",
    ),
]
