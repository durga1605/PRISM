from unittest.mock import MagicMock, patch

from django.conf import settings
from django.template.loader import render_to_string
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from core.views.line_monitoring import _plc_snapshot_dashboard_payload


class PlcSnapshotDashboardPayloadTests(SimpleTestCase):
    def _set_session(self, **values):
        session = self.client.session
        session.update(values)
        session.save()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key

    def test_counts_distinct_production_readings_for_selected_machine(self):
        snapshots = [
            {
                "timestamp_ist": "2026-11-16T23:59:00+05:30",
                "machines": {"cnc_56": {"machine_name": "CNC_56", "production_count": 4}},
            },
            {
                "timestamp_ist": "2026-11-17T08:02:00+05:30",
                "machines": {"cnc_56": {"machine_name": "CNC_56", "production_count": 7}},
            },
            {
                "timestamp_ist": "2026-11-17T08:10:00+05:30",
                "machines": {"cnc_56": {"machine_name": "CNC_56", "production_count": 7}},
            },
            {
                "timestamp_ist": "2026-11-17T09:01:00+05:30",
                "source": "Siemens_S7",
                "plc_ip": "10.100.6.50",
                "machines": {
                    "cnc_56": {
                        "machine_name": "CNC_56",
                        "production_count": 8,
                        "run_time_seconds": 200.5,
                        "idle_time_seconds": 800.25,
                        "cycle_time_seconds": 102.172,
                        "alarm_count": 1,
                        "cnc_busy": True,
                    },
                    "cnc_64": {
                        "machine_name": "CNC_64",
                        "production_count": 2,
                        "run_time_seconds": 100,
                        "idle_time_seconds": 900,
                        "cycle_time_seconds": 6.036,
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
                        "run_time_seconds": 200.5,
                        "idle_time_seconds": 800.25,
                        "cycle_time_seconds": 102.172,
                        "alarm_count": 1,
                        "cnc_busy": True,
                    },
                    "cnc_64": {
                        "machine_name": "CNC_64",
                        "production_count": 2,
                        "run_time_seconds": 100,
                        "idle_time_seconds": 900,
                        "cycle_time_seconds": 6.036,
                    },
                },
            },
        ]

        payload = _plc_snapshot_dashboard_payload(snapshots, "2026-11-17")

        self.assertEqual(payload["total_production"], 3)
        self.assertEqual(payload["total_runtime"], 200.5)
        self.assertEqual(payload["total_idle"], 800.25)
        self.assertEqual(payload["total_alarms"], 1)
        self.assertEqual(payload["hourly_counts"][8]["count"], 1)
        self.assertEqual(payload["hourly_counts"][9]["count"], 2)
        self.assertEqual(payload["source"], "Siemens_S7")
        self.assertEqual(payload["plc_ip"], "10.100.6.50")
        self.assertEqual(payload["machine_options"], ["CNC_56", "CNC_64"])
        self.assertEqual(payload["selected_machine"], "CNC_56")
        self.assertEqual(len(payload["machines"]), 1)
        self.assertEqual(payload["machines"][0]["status"], "Running")
        self.assertEqual(payload["machines"][0]["idle_percent"], 80.0)

    def test_filter_selects_one_machine_case_insensitively(self):
        snapshots = [
            {
                "timestamp_ist": "2026-11-17T08:00:00+05:30",
                "machines": {
                    "cnc_56": {"machine_name": "CNC_56", "production_count": 7},
                    "cnc_64": {"machine_name": "CNC_64", "production_count": 2},
                },
            },
            {
                "timestamp_ist": "2026-11-17T08:01:00+05:30",
                "machines": {
                    "cnc_56": {"machine_name": "CNC_56", "production_count": 8},
                    "cnc_64": {"machine_name": "CNC_64", "production_count": 3},
                },
            },
        ]

        payload = _plc_snapshot_dashboard_payload(
            snapshots,
            "2026-11-17",
            selected_machine="cnc_64",
        )

        self.assertEqual(payload["selected_machine"], "CNC_64")
        self.assertEqual(payload["total_production"], 2)
        self.assertEqual([m["machine_name"] for m in payload["machines"]], ["CNC_64"])

    def test_ignores_snapshots_outside_selected_day(self):
        payload = _plc_snapshot_dashboard_payload(
            [
                {
                    "timestamp_ist": "2026-11-16T23:59:00+05:30",
                    "machines": {"cnc_56": {"production_count": 99}},
                }
            ],
            "2026-11-17",
        )

        self.assertFalse(payload["has_data"])
        self.assertEqual(payload["total_production"], 0)
        self.assertEqual(sum(hour["count"] for hour in payload["hourly_counts"]), 0)

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            }
        }
    )
    @patch("core.views.line_monitoring.get_db_connection_machine")
    def test_dashboard_uses_csp_and_no_inline_assets(self, get_database):
        self._set_session(user_id="test-user", plant_code="003")
        collection = MagicMock()
        collection.find.return_value.sort.return_value = [
            {
                "timestamp_ist": "2026-11-17T08:00:00+05:30",
                "machines": {
                    "cnc_56": {"machine_name": "CNC_56", "production_count": 7}
                },
            }
        ]
        collection.find_one.return_value = None
        database = MagicMock()
        database.__getitem__.return_value = collection
        get_database.return_value = database

        response = self.client.get(reverse("plc_snapshot_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        get_database.assert_any_call("003")
        self.assertContains(response, 'id="plcMachine"')
        self.assertContains(response, 'class="plc-hourly-svg"')
        self.assertContains(response, "CNC_56")
        policy = response.headers["Content-Security-Policy"]
        self.assertIn("script-src 'self'", policy)
        self.assertIn("style-src 'self'", policy)
        self.assertNotRegex(policy, r"unsafe-inline")
        html = response.content.decode()
        self.assertNotRegex(html, r"\sstyle\s*=")
        self.assertNotRegex(html, r"<script(?![^>]*\bsrc=)[^>]*>")
        self.assertNotIn("assets/js/core/external.min.js", html)
        self.assertNotIn("assets/js/plugins/fslightbox.js", html)
        self.assertIn("internal/js/LineMonitoring/plc_snapshot_dashboard.js", html)

    def test_dashboard_is_linked_in_dashboard_nav(self):
        navbar = render_to_string(
            "layouts/navbar_modules.html",
            {"nav_modules_enabled": {"dashboard": True}},
        )

        self.assertIn(reverse("plc_snapshot_dashboard"), navbar)
        self.assertIn("PLC Production Dashboard", navbar)
