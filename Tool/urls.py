from django.urls import path

from .views import tool_lifecycle, toolmanagement
from .views.tool_calibration import calibration_views
from .views.tool_calibration import dashboard as tool_calib_dashboard
from .views.tool_calibration import fixture_master, masters, tool_pages

CalibrationUrls = [
    path(
        "master/tool-fixture/add/",
        fixture_master.tool_fixture_master_add,
        name="tool_fixture_master_add",
    ),
    path(
        "master/tool-fixture/list/",
        fixture_master.tool_fixture_master_list,
        name="tool_fixture_master_list",
    ),
    path(
        "master/tool-entry/<tool_number>/",
        tool_pages.tool_entry_page,
        name="tool_entry_page",
    ),
    path(
        "master/tool-history/<tool_number>/",
        tool_pages.tool_history_page,
        name="tool_history_page",
    ),
    path(
        "master/tool-calibrate/<str:tool_number>/",
        tool_pages.tool_calibration_page,
        name="tool_calibration_page",
    ),
    path("master/service/", masters.service_master, name="service_master"),
    path("master/comments/", masters.comments_master, name="comments_master"),
    path("master/service/update/", masters.update_service, name="update_service"),
    path("master/service/delete/", masters.delete_service, name="delete_service"),
    path(
        "master/comments/update/",
        masters.update_comment,
        name="update_comment",
    ),
    path(
        "master/comments/delete/",
        masters.delete_comment,
        name="delete_comment",
    ),
    # calibration list pages (GLOBAL)
    path(
        "master/tool-calibration/pass/",
        calibration_views.calibration_list_by_status,
        {"status": "Pass"},
        name="pass_calibrations",
    ),
    path(
        "master/tool-calibration/service/",
        calibration_views.calibration_list_by_status,
        {"status": "Service"},
        name="service_calibrations",
    ),
    path(
        "master/tool-calibration/rejection/",
        calibration_views.calibration_list_by_status,
        {"status": "Rejection"},
        name="reject_calibrations",
    ),
    path(
        "master/vendors/",
        masters.vendor_master,
        name="vendor_master",
    ),
    path(
        "master/vendors/update/",
        masters.update_vendor,
        name="update_vendor",
    ),
    path(
        "master/vendors/delete/",
        masters.delete_vendor,
        name="delete_vendor",
    ),
    path("master/process/", masters.process_master, name="process_master"),
    path(
        "master/process/update/",
        masters.update_process,
        name="master_update_process",
    ),
    path(
        "master/process/delete/",
        masters.delete_process,
        name="master_delete_process",
    ),
    path(
        "master/calibrations/completed/",
        calibration_views.completed_calibration_list,
        name="completed_calibration_list",
    ),
    path(
        "master/calibration-history/<str:tool_number>/",
        calibration_views.calibration_history_by_tool,
        name="calibration_history_by_tool",
    ),
    path(
        "master/calibration/approve/",
        calibration_views.approve_calibration,
        name="approve_calibration",
    ),
    path(
        "master/tool-fixture/edit/<str:record_id>/",
        fixture_master.tool_fixture_master_edit,
        name="tool_fixture_master_edit",
    ),
    path(
        "tool-dashboard/",
        tool_calib_dashboard.tool_dashboard,
        name="tool_dashboard",
    ),
]


ToolUrls = [
    path("parent/table/", toolmanagement.parent_table_view, name="parent_table"),
    path("parent/add/", toolmanagement.add_parent_tool, name="add_parent"),
    path(
        "parent/update/<str:record_id>/",
        toolmanagement.update_parent_tool,
        name="update_parent_tool",
    ),
    path(
        "parent/assemble/<str:record_id>/",
        toolmanagement.parent_assemble_view,
        name="parent_assemble_view",
    ),
    path(
        "parent/assemble/save/<str:record_id>/",
        toolmanagement.assemble_parent_tool,
        name="assemble_parent_tool",
    ),
    path(
        "parent/delete/<str:parent_id>/",
        toolmanagement.delete_parent_tool,
        name="delete_parent",
    ),
    path("child/table/", toolmanagement.child_table_view, name="child_table"),
    path("child/add/", toolmanagement.add_child_tool, name="add_child"),
    path(
        "child/update/<str:record_id>/",
        toolmanagement.update_child_tool,
        name="update_child_tool",
    ),
    path(
        "child/delete/<str:child_id>/",
        toolmanagement.delete_child_tool,
        name="delete_child",
    ),
    path("coil/table/", toolmanagement.coil_table_view, name="coil_table"),
    path("coil/add/", toolmanagement.add_coil, name="add_coil"),
    path(
        "coil/update/<str:record_id>/", toolmanagement.update_coil, name="update_coil"
    ),
    path(
        "coil/items/<str:record_id>/", toolmanagement.coil_items_view, name="coil_items"
    ),
    path(
        "coil/items/add/<str:record_id>/",
        toolmanagement.add_coil_item,
        name="add_coil_item",
    ),
    path(
        "coil/items/update/<str:record_id>/",
        toolmanagement.update_coil_item,
        name="update_coil_item",
    ),
    path(
        "coil/items/delete/<str:record_id>/",
        toolmanagement.delete_coil_item,
        name="delete_coil_item",
    ),
    path("coil/delete/<str:coil_id>/", toolmanagement.delete_coil, name="delete_coil"),
    path(
        "tool-management/",
        toolmanagement.tool_management_home,
        name="tool_management_home",
    ),
    path(
        "child/items/<str:record_id>/",
        toolmanagement.child_items_view,
        name="child_items",
    ),
    path(
        "child/items/add/<str:record_id>/",
        toolmanagement.add_child_item,
        name="add_child_item",
    ),
    path(
        "child/item/update/<str:record_id>/",
        toolmanagement.update_child_item,
        name="update_child_item",
    ),
    path(
        "child/item/delete/<str:record_id>/",
        toolmanagement.delete_child_item,
        name="delete_child_item",
    ),
]

ToolLifeCycleUrls = [
    path(
        "tool-lifecycle/dashboard/",
        tool_lifecycle.tool_lifecycle_dashboard,
        name="tool_lifecycle_dashboard",
    ),
    path(
        "tool-lifecycle/",
        tool_lifecycle.tool_lifecycle_main,
        name="tool_lifecycle_main",
    ),
    path(
        "tool-lifecycle/masters/",
        tool_lifecycle.master_management,
        name="tool_lifecycle_masters",
    ),
    path(
        "tool-lifecycle/masters/update/",
        tool_lifecycle.tool_lifecycle_master_update,
        name="tool_lifecycle_master_update",
    ),
    path(
        "tool-lifecycle/masters/delete/",
        tool_lifecycle.tool_lifecycle_master_delete,
        name="tool_lifecycle_master_delete",
    ),
    path(
        "tool-lifecycle/entry/",
        tool_lifecycle.tool_lifecycle_entry,
        name="tool_lifecycle_entry",
    ),
    path(
        "tool-lifecycle/entry/update/<str:record_id>/",
        tool_lifecycle.tool_lifecycle_entry_update,
        name="tool_lifecycle_entry_update",
    ),
    path(
        "tool-lifecycle/entries/",
        tool_lifecycle.tool_lifecycle_entry_list,
        name="tool_lifecycle_entry_list",
    ),
    path(
        "tool-lifecycle/entries/data/",
        tool_lifecycle.tool_lifecycle_entry_data,
        name="tool_lifecycle_entry_data",
    ),
    path(
        "tool-lifecycle/entry/delete/<str:record_id>/",
        tool_lifecycle.tool_lifecycle_entry_delete,
        name="tool_lifecycle_entry_delete",
    ),
]


urlpatterns = [
    *CalibrationUrls,
    *ToolUrls,
    *ToolLifeCycleUrls,
]
