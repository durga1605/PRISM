import json
from datetime import datetime
from unittest.mock import Mock, call, patch
from zoneinfo import ZoneInfo

from django.test import RequestFactory, SimpleTestCase

from core.oee_report_source import oee_report_source
from core.views.oeedailyreport import _date_range_query as daily_date_range_query
from core.views.oeedailyreport import _get_project_scoped_machines
from core.views.oeereport import _date_range_query as shift_date_range_query
from core.views.oeereport import _get_daily_planning_targets
from core.views.oeedailyreport import _get_oee_source_groups

IST = ZoneInfo("Asia/Kolkata")
START_DATE = "2026-01-01"
END_DATE = "2026-02-15"


class OeeReportDateRangeTests(SimpleTestCase):
    def test_shift_report_accepts_range_longer_than_31_days(self):
        query = shift_date_range_query(START_DATE, END_DATE)

        self.assertEqual(query["date"]["$gte"], datetime(2026, 1, 1, tzinfo=IST))
        self.assertEqual(query["date"]["$lt"], datetime(2026, 2, 16, tzinfo=IST))

    def test_daily_report_accepts_range_longer_than_31_days(self):
        query = daily_date_range_query(START_DATE, END_DATE)

        self.assertEqual(
            query["$or"][0]["date"]["$gte"], datetime(2026, 1, 1, tzinfo=IST)
        )
        self.assertEqual(
            query["$or"][0]["date"]["$lt"], datetime(2026, 2, 16, tzinfo=IST)
        )

    @patch("core.oee_report_source.fetch_live_daily_records")
    @patch(
        "core.oee_report_source.machines_by_oee_source_details",
        return_value=([], ["M1"], []),
    )
    @patch("core.oee_report_source.get_db_connection_machine")
    def test_shared_source_accepts_long_range_and_returns_actual_total(
        self, get_db, _machines, fetch_rows
    ):
        get_db.return_value = object()
        fetch_rows.return_value = [{"actual": 7}, {"total_count": 4}]
        request = RequestFactory().post(
            "/oee/",
            {
                "start_date": START_DATE,
                "end_date": END_DATE,
                "type": "daily",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        request.session = {"plant_code": "TEST"}

        response = oee_report_source(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["total_actual"], 11)
        fetch_rows.assert_called_once()

    @patch(
        "core.views.oeereport.get_daily_planned_qty_map",
        side_effect=[{"M1": 10}, {"M1": 12}],
    )
    @patch(
        "core.views.oeereport.build_machine_alias_map",
        return_value={"M1": "M1"},
    )
    def test_planning_targets_reuse_machine_and_month_plan_lookups(
        self, build_aliases, planned_map
    ):
        targets = _get_daily_planning_targets(
            object(), ["2026-01-01", "2026-01-02"], {"M1"}, "TEST"
        )

        self.assertEqual(targets[("2026-01-01", "M1")], 10)
        self.assertEqual(targets[("2026-01-02", "M1")], 12)
        build_aliases.assert_called_once()
        first_cache = planned_map.call_args_list[0].kwargs["plan_doc_cache"]
        second_cache = planned_map.call_args_list[1].kwargs["plan_doc_cache"]
        self.assertIs(first_cache, second_cache)

    def test_source_groups_fall_back_when_detail_helper_is_unavailable(self):
        with (
            patch(
                "core.views.oeedailyreport.oee_report_source.machines_by_oee_source_details",
                None,
            ),
            patch(
                "core.views.oeedailyreport.machines_by_oee_source",
                return_value=(["F1"], ["L1"]),
            ),
        ):
            self.assertEqual(
                _get_oee_source_groups(object(), ["F1", "L1"]),
                (["F1"], ["L1"], [], False),
            )


class OeeCustomerMachineScopeTests(SimpleTestCase):
    def test_customer_scope_uses_all_matching_machine_cell_ids(self):
        matching_cells = ["BMW BLOCK C", "bmw BLOCK B"]
        machine_info = Mock()
        machine_info.distinct.side_effect = [
            matching_cells + ["AUDI BLOCK A"],
            ["Machine A", "Machine B"],
        ]
        request = type(
            "Request", (), {"session": {"selected_customer_name": "BMW"}}
        )()

        machines = _get_project_scoped_machines(
            {"PMS_machine_info": machine_info}, request
        )

        self.assertEqual(machines, ["Machine A", "Machine B"])
        self.assertEqual(
            machine_info.distinct.call_args_list,
            [
                call("cell_id"),
                call("machine_name", {"cell_id": {"$in": matching_cells}}),
            ],
        )

    def test_customer_without_matching_cell_ids_returns_no_machines(self):
        machine_info = Mock()
        machine_info.distinct.return_value = ["BMW BLOCK C", "AUDI BLOCK A"]
        request = type(
            "Request", (), {"session": {"selected_customer_name": "XYZ"}}
        )()

        machines = _get_project_scoped_machines(
            {"PMS_machine_info": machine_info}, request
        )

        self.assertEqual(machines, [])
        machine_info.distinct.assert_called_once_with("cell_id")
