from contextlib import ExitStack
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase

from core.utility.machine_plan import get_cycle_setup_plan_qty_map
from core.views.machinedashboard import (
    _build_filter_context,
    machine_dashboard_project_select,
)
from core.views.oeedailyreport import _combined_daily_results


class FakeCollection:
    def __init__(self, docs):
        self.docs = docs

    def find(self, query=None, projection=None):
        def matches(row, criteria):
            for key, expected in (criteria or {}).items():
                if key == "$or":
                    if not any(matches(row, clause) for clause in expected):
                        return False
                elif key == "$and":
                    if not all(matches(row, clause) for clause in expected):
                        return False
                elif "." in key:
                    continue
                elif hasattr(expected, "search"):
                    if not expected.search(str(row.get(key) or "")):
                        return False
                elif isinstance(expected, dict) and "$in" in expected:
                    if row.get(key) not in expected["$in"]:
                        return False
                elif row.get(key) != expected:
                    return False
            return True

        return [row for row in self.docs if matches(row, query)]

    def distinct(self, field, query=None):
        return sorted({doc.get(field) for doc in self.docs if doc.get(field)})


class FakeDatabase(dict):
    pass


class MachinePlanTests(SimpleTestCase):
    def test_plan_uses_cycle_plus_setup_and_30_min_break_per_shift(self):
        db = FakeDatabase(
            PMS_machine_info=FakeCollection(
                [
                    {"machine_name": "M1"},
                    {
                        "machine_name": "M2",
                        "cycleTime": "12:00",
                        "setupTime": "12:00",
                    },
                ]
            ),
            PMS_oee_cell=FakeCollection(
                [
                    {
                        "processes": [
                            {
                                "process": [
                                    {
                                        "machines": [
                                            {
                                                "machineName": "M1",
                                                "cycleTime": "01:00",
                                                "setupTime": "02:00",
                                            },
                                        ]
                                    },
                                    {
                                        "machines": [
                                            {
                                                "machineName": "M2",
                                                "cycleTime": "12:00",
                                                "setupTime": "12:00",
                                            }
                                        ]
                                    },
                                ]
                            }
                        ]
                    }
                ]
            ),
        )
        shifts = [
            {"start_time": "08:00", "end_time": "16:30"},
            {"start_time": "16:30", "end_time": "01:00"},
            {"start_time": "01:00", "end_time": "08:00"},
        ]

        plan = get_cycle_setup_plan_qty_map(
            db, ["M1", "M2"], "034", shifts=shifts
        )

        self.assertEqual(plan, {"M1": 450, "M2": 56})

    def test_oee_daily_report_uses_same_capacity_plan(self):
        db = FakeDatabase(
            PMS_machine_info=FakeCollection([{"machine_name": "M1"}]),
            PMS_oee_cell=FakeCollection(
                [
                    {
                        "processes": [
                            {
                                "process": [
                                    {
                                        "machines": [
                                            {
                                                "machineName": "M1",
                                                "cycleTime": "01:00",
                                                "setupTime": "02:00",
                                            }
                                        ]
                                    }
                                ]
                            }
                        ]
                    }
                ]
            ),
        )
        shifts = [
            {"start_time": "08:00", "end_time": "16:30"},
            {"start_time": "16:30", "end_time": "01:00"},
            {"start_time": "01:00", "end_time": "08:00"},
        ]
        rows = [{"machine": "M1", "actual": 10}]

        with ExitStack() as stack:
            stack.enter_context(
                patch(
                    "core.views.oeedailyreport._get_oee_source_groups",
                    return_value=(["M1"], [], [], True),
                )
            )
            stack.enter_context(
                patch(
                    "core.views.oeedailyreport.get_active_shifts",
                    return_value=shifts,
                )
            )
            stack.enter_context(
                patch(
                    "core.views.oeedailyreport.fetch_fanuc_daily_records",
                    return_value=rows,
                )
            )
            stack.enter_context(
                patch(
                    "core.views.oeedailyreport.fetch_live_daily_records",
                    return_value=[],
                )
            )
            stack.enter_context(
                patch(
                    "core.views.oeedailyreport.dedupe_daily_rows",
                    side_effect=lambda values: values,
                )
            )
            stack.enter_context(
                patch(
                    "core.views.oeedailyreport._sum_actual_counts",
                    return_value=10,
                )
            )
            stack.enter_context(
                patch(
                    "core.views.oeedailyreport.merge_and_cap",
                    side_effect=lambda values, _: (values, False),
                )
            )
            stack.enter_context(patch("core.views.oeedailyreport.log_traceability"))
            result, _, _ = _combined_daily_results(
                db,
                None,
                {},
                "2026-11-17",
                "2026-11-17",
                "034",
                ["M1"],
                {"M1"},
            )

        self.assertEqual(result[0]["planned"], 450)

    @patch("core.views.machinedashboard.cache.get_or_set")
    def test_dashboard_hides_manual_category_machines(self, get_or_set):
        collection = FakeCollection(
            [
                {"machine_name": "M1", "cell_id": "P-CELL1", "category": "mbd"},
                {"machine_name": "M2", "cell_id": "P-CELL1", "category": "Manual"},
            ]
        )
        db = FakeDatabase(PMS_machine_info=collection)
        get_or_set.return_value = {"all_cells": ["P-CELL1"]}

        context = _build_filter_context(
            db,
            {
                "plant_code": "034",
                "project_filter": "",
                "cell_filter": "",
                "machine_filter": "M2",
            },
        )

        self.assertEqual(context["all_machines"], ["M1"])
        self.assertEqual(context["filtered_machines"], [])
        self.assertEqual(
            context["machine_cell_map"],
            [{"machine_name": "M1", "cell_id": "P-CELL1"}],
        )

    @patch("core.views.machinedashboard.cache.get_or_set")
    def test_dashboard_scopes_direct_entry_to_selected_customer(self, get_or_set):
        collection = FakeCollection(
            [
                {"machine_name": "M1", "cell_name": "Acme Block B", "category": "mbd"},
                {"machine_name": "M2", "cell_id": "Other-CELL1", "category": "mbd"},
                {"machine_name": "M3", "cell_id": "Acme Block C", "category": "mbd"},
            ]
        )
        db = FakeDatabase(PMS_machine_info=collection)
        get_or_set.return_value = {"all_cells": ["Acme Block C", "Other-CELL1"]}

        context = _build_filter_context(
            db,
            {
                "plant_code": "034",
                "project_filter": "Acme",
                "cell_filter": "",
                "machine_filter": "",
                "customer_filter": "Acme",
            },
        )

        self.assertEqual(context["all_machines"], ["M1", "M3"])
        self.assertEqual(context["all_cells"], ["Acme Block C"])

    def test_project_picker_redirects_to_dashboard(self):
        request = RequestFactory().get("/machine_dashboard/project_select/")
        request.session = {
            "user_id": "user-1",
            "plant_code": "034",
            "selected_customer_name": "Acme",
        }

        response = machine_dashboard_project_select(request)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/machine_dashboard/")
