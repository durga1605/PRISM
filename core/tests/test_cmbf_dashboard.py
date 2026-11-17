"""Tests for nested CMBF telemetry snapshots."""

from datetime import datetime, timedelta
from unittest.mock import MagicMock, Mock, patch

from django.conf import settings
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import reverse

from core.views.furnace.cmbf import (
    DEFAULT_SHIFTS,
    _dashboard_payload,
    _window_for_request,
)


class CmbfDashboardTests(SimpleTestCase):
    """CMBF dashboard data and endpoint tests."""

    def setUp(self):
        """Create sample nested telemetry document."""
        self._set_session(plant_code="003", plant_name="ANNUR PLANT")
        self.snapshot = {
            "topic": "annur/furnace/cmbf1",
            "message": {
                "server": "SQL_SERVER",
                "timestamp_ist": "2026-11-14T09:58:20.437335+05:30",
                "tables": {
                    "CP": {
                        "date": "30-Apr-26",
                        "time": "11:06",
                        "timestamp_ist": "2026-04-30T11:06:00+05:30",
                        "tags": {"COF": 333, "CPPV": 0, "CPSV": 0.5},
                    },
                    "HF1": {
                        "date": "30-Apr-26",
                        "time": "11:05",
                        "timestamp_ist": "2026-04-30T11:05:00+05:30",
                        "tags": {"Z1PV": 744, "Z1SV": 600, "HF_RPM": None},
                    },
                },
            },
        }

    def _set_session(self, **values):
        """Set signed-cookie session for test client requests."""
        session = self.client.session
        session.update(values)
        session.save()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key

    def test_payload_unwraps_nested_tables_and_keeps_null_values(self):
        """Preserve tag values while unwrapping nested tables."""
        result = _dashboard_payload([self.snapshot])

        self.assertEqual(result["topic"], "annur/furnace/cmbf1")
        self.assertEqual(result["server"], "SQL_SERVER")
        self.assertEqual(result["sections"]["CP"]["tags"]["COF"], 333)
        self.assertIsNone(result["sections"]["HF1"]["tags"]["HF_RPM"])
        self.assertEqual(
            result["trends"]["HF1.Z1PV"][0]["value"],
            744.0,
        )
        self.assertEqual(
            result["trends"]["HF1.Z1PV"][0]["timestamp"],
            "2026-11-14T09:58:20.437335+05:30",
        )
        self.assertEqual(result["sections"]["CP"]["date"], "14-Nov-26")
        self.assertEqual(result["sections"]["CP"]["time"], "09:58")

    def test_payload_drops_points_outside_selected_chart_window(self):
        """Only include time-series points inside requested shift window."""
        start = datetime.fromisoformat("2026-04-30T11:05:30+05:30")
        end = datetime.fromisoformat("2026-04-30T11:06:30+05:30")

        result = _dashboard_payload(
            [self.snapshot],
            filtered=True,
            window=(start, end),
        )

        self.assertEqual(result["trends"]["HF1.Z1PV"], [])
        self.assertTrue(result["snapshot_outside_window"])

    def test_graph_uses_message_timestamp_not_table_timestamp(self):
        """Timestamp all values by receiving snapshot time."""
        start = datetime.fromisoformat("2026-11-14T09:58:00+05:30")
        end = datetime.fromisoformat("2026-11-14T10:00:00+05:30")

        result = _dashboard_payload(
            [self.snapshot],
            filtered=True,
            window=(start, end),
        )

        point = result["trends"]["HF1.Z1PV"][0]
        self.assertEqual(point["timestamp"], "2026-11-14T09:58:20.437335+05:30")
        self.assertEqual(point["value"], 744.0)

    def test_date_shift_and_full_day_windows_use_ist(self):
        """Create shift and full calendar-day windows in IST."""
        factory = RequestFactory()
        shift_request = factory.get("/", {"date": "2026-11-14", "shift": "2"})
        day_request = factory.get(
            "/",
            {"date": "2026-11-14", "shift": "A", "full_day": "1"},
        )

        start, end, windows, error = _window_for_request(shift_request, DEFAULT_SHIFTS)
        self.assertIsNone(error)
        self.assertEqual(len(windows), 3)
        self.assertEqual(start.isoformat(), "2026-11-14T16:00:00+05:30")
        self.assertEqual(end.isoformat(), "2026-11-15T00:00:00+05:30")

        start, end, windows, error = _window_for_request(day_request, DEFAULT_SHIFTS)
        self.assertIsNone(error)
        self.assertEqual(start.isoformat(), "2026-11-14T08:00:00+05:30")
        self.assertEqual(end.isoformat(), "2026-11-15T08:00:00+05:30")
        self.assertEqual(start.utcoffset(), timedelta(hours=5, minutes=30))

    def test_legacy_shift_letters_map_to_configured_shift_order(self):
        """Accept cached clients sending prior A/B/C shift values."""
        request = RequestFactory().get(
            "/",
            {"date": "2026-11-14", "shift": "B"},
        )

        start, end, _options, error = _window_for_request(request, DEFAULT_SHIFTS)

        self.assertIsNone(error)
        self.assertEqual(start.isoformat(), "2026-11-14T16:00:00+05:30")
        self.assertEqual(end.isoformat(), "2026-11-15T00:00:00+05:30")

    def test_shift_windows_use_configured_times(self):
        """Use plant shift setup for chart filter boundaries."""
        request = RequestFactory().get(
            "/",
            {"date": "2026-11-14", "shift": "1", "full_day": "1"},
        )
        shifts = [
            {"name": "Shift 1", "start_time": "06:30", "end_time": "14:30"},
            {"name": "Shift 2", "start_time": "14:30", "end_time": "22:30"},
            {"name": "Shift 3", "start_time": "22:30", "end_time": "06:30"},
        ]

        start, end, options, error = _window_for_request(request, shifts)

        self.assertIsNone(error)
        self.assertEqual(start.isoformat(), "2026-11-14T06:30:00+05:30")
        self.assertEqual(end.isoformat(), "2026-11-15T06:30:00+05:30")
        self.assertEqual(options[0]["name"], "Shift 1")
        self.assertEqual(options[2]["name"], "Shift 3")

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            }
        }
    )
    def test_dashboard_page_uses_configured_csp_middleware(self):
        """Serve dashboard under the project CSP policy."""
        response = self.client.get(reverse("cmbf_dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="cmbf-date"')
        self.assertContains(response, 'id="cmbf-shift"')
        self.assertContains(response, 'id="cmbf-full-day"')
        self.assertContains(response, 'id="cmbf-machine"')
        self.assertContains(response, 'data-hover-readout="all"')
        self.assertContains(response, "cmbf.js?v=4")
        self.assertContains(response, "cmbf.css?v=2")
        self.assertContains(response, "ANNUR PLANT")
        policy = response.headers["Content-Security-Policy"]
        self.assertIn("script-src 'self'", policy)
        self.assertIn("style-src 'self'", policy)

    def test_navbar_links_to_cmbf_dashboard(self):
        """Show CMBF dashboard link in Furnace menu."""
        navbar = render_to_string(
            "layouts/navbar_modules.html",
            {"nav_modules_enabled": {"furnace": True}},
        )

        self.assertIn(reverse("cmbf_dashboard"), navbar)
        self.assertIn("CMBF Furnace Dashboard", navbar)

    @patch(
        "core.views.furnace.cmbf.get_active_shifts",
        return_value=list(DEFAULT_SHIFTS),
    )
    @patch("core.views.furnace.cmbf.get_db_connection_machine")
    def test_api_reads_cmbf_topic_and_returns_snapshot(self, get_database, _get_shifts):
        """Read matching topic docs and return dashboard-shaped data."""
        collection = Mock()
        collection.find.return_value.sort.return_value.limit.return_value = [
            self.snapshot
        ]
        database = MagicMock()
        database.list_collection_names.return_value = ["mqtt_data"]
        database.__getitem__.return_value = collection
        get_database.return_value = database

        response = self.client.get(reverse("cmbf_data"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["sections"]["CP"]["tags"]["COF"], 333)
        self.assertEqual(response.json()["plant_code"], "003")
        get_database.assert_called_once_with("003")
        collection.find_one.assert_called_once_with(
            {"topic": {"$regex": r"^.*?/furnace/cmbf1$", "$options": "i"}},
            {"_id": 1},
        )
        collection.find.assert_called_once()
        self.assertEqual(
            collection.find.call_args.args[0]["topic"]["$regex"],
            r"^.*?/furnace/cmbf1$",
        )

    @patch(
        "core.views.furnace.cmbf.get_active_shifts",
        return_value=list(DEFAULT_SHIFTS),
    )
    @patch("core.views.furnace.cmbf.get_db_connection_machine")
    def test_api_applies_machine_and_full_day_window(self, get_database, _get_shifts):
        """Filter selected CMBF topic and calendar day."""
        collection = Mock()
        collection.find.return_value.sort.return_value.limit.return_value = [
            self.snapshot
        ]
        database = MagicMock()
        database.list_collection_names.return_value = ["mqtt_data"]
        database.__getitem__.return_value = collection
        get_database.return_value = database

        response = self.client.get(
            reverse("cmbf_data"),
            {"machine": "3", "date": "2026-11-14", "full_day": "1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["machine"], "3")
        self.assertEqual(
            response.json()["window"]["start"],
            "2026-11-14T08:00:00+05:30",
        )
        self.assertEqual(
            response.json()["window"]["end"],
            "2026-11-15T08:00:00+05:30",
        )
        self.assertEqual(response.json()["shift_options"][0]["name"], "Shift 1")
        query = collection.find.call_args.args[0]
        self.assertEqual(query["topic"]["$regex"], r"^.*?/furnace/cmbf3$")
        self.assertEqual(
            query["$or"][0]["message.timestamp_ist"]["$gte"],
            "2026-11-14T08:00:00+05:30",
        )

    @patch(
        "core.views.furnace.cmbf.get_active_shifts",
        return_value=list(DEFAULT_SHIFTS),
    )
    @patch("core.views.furnace.cmbf.get_db_connection_machine")
    def test_api_shows_latest_snapshot_when_selected_window_has_no_docs(
        self, get_database, _get_shifts
    ):
        """Keep latest values visible while selected chart window is empty."""
        collection = Mock()
        collection.find.return_value.sort.return_value.limit.side_effect = [
            [],
            [self.snapshot],
        ]
        database = MagicMock()
        database.list_collection_names.return_value = ["mqtt_data"]
        database.__getitem__.return_value = collection
        get_database.return_value = database

        response = self.client.get(
            reverse("cmbf_data"),
            {"machine": "1", "date": "2026-11-16", "shift": "1"},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["sections"]["CP"]["tags"]["COF"], 333)
        self.assertTrue(payload["snapshot_outside_window"])
        self.assertTrue(all(not points for points in payload["trends"].values()))
        self.assertEqual(collection.find.call_count, 2)

    @patch(
        "core.views.furnace.cmbf.get_active_shifts",
        return_value=list(DEFAULT_SHIFTS),
    )
    @patch("core.views.furnace.cmbf.get_db_connection_machine")
    def test_api_uses_selected_plant_for_database_and_shifts(
        self, get_database, get_shifts
    ):
        """Use active plant session for telemetry and shift configuration."""
        self._set_session(plant_code="034", plant_name="PONGALUR")

        collection = Mock()
        collection.find.return_value.sort.return_value.limit.return_value = [
            {**self.snapshot, "topic": "pgr/furnace/cmbf1"}
        ]
        database = MagicMock()
        database.list_collection_names.return_value = ["mqtt_data"]
        database.__getitem__.return_value = collection
        get_database.return_value = database

        response = self.client.get(reverse("cmbf_data"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["plant_code"], "034")
        self.assertEqual(response.json()["topic"], "pgr/furnace/cmbf1")
        get_database.assert_called_once_with("034")
        get_shifts.assert_called_once_with("034", db=database)

    def test_api_requires_selected_plant(self):
        """Do not default telemetry requests to Annur."""
        self._set_session(plant_code="")

        response = self.client.get(reverse("cmbf_data"))

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "Select a plant first.")
