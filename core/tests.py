from datetime import datetime, timedelta

from django.test import SimpleTestCase

from core.views.line_monitoring import _production_machine_status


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