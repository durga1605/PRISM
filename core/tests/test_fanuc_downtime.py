"""Tests for FANUC downtime calculations."""

from datetime import date, datetime
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from core.fanuc.constants import DOWNTIME_STATUSES
from core.fanuc.repository import get_downtime_events
from core.fanuc.service import build_dashboard_payload
from core.fanuc.utils.timezone import IST


class _FakeColl:
    def __init__(self, docs):
        self._docs = docs

    def find(self, query=None, projection=None):
        filtered = list(self._docs)
        if query:
            filtered = [doc for doc in filtered if _doc_matches(doc, query)]
        return _FakeResult(filtered)


def _doc_matches(doc, query):
    """Simple query matcher for _FakeColl tests."""
    if not query:
        return True
    if "$and" in query:
        return all(_doc_matches(doc, q) for q in query["$and"])
    if "$or" in query:
        return any(_doc_matches(doc, q) for q in query["$or"])
    for key, value in query.items():
        if key == "_id":
            continue
        if isinstance(value, dict):
            if "$in" in value:
                if str(doc.get(key)) not in [str(v) for v in value["$in"]]:
                    return False
            elif "$gte" in value and "$lt" in value:
                doc_val = str(doc.get(key) or "")
                if not (value["$gte"] <= doc_val < value["$lt"]):
                    return False
            elif "$gt" in value:
                doc_val = str(doc.get(key) or "")
                if not (doc_val > value["$gt"]):
                    return False
        else:
            if str(doc.get(key)) != str(value):
                return False
    return True


class _FakeResult:
    def __init__(self, docs):
        self._docs = docs

    def sort(self, field, direction=1):
        reverse = direction == -1
        self._docs.sort(key=lambda d: str(d.get(field, "")), reverse=reverse)
        return self

    def __iter__(self):
        return iter(self._docs)

    def __len__(self):
        return len(self._docs)


class _FakeDb:
    def __init__(self, coll_name, docs):
        self._coll_name = coll_name
        self._docs = docs

    def __getitem__(self, name):
        if name == self._coll_name:
            return _FakeColl(self._docs)
        return _FakeColl([])


class DowntimeEventTests(TestCase):
    @patch("core.fanuc.repository._get_db")
    def test_get_downtime_events(self, mock_get_db):
        """Verify downtime events are fetched correctly."""
        mock_db = _FakeDb(
            "mtlink_downtime",
            [
                {
                    "event_key": "e1",
                    "machine": "KM-TU-13",
                    "value": "STOP",
                    "start": "2026-10-05T10:00:00+05:30",
                    "end": "2026-10-05T10:20:00+05:30",
                    "duration_seconds": 1200,
                }
            ],
        )
        mock_get_db.return_value = mock_db

        start = datetime(2026, 10, 5, 8, 0, tzinfo=IST)
        end = datetime(2026, 10, 6, 8, 0, tzinfo=IST)
        events = get_downtime_events("041", ["KM-TU-13"], start, end)

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["machine"], "KM-TU-13")
        self.assertEqual(events[0]["value"], "STOP")


class DowntimeShiftSplitTests(TestCase):
    @patch("core.fanuc.service.get_runtime_events")
    @patch("core.fanuc.service.get_downtime_events")
    @patch("core.fanuc.service.get_production_counts")
    @patch("core.fanuc.service.get_fanuc_machines")
    @patch("core.fanuc.service.get_shift_windows")
    @patch("core.fanuc.service.get_production_day_window")
    def test_stop_split_across_shift_1_and_shift_2(
        self,
        mock_prod_window,
        mock_shifts,
        mock_machines,
        mock_prod_counts,
        mock_downtime,
        mock_runtime,
    ):
        """STOP 16:29-16:35 should have 6m total downtime."""
        mock_prod_window.return_value = (
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 6, 8, 0, tzinfo=IST),
        )
        mock_machines.return_value = [
            {"machine_name": "KM-TU-13", "cell_id": "C1", "status": "Active"}
        ]
        mock_prod_counts.return_value = {}
        mock_downtime.return_value = [
            {
                "event_key": "e1",
                "machine": "KM-TU-13",
                "value": "STOP",
                "start": datetime(2026, 10, 5, 16, 29, tzinfo=IST),
                "end": datetime(2026, 10, 5, 16, 35, tzinfo=IST),
                "duration_seconds": 360,
            }
        ]
        mock_runtime.return_value = []
        mock_shifts.return_value = [
            {
                "name": "Shift 1",
                "display_order": 1,
                "start": datetime(2026, 10, 5, 8, 0, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 5, 16, 30, tzinfo=IST).isoformat(),
                "duration_seconds": 30600,
            },
            {
                "name": "Shift 2",
                "display_order": 2,
                "start": datetime(2026, 10, 5, 16, 30, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 6, 1, 0, tzinfo=IST).isoformat(),
                "duration_seconds": 30600,
            },
        ]

        payload = build_dashboard_payload(plant_code="041")
        machine = next(
            (m for m in payload["machines"] if m["machine_name"] == "KM-TU-13"), None
        )
        self.assertIsNotNone(machine)
        self.assertEqual(machine["downtime_seconds"], 360)

    @patch("core.fanuc.service.get_runtime_events")
    @patch("core.fanuc.service.get_downtime_events")
    @patch("core.fanuc.service.get_production_counts")
    @patch("core.fanuc.service.get_fanuc_machines")
    @patch("core.fanuc.service.get_shift_windows")
    @patch("core.fanuc.service.get_production_day_window")
    def test_alarm_split_across_shift_2_and_shift_3(
        self,
        mock_prod_window,
        mock_shifts,
        mock_machines,
        mock_prod_counts,
        mock_downtime,
        mock_runtime,
    ):
        """ALARM 00:50-01:10 should have 20m total downtime."""
        mock_prod_window.return_value = (
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 6, 8, 0, tzinfo=IST),
        )
        mock_machines.return_value = [
            {"machine_name": "KM-TU-13", "cell_id": "C1", "status": "Active"}
        ]
        mock_prod_counts.return_value = {}
        mock_events.return_value = {}
        mock_downtime.return_value = [
            {
                "event_key": "e1",
                "machine": "KM-TU-13",
                "value": "ALARM",
                "start": datetime(2026, 10, 6, 0, 50, tzinfo=IST),
                "end": datetime(2026, 10, 6, 1, 10, tzinfo=IST),
                "duration_seconds": 1200,
            }
        ]
        mock_runtime.return_value = []
        mock_shifts.return_value = [
            {
                "name": "Shift 2",
                "display_order": 2,
                "start": datetime(2026, 10, 5, 16, 30, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 6, 1, 0, tzinfo=IST).isoformat(),
                "duration_seconds": 30600,
            },
            {
                "name": "Shift 3",
                "display_order": 3,
                "start": datetime(2026, 10, 6, 1, 0, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 6, 8, 0, tzinfo=IST).isoformat(),
                "duration_seconds": 25200,
            },
        ]

        payload = build_dashboard_payload(plant_code="041")
        machine = next(
            (m for m in payload["machines"] if m["machine_name"] == "KM-TU-13"), None
        )
        self.assertIsNotNone(machine)
        self.assertEqual(machine["downtime_seconds"], 1200)


class IdleTimeTests(TestCase):
    @patch("core.fanuc.service.get_runtime_events")
    @patch("core.fanuc.service.get_downtime_events")
    @patch("core.fanuc.service.get_production_counts")
    @patch("core.fanuc.service.get_fanuc_machines")
    @patch("core.fanuc.service.get_shift_windows")
    @patch("core.fanuc.service.get_production_day_window")
    def test_idle_calculation(
        self,
        mock_prod_window,
        mock_shifts,
        mock_machines,
        mock_prod_counts,
        mock_downtime,
        mock_runtime,
    ):
        """Idle = 81000 - runtime - downtime."""
        mock_prod_window.return_value = (
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 6, 8, 0, tzinfo=IST),
        )
        mock_machines.return_value = [
            {"machine_name": "KM-TU-13", "cell_id": "C1", "status": "Active"}
        ]
        mock_prod_counts.return_value = {}
        mock_downtime.return_value = []
        mock_runtime.return_value = [
            {
                "event_key": "r1",
                "machine": "KM-TU-13",
                "value": "OPERATE",
                "start": datetime(2026, 10, 5, 8, 0, tzinfo=IST),
                "end": datetime(2026, 10, 5, 19, 0, tzinfo=IST),
                "duration_seconds": 39600,
            }
        ]
        mock_shifts.return_value = [
            {
                "name": "Shift 1",
                "display_order": 1,
                "start": datetime(2026, 10, 5, 8, 0, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 5, 16, 30, tzinfo=IST).isoformat(),
                "duration_seconds": 30600,
            },
            {
                "name": "Shift 2",
                "display_order": 2,
                "start": datetime(2026, 10, 5, 16, 30, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 6, 1, 0, tzinfo=IST).isoformat(),
                "duration_seconds": 30600,
            },
        ]

        payload = build_dashboard_payload(plant_code="041")
        machine = next(
            (m for m in payload["machines"] if m["machine_name"] == "KM-TU-13"), None
        )
        self.assertIsNotNone(machine)
        self.assertEqual(machine["runtime_seconds"], 39600)
        self.assertEqual(machine["downtime_seconds"], 0)
        self.assertEqual(machine["idle_seconds"], 81000 - 39600)

    @patch("core.fanuc.service.get_runtime_events")
    @patch("core.fanuc.service.get_downtime_events")
    @patch("core.fanuc.service.get_production_counts")
    @patch("core.fanuc.service.get_fanuc_machines")
    @patch("core.fanuc.service.get_shift_windows")
    @patch("core.fanuc.service.get_production_day_window")
    def test_idle_never_negative(
        self,
        mock_prod_window,
        mock_shifts,
        mock_machines,
        mock_prod_counts,
        mock_downtime,
        mock_runtime,
    ):
        """Idle must never be negative even with excessive runtime+downtime."""
        mock_prod_window.return_value = (
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 6, 8, 0, tzinfo=IST),
        )
        mock_machines.return_value = [
            {"machine_name": "KM-TU-13", "cell_id": "C1", "status": "Active"}
        ]
        mock_prod_counts.return_value = {}
        mock_events.return_value = {}
        mock_downtime.return_value = []
        mock_runtime.return_value = [
            {
                "event_key": "r1",
                "machine": "KM-TU-13",
                "value": "OPERATE",
                "start": datetime(2026, 10, 5, 8, 0, tzinfo=IST),
                "end": datetime(2026, 10, 6, 8, 0, tzinfo=IST),
                "duration_seconds": 86400,
            }
        ]
        mock_shifts.return_value = [
            {
                "name": "Shift 1",
                "display_order": 1,
                "start": datetime(2026, 10, 5, 8, 0, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 5, 16, 30, tzinfo=IST).isoformat(),
                "duration_seconds": 30600,
            },
        ]

        payload = build_dashboard_payload(plant_code="041")
        machine = next(
            (m for m in payload["machines"] if m["machine_name"] == "KM-TU-13"), None
        )
        self.assertIsNotNone(machine)
        self.assertGreaterEqual(machine["idle_seconds"], 0)


class TimeBalanceTests(TestCase):
    @patch("core.fanuc.service.get_runtime_events")
    @patch("core.fanuc.service.get_downtime_events")
    @patch("core.fanuc.service.get_production_counts")
    @patch("core.fanuc.service.get_fanuc_machines")
    @patch("core.fanuc.service.get_shift_windows")
    @patch("core.fanuc.service.get_production_day_window")
    def test_runtime_plus_downtime_plus_idle_equals_scheduled_working(
        self,
        mock_prod_window,
        mock_shifts,
        mock_machines,
        mock_prod_counts,
        mock_downtime,
        mock_runtime,
    ):
        """Runtime + Downtime + Idle = Scheduled Working Time (22.5 hours)."""
        mock_prod_window.return_value = (
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 6, 8, 0, tzinfo=IST),
        )
        mock_machines.return_value = [
            {"machine_name": "KM-TU-13", "cell_id": "C1", "status": "Active"}
        ]
        mock_prod_counts.return_value = {}
        mock_events.return_value = {}
        mock_downtime.return_value = []
        mock_runtime.return_value = [
            {
                "event_key": "r1",
                "machine": "KM-TU-13",
                "value": "OPERATE",
                "start": datetime(2026, 10, 5, 8, 0, tzinfo=IST),
                "end": datetime(2026, 10, 5, 19, 0, tzinfo=IST),
                "duration_seconds": 39600,
            }
        ]
        mock_shifts.return_value = [
            {
                "name": "Shift 1",
                "display_order": 1,
                "start": datetime(2026, 10, 5, 8, 0, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 5, 16, 30, tzinfo=IST).isoformat(),
                "duration_seconds": 30600,
            },
            {
                "name": "Shift 2",
                "display_order": 2,
                "start": datetime(2026, 10, 5, 16, 30, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 6, 1, 0, tzinfo=IST).isoformat(),
                "duration_seconds": 30600,
            },
        ]

        payload = build_dashboard_payload(plant_code="041")
        machine = next(
            (m for m in payload["machines"] if m["machine_name"] == "KM-TU-13"), None
        )
        self.assertIsNotNone(machine)
        total = (
            machine["runtime_seconds"]
            + machine["downtime_seconds"]
            + machine["idle_seconds"]
        )
        self.assertEqual(total, 81000)


class DuplicateEventKeyTests(TestCase):
    @patch("core.fanuc.repository._get_db")
    def test_duplicate_event_key_not_double_counted(self, mock_get_db):
        """Duplicate event_key values must not be counted twice."""
        mock_db = _FakeDb(
            "mtlink_downtime",
            [
                {
                    "event_key": "e1",
                    "machine": "KM-TU-13",
                    "value": "STOP",
                    "start": "2026-10-05T10:00:00+05:30",
                    "end": "2026-10-05T10:20:00+05:30",
                    "duration_seconds": 1200,
                },
                {
                    "event_key": "e1",
                    "machine": "KM-TU-13",
                    "value": "STOP",
                    "start": "2026-10-05T10:00:00+05:30",
                    "end": "2026-10-05T10:20:00+05:30",
                    "duration_seconds": 1200,
                },
            ],
        )
        mock_get_db.return_value = mock_db

        start = datetime(2026, 10, 5, 8, 0, tzinfo=IST)
        end = datetime(2026, 10, 6, 8, 0, tzinfo=IST)
        events = get_downtime_events("041", ["KM-TU-13"], start, end)
        self.assertEqual(len(events), 1)


class SupportedDashboardMachineTests(TestCase):
    @patch("core.fanuc.repository._get_db")
    def test_supported_categories_are_returned_only(self, mock_get_db):
        """Return FANUC, FOCAS, and MBD machines; exclude unsupported categories."""
        mock_db = _FakeDb(
            "PMS_machine_info",
            [
                {
                    "machine_name": "KM-CNC-01",
                    "machine_id": "KM-CNC-01",
                    "category": "fanuc",
                    "machine_type": "CNC",
                    "status": "Active",
                    "cell_id": "C1",
                    "enabled": True,
                },
                {
                    "machine_name": "KM-Press-01",
                    "machine_id": "KM-Press-01",
                    "category": "press",
                    "machine_type": "Press",
                    "status": "Active",
                    "cell_id": "C1",
                    "enabled": True,
                },
                {
                    "machine_name": "KM-FOCAS-01",
                    "machine_id": "KM-FOCAS-01",
                    "category": "fanuc_focas",
                    "machine_type": "CNC",
                    "status": "Active",
                    "cell_id": "C1",
                    "enabled": True,
                },
                {
                    "machine_name": "KM-MBD-01",
                    "machine_id": "KM-MBD-01",
                    "category": "mbd",
                    "machine_type": "Machining",
                    "status": "Active",
                    "cell_id": "C2",
                    "enabled": True,
                },
            ],
        )
        mock_get_db.return_value = mock_db

        from core.fanuc.repository import get_fanuc_machines

        machines = get_fanuc_machines("041")
        names = [m["machine_name"] for m in machines]
        self.assertIn("KM-CNC-01", names)
        self.assertIn("KM-FOCAS-01", names)
        self.assertIn("KM-MBD-01", names)
        self.assertNotIn("KM-Press-01", names)


class NoMachineStatusTests(TestCase):
    @patch("core.fanuc.service.get_runtime_events")
    @patch("core.fanuc.service.get_downtime_events")
    @patch("core.fanuc.service.get_latest_events")
    @patch("core.fanuc.service.get_production_counts")
    @patch("core.fanuc.service.get_fanuc_machines")
    @patch("core.fanuc.service.get_shift_windows")
    @patch("core.fanuc.service.get_production_day_window")
    def test_no_status_shows_no_data(
        self,
        mock_prod_window,
        mock_shifts,
        mock_machines,
        mock_prod_counts,
        mock_events,
        mock_downtime,
        mock_runtime,
    ):
        """Machine with no status should display NO DATA, not Running."""
        mock_prod_window.return_value = (
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 6, 8, 0, tzinfo=IST),
        )
        mock_machines.return_value = [
            {"machine_name": "KM-TU-13", "cell_id": "C1", "status": "Active"}
        ]
        mock_prod_counts.return_value = {}
        mock_events.return_value = {}
        mock_downtime.return_value = []
        mock_runtime.return_value = []
        mock_shifts.return_value = []

        payload = build_dashboard_payload(plant_code="041")
        machine = next(
            (m for m in payload["machines"] if m["machine_name"] == "KM-TU-13"), None
        )
        self.assertIsNotNone(machine)
        self.assertEqual(machine["status"], "NO DATA")
