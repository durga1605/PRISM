"""Tests for PLC snapshot dashboard data and refresh endpoints."""

from unittest.mock import MagicMock, patch

from django.conf import settings
from django.template.loader import render_to_string
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from core.views.line_monitoring import _plc_snapshot_dashboard_payload


class PlcSnapshotDashboardTests(SimpleTestCase):
    """Cover single-machine metrics, filters, CSP, and API responses."""

    def setUp(self):
        """Create machine snapshots with duplicates and completed-cycle data."""
        self.snapshots = [
            {
                "timestamp_ist": "2026-11-16T23:59:00+05:30",
                "machines": {
                    "cnc_56": {
                        "machine_name": "CNC_56",
                        "production_count": 4,
                        "run_time_seconds": 50000,
                        "idle_time_seconds": 50000,
                    }
                },
            },
            {
                "timestamp_ist": "2026-11-17T08:02:00+05:30",
                "source": "Siemens_S7",
                "plc_ip": "10.100.6.50",
                "machines": {
                    "cnc_56": {
                        "machine_name": "CNC_56",
                        "production_count": 7,
                        "run_time_seconds": 200.5,
                        "idle_time_seconds": 800.25,
                        "cycle_time_seconds": 100,
                        "cycle_start_time_ist": "2026-11-17T08:00:00+05:30",
                        "cycle_stop_time_ist": "2026-11-17T08:01:00+05:30",
                        "cnc_busy": True,
                    },
                    "cnc_64": {
                        "machine_name": "CNC_64",
                        "production_count": 2,
                        "run_time_seconds": 100,
                        "idle_time_seconds": 900,
                        "cycle_time_seconds": 6,
                    },
                },
            },
            {
                "timestamp_ist": "2026-11-17T08:10:00+05:30",
                "machines": {
                    "cnc_56": {
                        "machine_name": "cnc_56",
                        "production_count": 7,
                        "cycle_time_seconds": 100,
                        "cycle_stop_time_ist": "2026-11-17T08:01:00+05:30",
                    },
                    "cnc_64": {
                        "machine_name": "CNC_64",
                        "production_count": 2,
                        "cycle_time_seconds": 6,
                    },
                },
            },
            {
                "timestamp_ist": "2026-11-17T09:01:00+05:30",
                "source": "Siemens_S7",
                "plc_ip": "10.100.6.50",
                "machines": {
                    "cnc_56": {
                        "machine_name": "CNC_56",
                        "production_count": 8,
                        "run_time_seconds": 250.5,
                        "idle_time_seconds": 850.25,
                        "cycle_time_seconds": 102,
                        "cycle_stop_time_ist": "2026-11-17T09:00:00+05:30",
                        "cnc_busy": False,
                        "cnc_stop": True,
                        "cnc_error": False,
                        "cnc_job_complete": True,
                        "alarm_count": 1,
                    },
                    "cnc_64": {
                        "machine_name": "CNC_64",
                        "production_count": 2,
                        "run_time_seconds": 100,
                        "idle_time_seconds": 900,
                        "cycle_time_seconds": 6,
                    },
                },
            },
            {
                "timestamp_ist": "2026-11-17T09:10:00+05:30",
                "source": "Siemens_S7",
                "plc_ip": "10.100.6.50",
                "machines": {
                    "cnc_56": {
                        "machine_name": "CNC_56",
                        "production_count": 9,
                        "run_time_seconds": 258.73,
                        "idle_time_seconds": 915.226,
                        "cycle_time_seconds": 102.172,
                        "cobot_cycle_time_per_part": 31.5,
                        "cycle_stop_time_ist": "2026-11-17T09:09:00+05:30",
                        "cycle_start_time_ist": "2026-11-17T09:07:18+05:30",
                        "current_cycle_start_time_ist": "2026-11-17T09:10:00+05:30",
                        "cnc_busy": False,
                        "cnc_stop": False,
                        "cnc_error": True,
                        "cnc_job_complete": True,
                        "alarm_count": 2,
                    },
                    "cnc_64": {
                        "machine_name": "CNC_64",
                        "production_count": 2,
                        "run_time_seconds": 113.672,
                        "idle_time_seconds": 1061.919,
                        "cycle_time_seconds": 6.036,
                        "cobot_cycle_time_per_part": 29.75,
                        "cnc_busy": False,
                        "cnc_stop": False,
                        "cnc_error": False,
                        "cnc_job_complete": False,
                    },
                },
            },
        ]

    def _set_session(self, **values):
        """Set authenticated plant context in Django test client's session."""
        session = self.client.session
        session.update(values)
        session.save()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key

    def _mock_collection(self, get_database):
        """Return mock database with snapshots and configured three-shift day."""
        snapshot_collection = MagicMock()
        snapshot_collection.find.return_value = self.snapshots
        shift_collection = MagicMock()
        shifts = [
            {
                "name": "Shift 1",
                "start_time": "08:00",
                "end_time": "16:30",
                "shift_type": "Working Shift",
                "display_order": 1,
                "is_active": True,
            },
            {
                "name": "Shift 2",
                "start_time": "16:30",
                "end_time": "01:00",
                "shift_type": "Working Shift",
                "display_order": 2,
                "is_active": True,
            },
            {
                "name": "Shift 3",
                "start_time": "01:00",
                "end_time": "08:00",
                "shift_type": "Working Shift",
                "display_order": 3,
                "is_active": True,
            },
        ]
        shift_cursor = MagicMock()
        shift_cursor.sort.return_value = shift_cursor
        shift_cursor.__iter__.return_value = iter(shifts)
        shift_collection.find.return_value = shift_cursor
        database = MagicMock()
        database.__getitem__.side_effect = lambda name: {
            "plc_tag_snapshots": snapshot_collection,
            "PMS_shift_config": shift_collection,
        }[name]
        get_database.return_value = database
        return snapshot_collection

    def test_default_dashboard_aggregates_latest_counts_for_all_machines(self):
        """Sum each machine's latest stored count without duplicating snapshots."""
        payload = _plc_snapshot_dashboard_payload(self.snapshots, "2026-11-17")

        self.assertEqual(payload["machine_options"], ["CNC_56", "CNC_64"])
        self.assertEqual(payload["selected_machine"], "__all__")
        self.assertEqual(payload["total_production"], 11)
        self.assertEqual(payload["machine"]["production_count"], 11)
        self.assertAlmostEqual(payload["total_runtime"], 372.402)
        self.assertAlmostEqual(payload["total_idle"], 1977.145)
        self.assertEqual(payload["average_cycle_time"], 46.89)
        self.assertEqual(payload["machine"]["status"], "Alarm")
        self.assertTrue(payload["machine"]["cnc_error"])
        self.assertFalse(payload["machine"]["cnc_job_complete"])
        self.assertEqual(
            payload["machine"]["cobot_cycle_times"],
            [
                {"machine_name": "CNC_56", "cycle_time_per_part": 31.5},
                {"machine_name": "CNC_64", "cycle_time_per_part": 29.75},
            ],
        )
        self.assertEqual(payload["hourly_counts"][8], 9)
        self.assertEqual(payload["hourly_counts"][9], 2)
        self.assertEqual(len(payload["cycle_trend"]), 7)

    def test_machine_filter_is_case_insensitive_and_returns_single_machine(self):
        """Resolve machine filter without case-sensitive name mismatch."""
        payload = _plc_snapshot_dashboard_payload(
            self.snapshots,
            "2026-11-17",
            selected_machine="cnc_64",
        )

        self.assertEqual(payload["selected_machine"], "CNC_64")
        self.assertEqual(payload["total_production"], 2)
        self.assertEqual(payload["total_runtime"], 113.672)
        self.assertEqual(
            payload["machine"]["cobot_cycle_times"],
            [{"machine_name": "CNC_64", "cycle_time_per_part": 29.75}],
        )
        self.assertEqual(payload["hourly_counts"][8], 2)
        self.assertEqual(payload["hourly_counts"][9], 0)

    def test_timestamp_field_fallback_and_date_filter(self):
        """Fall back to timestamp when timestamp_ist is invalid and filter by date."""
        payload = _plc_snapshot_dashboard_payload(
            [
                {
                    "timestamp_ist": "bad-date",
                    "timestamp": "2026-11-17T10:00:00+05:30",
                    "machines": {
                        "cnc_56": {"machine_name": "CNC_56", "production_count": 7}
                    },
                },
                {
                    "timestamp_ist": "2026-11-18T00:01:00+05:30",
                    "machines": {
                        "cnc_56": {"machine_name": "CNC_56", "production_count": 99}
                    },
                },
            ],
            "2026-11-17",
        )

        self.assertEqual(payload["total_production"], 7)
        self.assertEqual(payload["last_update"], "17-Nov-2026 10:00:00")

    def test_latest_mongo_counter_value_is_not_counted_as_unique_samples(self):
        """Keep stored count of seven instead of counting one distinct sample."""
        payload = _plc_snapshot_dashboard_payload(
            [
                {
                    "timestamp_ist": "2026-11-17T10:00:00+05:30",
                    "machines": {
                        "cnc_56": {"machine_name": "CNC_56", "production_count": 7}
                    },
                }
            ],
            "2026-11-17",
        )

        self.assertEqual(payload["total_production"], 7)

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            }
        }
    )
    @patch("core.views.line_monitoring.get_db_connection_machine")
    def test_dashboard_has_single_machine_ui_and_no_inline_code(self, get_database):
        """Render one selected machine with CSP-safe local assets."""
        self._set_session(user_id="test-user", plant_code="003")
        self._mock_collection(get_database)

        response = self.client.get(
            reverse("plc_snapshot_dashboard"),
            {"machine": "CNC_56", "date": "2026-11-17"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="plcMachine"')
        self.assertContains(response, 'class="plc-health-card ', count=4)
        self.assertContains(response, 'class="plc-kpi ', count=4)
        self.assertContains(response, 'id="plcCobotKpiTime"')
        self.assertContains(response, "Cobot cycle / part")
        self.assertNotContains(response, "Average cycle time")
        self.assertContains(response, "CNC_56: 31.50 sec")
        self.assertNotContains(response, "CNC_64: 29.75 sec")
        self.assertContains(response, 'id="plcRuntimeChart"')
        self.assertContains(response, 'id="plcCycleChart"')
        self.assertContains(response, 'id="plcCurrentCycleStart"')
        self.assertContains(response, "CNC_56")
        self.assertNotContains(response, "CNC_64</h2>")
        self.assertNotRegex(response.content.decode(), r"\sstyle\s*=")
        self.assertNotRegex(response.content.decode(), r"<script(?![^>]*\bsrc=)[^>]*>")
        self.assertIn("style-src 'self'", response["Content-Security-Policy"])
        self.assertIn(
            "internal/js/LineMonitoring/plc_snapshot_dashboard.js",
            response.content.decode(),
        )

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            }
        }
    )
    @patch("core.views.line_monitoring.get_db_connection_machine")
    def test_dashboard_defaults_to_combined_machine_data(self, get_database):
        """Select all-machines view by default and show combined production."""
        self._set_session(user_id="test-user", plant_code="003")
        self._mock_collection(get_database)

        response = self.client.get(
            reverse("plc_snapshot_dashboard"),
            {"date": "2026-11-17"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            '<option value="__all__" selected>All CNC Machines</option>',
        )
        self.assertContains(response, '<strong id="plcProductionCount">11</strong>')
        self.assertContains(response, "CNC_56: 31.50 sec")
        self.assertContains(response, "CNC_64: 29.75 sec")

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            }
        }
    )
    @patch("core.views.line_monitoring.get_db_connection_machine")
    def test_api_returns_filtered_payload_and_fresh_update_time(self, get_database):
        """Return selected machine's current data from read-only JSON endpoint."""
        self._set_session(user_id="test-user", plant_code="003")
        collection = self._mock_collection(get_database)

        response = self.client.get(
            reverse("plc_snapshot_dashboard_api"),
            {"machine": "CNC_64", "date": "2026-11-17"},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["dashboard"]["total_production"], 2)
        self.assertEqual(data["dashboard"]["selected_machine"], "CNC_64")
        self.assertTrue(data["dashboard"]["refreshed_at"])
        self.assertEqual(response["Cache-Control"], "no-store")
        query = collection.find.call_args.args[0]
        self.assertEqual(
            query["$or"][0]["timestamp_ist"]["$gte"],
            "2026-11-17T08:00:00",
        )
        self.assertEqual(
            query["$or"][0]["timestamp_ist"]["$lt"],
            "2026-11-18T08:00:00",
        )

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            }
        }
    )
    @patch("core.views.line_monitoring.get_db_connection_machine")
    def test_api_hourly_chart_uses_configured_selected_shift(self, get_database):
        """Bucket hourly deltas by configured Shift 1 start and filter selection."""
        self._set_session(user_id="test-user", plant_code="003")
        collection = self._mock_collection(get_database)

        response = self.client.get(
            reverse("plc_snapshot_dashboard_api"),
            {"machine": "__all__", "date": "2026-11-17", "shift": "1"},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 200)
        dashboard = response.json()["dashboard"]
        self.assertEqual(dashboard["selected_shift"], "1")
        self.assertEqual(dashboard["hourly_labels"][0], "08:00")
        self.assertEqual(dashboard["hourly_labels"][-1], "16:00")
        self.assertEqual(dashboard["hourly_counts"][0], 9)
        self.assertEqual(dashboard["hourly_counts"][1], 2)
        self.assertEqual(dashboard["total_production"], 11)
        self.assertEqual(
            collection.find.call_args.args[0]["$or"][0]["timestamp_ist"]["$lt"],
            "2026-11-18T08:00:00",
        )

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            }
        }
    )
    @patch("core.views.line_monitoring.get_db_connection_machine")
    def test_api_shift_three_uses_next_morning_boundary(self, get_database):
        """Use configured overnight Shift 3 hours ending at business-day boundary."""
        self._set_session(user_id="test-user", plant_code="003")
        self._mock_collection(get_database)

        response = self.client.get(
            reverse("plc_snapshot_dashboard_api"),
            {"machine": "__all__", "date": "2026-11-17", "shift": "3"},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 200)
        dashboard = response.json()["dashboard"]
        self.assertEqual(dashboard["hourly_labels"][0], "01:00")
        self.assertEqual(dashboard["hourly_labels"][-1], "07:00")
        self.assertEqual(sum(dashboard["hourly_counts"]), 0)

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            }
        }
    )
    def test_api_rejects_bad_date(self):
        """Reject dates outside the API's ISO business-date format."""
        self._set_session(user_id="test-user", plant_code="003")

        response = self.client.get(
            reverse("plc_snapshot_dashboard_api"),
            {"date": "17-11-2026"},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()["success"])

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            }
        }
    )
    @patch(
        "core.views.line_monitoring.get_db_connection_machine",
        side_effect=RuntimeError("test database failure"),
    )
    def test_api_reports_database_failure_as_service_unavailable(self, _get_database):
        """Return a clear 503 response when the database query fails."""
        self._set_session(user_id="test-user", plant_code="003")

        response = self.client.get(
            reverse("plc_snapshot_dashboard_api"),
            {"date": "2026-11-17"},
            HTTP_ACCEPT="application/json",
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertFalse(response.json()["success"])

    def test_dashboard_is_linked_in_dashboard_nav(self):
        """Expose PLC dashboard under the existing Dashboard navbar group."""
        navbar = render_to_string(
            "layouts/navbar_modules.html",
            {"nav_modules_enabled": {"dashboard": True}},
        )

        self.assertIn(reverse("plc_snapshot_dashboard"), navbar)
        self.assertIn("PLC Production Dashboard", navbar)
