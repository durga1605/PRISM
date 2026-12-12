from datetime import datetime, timedelta

from django.test import SimpleTestCase

from core.views.heattreatment import _group_records_by_charge
from core.utility.machine_plan import get_cycle_setup_plan_qty_map
from core.views.line_monitoring import (
    PLANT_TIMEZONE,
    _cycle_activity_summary,
    _machine_activity_status,
    _machine_setup_grace_seconds,
)


class HeatTreatmentReportGroupingTests(SimpleTestCase):
    def test_groups_charge_work_order_and_operator_from_all_process_records(self):
        records = [
            {
                "charge_no": 123,
                "work_orders": [{"workorder_no": "WO-1"}],
                "operator_id": "",
                "batch_no": [{"batch_no": "B-1"}],
                "scanned_machine": "PRW01",
                "process_name": "prewashing",
                "start_time": datetime(2026, 12, 10, 8, 0),
                "end_time": datetime(2026, 12, 10, 9, 0),
            },
            {
                "charge_no": 123,
                "work_orders": ["WO-2"],
                "operator_id": "100013",
                "batch_no": ["B-2", "B-3"],
                "scanned_machine": "PRH02",
                "process_name": "Preheating",
                "start_time": datetime(2026, 12, 10, 10, 0),
                "end_time": datetime(2026, 12, 10, 11, 0),
            },
        ]

        groups = _group_records_by_charge(records)

        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["charge_no"], "123")
        self.assertEqual(groups[0]["operator_id"], "100013")
        self.assertEqual(
            groups[0]["work_orders"],
            ["WO-1", "WO-2"],
        )
        self.assertEqual(
            groups[0]["processes"][1]["batch_no"],
            ["B-2", "B-3"],
        )

    def test_keeps_distinct_charges_in_source_order(self):
        records = [
            {"chargeno": "C-1", "operator_id": "1"},
            {"chargeno": "C-2", "operator_id": "2"},
            {"chargeno": "C-1", "operator_id": "1"},
        ]

        groups = _group_records_by_charge(records)

        self.assertEqual([group["charge_no"] for group in groups], ["C-1", "C-2"])
        self.assertEqual(len(groups[0]["processes"]), 2)


class ProductionMachineStatusTests(SimpleTestCase):
    def setUp(self):
        self.shift_start = datetime(2026, 12, 7, 8, 0, tzinfo=PLANT_TIMEZONE)
        self.shift_end = datetime(2026, 12, 7, 17, 0, tzinfo=PLANT_TIMEZONE)
        self.cycle_stop = datetime(2026, 12, 7, 12, 42, 47, tzinfo=PLANT_TIMEZONE)

    def test_cycle_start_within_setup_grace_adds_no_idle_time(self):
        next_start = self.cycle_stop + timedelta(seconds=20)

        status, idle_seconds = _cycle_activity_summary(
            [
                (self.cycle_stop - timedelta(minutes=2), self.cycle_stop),
                (next_start, next_start + timedelta(seconds=30)),
            ],
            self.shift_start,
            self.shift_end,
            next_start + timedelta(seconds=30),
            20,
        )

        self.assertEqual(status, "Running")
        self.assertEqual(idle_seconds, 0)

    def test_idle_time_starts_after_setup_grace_and_is_retained(self):
        next_start = self.cycle_stop + timedelta(seconds=80)
        now = next_start + timedelta(seconds=30)

        status, idle_seconds = _cycle_activity_summary(
            [
                (self.cycle_stop - timedelta(minutes=2), self.cycle_stop),
                (next_start, now),
            ],
            self.shift_start,
            self.shift_end,
            now,
            20,
        )

        self.assertEqual(status, "Running")
        self.assertEqual(idle_seconds, 60)

    def test_open_gap_becomes_idle_after_setup_grace(self):
        now = self.cycle_stop + timedelta(seconds=80)

        status, idle_seconds = _cycle_activity_summary(
            [(self.cycle_stop - timedelta(minutes=12), self.cycle_stop)],
            self.shift_start,
            self.shift_end,
            now,
            20,
        )

        self.assertEqual(status, "Idle")
        self.assertEqual(idle_seconds, 60)

    def test_idle_grace_does_not_add_cycle_time(self):
        now = self.cycle_stop + timedelta(seconds=30)

        status, idle_seconds = _cycle_activity_summary(
            [(self.cycle_stop - timedelta(minutes=12), self.cycle_stop)],
            self.shift_start,
            self.shift_end,
            now,
            20,
        )

        self.assertEqual(status, "Idle")
        self.assertEqual(idle_seconds, 10)

    def test_setup_grace_prefers_selected_part_configuration(self):
        cycle_maps = {
            "part_setup_grace_seconds": {"PART-1": {"KM-1": 20}},
            "machine_setup_grace_seconds": {"KM-1": 720},
        }

        self.assertEqual(
            _machine_setup_grace_seconds(cycle_maps, "KM-1", "PART-1"), 20
        )
        self.assertEqual(_machine_setup_grace_seconds(cycle_maps, "KM-1"), 720)
        self.assertIsNone(_machine_setup_grace_seconds({}, "KM-UNKNOWN"))

    def test_activity_fallback_uses_setup_grace(self):
        now = datetime(2026, 12, 7, 14, 20)
        status = _machine_activity_status(
            actual=1,
            last_activity=now - timedelta(minutes=2),
            now=now,
            live_status_window=True,
            source_info={},
            setup_grace_seconds=20,
        )

        self.assertEqual(status, "Idle")

    def test_missing_or_zero_actual_overrides_running_cycle_status(self):
        now = datetime(2026, 12, 7, 14, 20)

        for actual in (None, 0):
            with self.subTest(actual=actual):
                status = _machine_activity_status(
                    actual=actual,
                    last_activity=now,
                    now=now,
                    live_status_window=True,
                    source_info={"cycle_status": "Running"},
                    setup_grace_seconds=20,
                )

                self.assertEqual(status, "Idle")


class MachinePlanTests(SimpleTestCase):
    def test_daily_plan_divides_by_cycle_plus_setup(self):
        config = {
            "processes": [
                {
                    "process": [
                        {
                            "machines": [
                                {
                                    "machineName": "KM-1",
                                    "processStatus": "Active",
                                    "cycleTime": "00:01:30",
                                    "setupTime": "00:00:20",
                                    "createdAt": datetime(2026, 12, 1),
                                }
                            ]
                        }
                    ]
                }
            ]
        }

        class FakeCollection:
            def __init__(self, documents):
                self.documents = documents

            def find(self, query, projection):
                _ = query, projection
                return self.documents

        class FakeDatabase:
            def __getitem__(self, name):
                if name != "PMS_oee_cell":
                    raise AssertionError(f"Unexpected timing source: {name}")
                return FakeCollection([config])

        planned = get_cycle_setup_plan_qty_map(
            FakeDatabase(),
            ["KM-1"],
            "034",
            shifts=[{"start_time": "08:00", "end_time": "10:00"}],
            production_seconds=1100,
        )

        self.assertEqual(planned["KM-1"], 10)