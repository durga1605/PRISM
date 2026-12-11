from datetime import datetime, timedelta

from django.test import SimpleTestCase

from core.views.heattreatment import _group_records_by_charge
from core.views.line_monitoring import (
    PLANT_TIMEZONE,
    _machine_status_activity,
    _mtlink_machine_metrics,
    _production_machine_status,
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
        self.now = datetime(2026, 12, 7, 14, 20)
        self.machine = {"enabled": True, "status": "Active"}

    def test_recent_count_is_running(self):
        status = _production_machine_status(
            self.machine,
            actual=10,
            last_activity=self.now - timedelta(minutes=19),
            now=self.now,
            live_status_window=True,
        )

        self.assertEqual(status, "Running")

    def test_twenty_minute_gap_after_production_is_idle(self):
        status = _production_machine_status(
            self.machine,
            actual=10,
            last_activity=self.now - timedelta(minutes=20),
            now=self.now,
            live_status_window=True,
        )

        self.assertEqual(status, "Idle")

    def test_no_production_since_shift_start_is_down(self):
        status = _production_machine_status(
            self.machine,
            actual=0,
            last_activity=None,
            now=self.now,
            live_status_window=True,
        )

        self.assertEqual(status, "Down")

    def test_mtlink_event_time_drives_status_instead_of_trace_time(self):
        now = datetime(2026, 12, 7, 16, 13, tzinfo=PLANT_TIMEZONE)
        event_start = now - timedelta(minutes=23)
        event = {
            "machine": "KM-TU-33",
            "source": "PartCounter",
            "count": 1,
            "value": 190,
            "status": "completed",
            "event_key": "event-190",
            "start": event_start.isoformat(),
            "end": (event_start + timedelta(seconds=30)).isoformat(),
        }

        class FakeCollection:
            def find(self, query, projection=None):
                return [event] if "machine" in query else []

        class FakeDatabase:
            def list_collection_names(self):
                return ["mtlink_data"]

            def __getitem__(self, name):
                return FakeCollection()

        source_info = _mtlink_machine_metrics(
            FakeDatabase(),
            [{"machine_name": "KM-TU-33"}],
            now.replace(hour=8, minute=0, second=0, microsecond=0),
            now.replace(hour=17, minute=0, second=0, microsecond=0),
            "034",
        )["KM-TU-33"]
        last_activity = _machine_status_activity(
            source_info, self.now - timedelta(minutes=1)
        )
        status = _production_machine_status(
            self.machine,
            source_info["actual"],
            last_activity,
            now.replace(tzinfo=None),
            live_status_window=True,
        )

        self.assertEqual(status, "Idle")