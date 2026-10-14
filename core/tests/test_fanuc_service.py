"""Tests for FANUC service layer calculations."""

import json
from datetime import date, datetime
from unittest import TestCase
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from django.test import RequestFactory

from core.fanuc.dashboard import fanuc_api_dashboard, fanuc_api_machines
from core.fanuc.repository import (
    get_fanuc_cells_for_customer,
    get_live_machine_metrics,
    get_production_counts,
    get_production_metrics,
    get_runtime_events,
)
from core.fanuc.service import _build_hourly_buckets, build_dashboard_payload
from core.fanuc.utils.timezone import IST


class DashboardApiMethodTests(TestCase):
    def setUp(self):
        self.request_factory = RequestFactory()

    def test_dashboard_api_rejects_get_requests(self):
        request = self.request_factory.get("/fanuc/api/dashboard/")
        request.session = {"user_id": "test-user", "plant_code": "041"}

        response = fanuc_api_dashboard(request)

        self.assertEqual(response.status_code, 405)

    @patch("core.fanuc.dashboard.build_dashboard_payload")
    def test_dashboard_api_uses_customer_scope_from_session(self, payload_mock):
        payload_mock.return_value = {
            "machines": [],
            "summary": {
                "total_machines": 0,
                "runtime_seconds": 0,
                "downtime_seconds": 0,
                "idle_seconds": 0,
                "production_quantity": 0,
            },
        }
        request = self.request_factory.post(
            "/fanuc/api/dashboard/", {"cell": "BMWCELL-1"}
        )
        request.session = {
            "user_id": "test-user",
            "plant_code": "041",
            "selected_customer_name": "BMW",
        }

        response = fanuc_api_dashboard(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload_mock.call_args.kwargs["cell_filter"], "BMWCELL-1")
        self.assertEqual(payload_mock.call_args.kwargs["customer_filter"], "BMW")

    @patch("core.fanuc.dashboard.get_fanuc_machines")
    @patch("core.fanuc.dashboard.get_all_cells")
    def test_machine_options_are_filtered_by_posted_cell(
        self, get_all_cells_mock, get_machines_mock
    ):
        get_all_cells_mock.return_value = ["C1", "C2"]
        get_machines_mock.return_value = [{"machine_name": "KM-TU-13", "cell_id": "C1"}]
        request = self.request_factory.post("/fanuc/api/machines/", {"cell": "C1"})
        request.session = {
            "user_id": "test-user",
            "plant_code": "041",
            "selected_customer_name": "BMW",
        }

        response = fanuc_api_machines(request)

        self.assertEqual(response.status_code, 200)
        get_all_cells_mock.assert_called_once_with("041", customer_filter="BMW")
        get_machines_mock.assert_called_once_with(
            "041", cell_filter="C1", customer_filter="BMW"
        )
        self.assertEqual(
            json.loads(response.content)["machines"], get_machines_mock.return_value
        )


class CustomerCellScopeTests(TestCase):
    @patch("core.fanuc.repository._get_db")
    def test_customer_matches_cell_name_and_derived_project_cell_ids(self, mock_get_db):
        db = MagicMock()
        db.__getitem__.return_value.find.return_value = [
            {"cell_id": "BMWCELL-1", "cell_name": "Line A"},
            {"cell_id": "BMWCELL-2", "cell_name": "Line B"},
            {"cell_id": "TOYOTA-1", "cell_name": "BMW"},
        ]
        mock_get_db.return_value = db

        cells = get_fanuc_cells_for_customer("041", "BMW")

        self.assertEqual(cells, ["BMWCELL-1", "BMWCELL-2", "TOYOTA-1"])


class ProductionRecordCountTests(TestCase):
    @patch("core.fanuc.repository._get_db")
    def test_each_positive_mtlink_record_counts_as_one(self, mock_get_db):
        collection = MagicMock()
        collection.find.return_value = [
            {
                "machine": "KM-TU-13",
                "source": "PartCounter",
                "value": 1,
                "start": "2026-10-05T08:05:00+05:30",
            },
            {
                "machine": "KM-TU-13",
                "source": "PartCounter",
                "value": 7,
                "start": "2026-10-05T08:10:00+05:30",
            },
            {
                "machine": "KM-TU-13",
                "source": "PartCounter",
                "value": "2",
                "start": "2026-10-05T08:15:00+05:30",
            },
            {
                "machine": "KM-TU-13",
                "source": "PartCounter",
                "value": 0,
                "start": "2026-10-05T08:20:00+05:30",
            },
            {
                "machine": "KM-TU-13",
                "source": "PartCounter",
                "value": 1,
                "start": "2026-10-05T07:55:00+05:30",
            },
        ]
        db = MagicMock()
        db.__getitem__.return_value = collection
        mock_get_db.return_value = db

        counts = get_production_counts(
            "041",
            ["KM-TU-13"],
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 6, 7, 0, tzinfo=IST),
        )

        self.assertEqual(counts, {"KM-TU-13": 3})


class RuntimeCycleTests(TestCase):
    @patch("core.fanuc.repository._get_db")
    def test_runtime_sums_deduplicated_mtlink_cycle_durations(self, mock_get_db):
        first = {
            "machine": "KM-TU-13",
            "source": "PartCounter",
            "value": 1,
            "start": "2026-10-05T08:00:00+05:30",
            "end": "2026-10-05T08:10:00+05:30",
        }
        duplicate = {**first, "source": "PartsNum_path1"}
        second = {
            "machine": "KM-TU-13",
            "source": "PartCounter",
            "value": 1,
            "start": "2026-10-05T08:10:00+05:30",
            "end": "2026-10-05T08:12:00+05:30",
        }
        collection = MagicMock()
        collection.find.return_value.sort.return_value = [first, duplicate, second]
        db = MagicMock()
        db.__getitem__.return_value = collection
        mock_get_db.return_value = db

        events = get_runtime_events(
            "041",
            ["KM-TU-13"],
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 5, 9, 0, tzinfo=IST),
        )

        self.assertEqual(sum(event["duration_seconds"] for event in events), 720)
        self.assertEqual(len(events), 2)


class ProductionMetricsQueryTests(TestCase):
    @patch("core.fanuc.repository._get_db")
    def test_runtime_counts_and_hourly_counts_use_one_collection_read(
        self, mock_get_db
    ):
        start = datetime(2026, 10, 5, 8, 0, tzinfo=IST)
        end = datetime(2026, 10, 5, 10, 0, tzinfo=IST)
        first = {
            "machine": "KM-TU-13",
            "source": "PartCounter",
            "value": 1,
            "start": "2026-10-05T08:00:00+05:30",
            "end": "2026-10-05T08:10:00+05:30",
        }
        duplicate = {**first, "source": "PartsNum_path1"}
        second = {
            "machine": "KM-TU-13",
            "source": "PartCounter",
            "value": 1,
            "start": "2026-10-05T08:10:00+05:30",
            "end": "2026-10-05T08:12:00+05:30",
        }
        collection = MagicMock()
        collection.find.return_value.sort.return_value = [first, duplicate, second]
        db = MagicMock()
        db.__getitem__.return_value = collection
        mock_get_db.return_value = db

        runtime, counts, hourly, shift_counts = get_production_metrics(
            "041",
            ["KM-TU-13"],
            start,
            end,
            [(start, start.replace(hour=9)), (start.replace(hour=9), end)],
            [
                ("Shift 1", start, start.replace(hour=9)),
                ("Shift 2", start.replace(hour=9), end),
            ],
        )

        self.assertEqual(sum(event["duration_seconds"] for event in runtime), 720)
        self.assertEqual(counts, {"KM-TU-13": 2})
        self.assertEqual(hourly, [2, 0])
        self.assertEqual(shift_counts, {"Shift 1": 2, "Shift 2": 0})
        self.assertEqual(sum(hourly), sum(counts.values()))
        self.assertEqual(sum(shift_counts.values()), sum(counts.values()))
        self.assertEqual(collection.find.call_count, 1)

    def test_hourly_buckets_clip_to_full_day_boundaries(self):
        start = datetime(2026, 10, 5, 8, 15, tzinfo=IST)
        end = datetime(2026, 10, 6, 8, 15, tzinfo=IST)

        buckets = _build_hourly_buckets(start, end)

        self.assertEqual(buckets[0], (start, datetime(2026, 10, 5, 9, 0, tzinfo=IST)))
        self.assertEqual(buckets[-1], (datetime(2026, 10, 6, 8, 0, tzinfo=IST), end))
        self.assertEqual(
            sum(
                (bucket_end - bucket_start).total_seconds()
                for bucket_start, bucket_end in buckets
            ),
            24 * 60 * 60,
        )


class LiveCategoryMetricsTests(TestCase):
    @patch("core.fanuc.repository._get_db")
    def test_focas_counts_each_machine_data_cycle_and_sums_runtime(self, get_db):
        start = datetime(2026, 10, 8, 15, 0, tzinfo=IST)
        end = datetime(2026, 10, 8, 16, 0, tzinfo=IST)
        cycle = {
            "machine_name": "KM-TMC-38",
            "cycle_start": "2026-10-08 15:05:09",
            "cycle_stop": "2026-10-08 15:07:51",
            "machine_cycle_time": 161.97,
            "overall_run_time": 161.97,
            "machine_down_time": 0,
            "total_part_count": 84,
            "timestamp": "2026-10-08 15:07:51",
        }
        machine_data = MagicMock()
        machine_data.find.return_value = [cycle]
        db = MagicMock()
        db.__getitem__.return_value = machine_data
        get_db.return_value = db

        metrics = get_live_machine_metrics(
            "041",
            [{"machine_name": "KM-TMC-38", "category": "fanuc_focas"}],
            start,
            end,
            [("Shift 1", start, end)],
        )

        self.assertEqual(metrics["KM-TMC-38"]["parts"], 1)
        self.assertEqual(metrics["KM-TMC-38"]["runtime_seconds"], 162)
        self.assertEqual(metrics["KM-TMC-38"]["downtime_seconds"], 0)
        self.assertEqual(metrics["KM-TMC-38"]["runtime_by_shift"]["Shift 1"], 162)

    @patch("core.fanuc.repository._get_db")
    def test_mbd_uses_cycle_stop_and_tag_counter_deltas(self, get_db):
        start = datetime(2026, 10, 8, 8, 0, tzinfo=IST)
        end = datetime(2026, 10, 8, 16, 0, tzinfo=IST)
        docs = [
            {
                "source": "KM-BN-01",
                "tag": "OVER ALL RUN TIME",
                "timestamp": "2026-10-08 07:30:00",
                "value": 1_000_000,
            },
            {
                "source": "KM-BN-01",
                "tag": "OVER ALL RUN TIME",
                "timestamp": "2026-10-08 10:00:00",
                "value": 1_600_000,
            },
            {
                "source": "KM-BN-01",
                "tag": "MACHINE DOWN TIME STATION 1",
                "timestamp": "2026-10-08 07:30:00",
                "value": 0,
            },
            {
                "source": "KM-BN-01",
                "tag": "MACHINE DOWN TIME STATION 1",
                "timestamp": "2026-10-08 10:00:00",
                "value": 120_000,
            },
            {
                "source": "KM-BN-01",
                "tag": "CYCLE STOP STATION 3",
                "timestamp": "2026-10-08 09:59:00",
                "value": False,
            },
            {
                "source": "KM-BN-01",
                "tag": "CYCLE STOP STATION 3",
                "timestamp": "2026-10-08 10:00:00",
                "value": True,
            },
        ]
        mbd = MagicMock()
        mbd.find.return_value.sort.return_value = docs
        db = MagicMock()
        db.__getitem__.return_value = mbd
        get_db.return_value = db

        metrics = get_live_machine_metrics(
            "041",
            [{"machine_name": "KM-BN-01", "category": "mbd"}],
            start,
            end,
            [("Shift 1", start, end)],
        )

        self.assertEqual(metrics["KM-BN-01"]["parts"], 1)
        self.assertEqual(metrics["KM-BN-01"]["runtime_seconds"], 600)
        self.assertEqual(metrics["KM-BN-01"]["downtime_seconds"], 120)
        self.assertEqual(metrics["KM-BN-01"]["runtime_by_shift"]["Shift 1"], 600)


class ProductionDayClipTests(TestCase):
    @patch("core.fanuc.service.get_production_metrics")
    @patch("core.fanuc.service.get_downtime_events")
    @patch("core.fanuc.service.get_fanuc_machines")
    @patch("core.fanuc.service.get_shift_windows")
    @patch("core.fanuc.service.get_production_day_window")
    def test_operate_before_production_day_clipped(
        self,
        mock_prod_window,
        mock_shifts,
        mock_machines,
        mock_downtime,
        mock_prod_metrics,
    ):
        """OPERATE 07:55-08:05 for 2026-10-05: only 08:00-08:05 belongs to production day."""
        mock_prod_window.return_value = (
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 6, 8, 0, tzinfo=IST),
        )
        mock_machines.return_value = [
            {"machine_name": "KM-TU-13", "cell_id": "C1", "status": "Active"}
        ]
        mock_downtime.return_value = []
        mock_prod_metrics.return_value = (
            [
                {
                    "event_key": "r1",
                    "machine": "KM-TU-13",
                    "value": "OPERATE",
                    "start": datetime(2026, 10, 5, 7, 55, tzinfo=IST),
                    "end": datetime(2026, 10, 5, 8, 5, tzinfo=IST),
                    "duration_seconds": 600,
                }
            ],
            {},
            [],
            {},
        )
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
        self.assertEqual(machine["runtime_seconds"], 300)


class ProductionCalculationTests(TestCase):
    @patch("core.fanuc.service.get_production_metrics")
    @patch("core.fanuc.service.get_downtime_events")
    @patch("core.fanuc.service.get_fanuc_machines")
    @patch("core.fanuc.service.get_shift_windows")
    @patch("core.fanuc.service.get_production_day_window")
    def test_production_counts_returned(
        self,
        mock_prod_window,
        mock_shifts,
        mock_machines,
        mock_downtime,
        mock_prod_metrics,
    ):
        """Production counts should be returned per machine."""
        mock_prod_window.return_value = (
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 6, 8, 0, tzinfo=IST),
        )
        mock_machines.return_value = [
            {"machine_name": "KM-TU-13", "cell_id": "C1", "status": "Active"}
        ]
        mock_downtime.return_value = []
        mock_prod_metrics.return_value = ([], {"KM-TU-13": 50}, [], {})
        mock_shifts.return_value = []

        payload = build_dashboard_payload(plant_code="041")
        machine = next(
            (m for m in payload["machines"] if m["machine_name"] == "KM-TU-13"), None
        )
        self.assertIsNotNone(machine)
        self.assertEqual(machine["parts"], 50)
        self.assertEqual(payload["summary"]["production_quantity"], 50)


class SummaryFieldsTests(TestCase):
    @patch("core.fanuc.service.get_production_metrics")
    @patch("core.fanuc.service.get_downtime_events")
    @patch("core.fanuc.service.get_fanuc_machines")
    @patch("core.fanuc.service.get_shift_windows")
    @patch("core.fanuc.service.get_production_day_window")
    def test_summary_contains_all_fields(
        self,
        mock_prod_window,
        mock_shifts,
        mock_machines,
        mock_downtime,
        mock_prod_metrics,
    ):
        """Summary must contain all required fields."""
        mock_prod_window.return_value = (
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 6, 8, 0, tzinfo=IST),
        )
        mock_machines.return_value = [
            {"machine_name": "KM-TU-13", "cell_id": "C1", "status": "Active"}
        ]
        mock_downtime.return_value = []
        mock_prod_metrics.return_value = ([], {}, [], {})
        mock_shifts.return_value = []

        payload = build_dashboard_payload(plant_code="041")
        summary = payload["summary"]

        required = [
            "total_machines",
            "scheduled_working_seconds",
            "planned_break_seconds",
            "runtime_seconds",
            "downtime_seconds",
            "idle_seconds",
            "production_quantity",
            "running_machines",
        ]
        for key in required:
            self.assertIn(key, summary)


class MachineFilterTests(TestCase):
    def test_machine_filter_keeps_full_dashboard_payload(self):
        """Filtering a machine retains all dashboard aggregates and shape."""
        with (
            patch(
                "core.fanuc.service.get_fanuc_machines",
                return_value=[
                    {"machine_name": "KM-TU-13", "cell_id": "C1"},
                    {"machine_name": "KM-TU-16", "cell_id": "C1"},
                ],
            ),
            patch(
                "core.fanuc.service.get_production_day_window",
                return_value=(
                    datetime(2026, 10, 5, 8, 0, tzinfo=IST),
                    datetime(2026, 10, 6, 8, 0, tzinfo=IST),
                ),
            ),
            patch("core.fanuc.service.get_shift_windows", return_value=[]),
            patch("core.fanuc.service.get_downtime_events", return_value=[]),
            patch(
                "core.fanuc.service.get_production_metrics",
                return_value=([], {}, [], {}),
            ),
        ):
            payload = build_dashboard_payload(
                plant_code="041",
                reference_dt=datetime(2026, 10, 5, 9, 0, tzinfo=IST),
                machine_filter="KM-TU-16",
            )

        self.assertEqual(
            [machine["machine_name"] for machine in payload["machines"]],
            ["KM-TU-16"],
        )
        self.assertEqual(payload["summary"]["total_machines"], 1)
        self.assertIn("summary", payload)
        self.assertIn("hourly_production", payload)
        self.assertIn("shift_summary", payload)
        self.assertIn("downtime_by_reason", payload)


class ShiftWindowPayloadTests(TestCase):
    def test_payload_uses_first_shift_start_through_last_shift_end(self):
        start = datetime(2026, 10, 5, 8, 0, tzinfo=IST)
        shift_windows = [
            {
                "name": "Shift 1",
                "display_order": 1,
                "start": start.isoformat(),
                "end": datetime(2026, 10, 5, 16, 0, tzinfo=IST).isoformat(),
            },
            {
                "name": "Shift 2",
                "display_order": 2,
                "start": datetime(2026, 10, 5, 16, 0, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 6, 0, 0, tzinfo=IST).isoformat(),
            },
            {
                "name": "Shift 3",
                "display_order": 3,
                "start": datetime(2026, 10, 6, 0, 0, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 6, 8, 0, tzinfo=IST).isoformat(),
            },
        ]
        with (
            patch(
                "core.fanuc.service.get_fanuc_machines",
                return_value=[{"machine_name": "KM-TU-13", "cell_id": "C1"}],
            ),
            patch(
                "core.fanuc.service.get_production_day_window",
                return_value=(start, datetime(2026, 10, 6, 8, 0, tzinfo=IST)),
            ),
            patch("core.fanuc.service.get_shift_windows", return_value=shift_windows),
            patch("core.fanuc.service.get_downtime_events", return_value=[]),
            patch(
                "core.fanuc.service.get_production_metrics",
                return_value=([], {}, [], {}),
            ) as counts,
        ):
            payload = build_dashboard_payload(plant_code="041", reference_dt=start)

        self.assertEqual(counts.call_args_list[0].args[2], start)
        self.assertEqual(
            counts.call_args_list[0].args[3],
            datetime(2026, 10, 6, 8, 0, tzinfo=IST),
        )
        self.assertEqual(payload["summary"]["scheduled_working_seconds"], 86400)
        self.assertEqual(payload["machines"][0]["scheduled_working_seconds"], 86400)


class CurrentShiftIdleTests(TestCase):
    @patch("core.fanuc.service.get_ist_now")
    @patch("core.fanuc.service.get_production_day_window")
    @patch("core.fanuc.service.get_shift_windows")
    @patch("core.fanuc.service.get_downtime_events")
    @patch("core.fanuc.service.get_production_metrics")
    @patch("core.fanuc.service.get_fanuc_machines")
    def test_idle_uses_elapsed_time_from_shift_start_to_now(
        self,
        machines,
        production_metrics,
        downtime_events,
        shifts,
        production_window,
        now,
    ):
        start = datetime(2026, 10, 6, 8, 0, tzinfo=IST)
        current = datetime(2026, 10, 6, 10, 21, tzinfo=IST)
        finish = datetime(2026, 10, 7, 8, 0, tzinfo=IST)
        machines.return_value = [{"machine_name": "KM-TU-13", "cell_id": "C1"}]
        production_metrics.return_value = (
            [
                {
                    "machine": "KM-TU-13",
                    "start": start,
                    "end": datetime(2026, 10, 6, 9, 0, tzinfo=IST),
                    "duration_seconds": 3600,
                }
            ],
            {"KM-TU-13": 3},
            [],
            {"Shift 1": 3, "Shift 2": 0, "Shift 3": 0},
        )
        downtime_events.return_value = [
            {
                "machine": "KM-TU-13",
                "value": "STOP",
                "start": datetime(2026, 10, 6, 9, 0, tzinfo=IST),
                "end": datetime(2026, 10, 6, 9, 10, tzinfo=IST),
                "duration_seconds": 600,
            }
        ]
        shifts.return_value = [
            {
                "name": "Shift 1",
                "display_order": 1,
                "start": start.isoformat(),
                "end": datetime(2026, 10, 6, 16, 30, tzinfo=IST).isoformat(),
            },
            {
                "name": "Shift 2",
                "display_order": 2,
                "start": datetime(2026, 10, 6, 16, 30, tzinfo=IST).isoformat(),
                "end": datetime(2026, 10, 7, 1, 0, tzinfo=IST).isoformat(),
            },
            {
                "name": "Shift 3",
                "display_order": 3,
                "start": datetime(2026, 10, 7, 1, 0, tzinfo=IST).isoformat(),
                "end": finish.isoformat(),
            },
        ]
        production_window.return_value = (start, finish)
        now.return_value = current

        payload = build_dashboard_payload(
            plant_code="041",
            reference_dt=start,
        )

        machine = payload["machines"][0]
        self.assertEqual(production_metrics.call_args.args[2], start)
        self.assertEqual(production_metrics.call_args.args[3], current)
        self.assertEqual(
            production_metrics.call_args.args[5],
            [("Shift 1", start, current)],
        )
        self.assertEqual(
            production_metrics.call_args.kwargs["runtime_end_ist"], current
        )
        self.assertEqual(
            [shift["name"] for shift in payload["shift_production"]],
            ["Shift 1"],
        )
        self.assertEqual(machine["scheduled_working_seconds"], 8460)
        self.assertEqual(machine["runtime_seconds"], 3600)
        self.assertEqual(machine["downtime_seconds"], 600)
        self.assertEqual(machine["idle_seconds"], 4260)
        self.assertEqual(payload["summary"]["idle_seconds"], 4260)


class ScheduledWorkingTimeTests(TestCase):
    @patch("core.fanuc.service.get_production_metrics")
    @patch("core.fanuc.service.get_downtime_events")
    @patch("core.fanuc.service.get_fanuc_machines")
    @patch("core.fanuc.service.get_shift_windows")
    @patch("core.fanuc.service.get_production_day_window")
    def test_scheduled_working_time_is_full_shift_window(
        self,
        mock_prod_window,
        mock_shifts,
        mock_machines,
        mock_downtime,
        mock_prod_metrics,
    ):
        """Scheduled working time includes the full configured time window."""
        mock_prod_window.return_value = (
            datetime(2026, 10, 5, 8, 0, tzinfo=IST),
            datetime(2026, 10, 6, 8, 0, tzinfo=IST),
        )
        mock_machines.return_value = [
            {"machine_name": "KM-TU-13", "cell_id": "C1", "status": "Active"}
        ]
        mock_downtime.return_value = []
        mock_prod_metrics.return_value = ([], {}, [], {})
        mock_shifts.return_value = []

        payload = build_dashboard_payload(plant_code="041")
        self.assertEqual(payload["summary"]["scheduled_working_seconds"], 86400)
        self.assertEqual(payload["summary"]["planned_break_seconds"], 0)
