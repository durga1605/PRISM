import json
from unittest.mock import patch

from django.http import JsonResponse
from django.test import RequestFactory, SimpleTestCase

from core.views.furnace import dashboard


class _EmptyCursor:
    def limit(self, _limit):
        return self

    def max_time_ms(self, _max_time_ms):
        return self

    def __iter__(self):
        return iter(())


class SqfDiscoveryTests(SimpleTestCase):
    def test_discovery_includes_numbering_gaps_and_prints_topic_count(self):
        collection = type(
            "SqfCollection",
            (),
            {"distinct": lambda self, field, *_args, **_kwargs: ["factory/opcua/SQF3"]},
        )()
        db = type("Database", (), {"list_collection_names": lambda self: []})()

        with (
            patch.object(dashboard, "_get_sqf_collection", return_value=collection),
            patch.object(dashboard, "_scan_recent_docs", return_value=[]),
            patch("builtins.print") as print_mock,
        ):
            machine_ids = dashboard._discover_sqf_machines(db, plant_code="143")

        self.assertEqual(machine_ids, ["SQF1", "SQF2", "SQF3"])
        print_mock.assert_called_once_with("Plant 143: 1 SQFs in topic keys (SQF3)")

    def test_dashboard_passes_total_sqf_count_to_template(self):
        request = RequestFactory().get("/furnace/", {"plant_code": "143"})
        request.session = {}

        with (
            patch.object(
                dashboard,
                "get_cached_sqf_machine_ids",
                return_value=["SQF1", "SQF2", "SQF3"],
            ),
            patch.object(dashboard, "render") as render_mock,
        ):
            dashboard.furnace_dashboard(request)

        context = render_mock.call_args.args[2]
        self.assertEqual(context["sqf_count"], 3)
        self.assertEqual(
            [machine["id"] for machine in context["sqf_machines"]],
            ["SQF1", "SQF2", "SQF3"],
        )

    def test_range_probe_uses_bounded_query(self):
        collection = type(
            "SqfCollection",
            (),
            {"find": lambda self, *_args, **_kwargs: _EmptyCursor()},
        )()
        start = dashboard.datetime(2026, 10, 16, 8, tzinfo=dashboard.IST)
        end = dashboard.datetime(2026, 10, 16, 10, tzinfo=dashboard.IST)

        self.assertFalse(
            dashboard._has_machine_data_in_range(
                collection, "SQF3", start, end, plant_code="143"
            )
        )

    def test_endpoint_returns_no_data_without_running_trend_scans(self):
        request = RequestFactory().get(
            "/furnace/data/",
            {"plant_code": "143", "machine": "SQF3", "today_shift": "1"},
        )
        request.session = {}
        database = type("Database", (), {"__getitem__": lambda self, _key: None})()
        start = dashboard.datetime(2026, 10, 16, 8, tzinfo=dashboard.IST)
        end = dashboard.datetime(2026, 10, 16, 10, tzinfo=dashboard.IST)

        with (
            patch.object(
                dashboard, "_shift_range_from_request", return_value=(start, end)
            ),
            patch.object(dashboard.cache, "get", return_value=None),
            patch.object(dashboard, "get_db_connection_machine", return_value=database),
            patch.object(dashboard, "_get_sqf_collection", return_value=object()),
            patch.object(dashboard, "_has_machine_data_in_range", return_value=False),
            patch.object(dashboard, "_scan_machine_docs") as scan_mock,
        ):
            response = dashboard.furnace_dashboard_data(request)

        self.assertIsInstance(response, JsonResponse)
        payload = json.loads(response.content)
        self.assertTrue(payload["no_data"])
        self.assertIn("SQF-3", payload["message"])
        scan_mock.assert_not_called()
