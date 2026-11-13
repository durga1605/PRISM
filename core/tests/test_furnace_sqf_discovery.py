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

    def test_today_shift_endpoint_skips_date_window_probe(self):
        request = RequestFactory().get(
            "/furnace/data/",
            {
                "plant_code": "143",
                "machine": "SQF3",
                "today_shift": "1",
            },
        )
        request.session = {}
        heat_treatment = type(
            "HeatTreatment",
            (),
            {"find_one": lambda self, *_args, **_kwargs: None},
        )()
        database = type(
            "Database",
            (),
            {"__getitem__": lambda self, _key: heat_treatment},
        )()
        start = dashboard.datetime(2026, 10, 16, 8, tzinfo=dashboard.IST)
        end = dashboard.datetime(2026, 10, 16, 10, tzinfo=dashboard.IST)
        telemetry = {
            "_id": dashboard.ObjectId(),
            "topic": "factory/opcua/SQF3",
            "message": {
                "name": "SQF3_FURNACE_TEMP_PV",
                "value": 910,
                "timestamp_ist": dashboard.datetime(
                    2026, 10, 16, 9, 50, tzinfo=dashboard.IST
                ),
                "server": "MODBUS.TCP",
            },
        }
        morning_telemetry = {
            "_id": dashboard.ObjectId(),
            "topic": "factory/opcua/SQF3",
            "message": {
                "name": "SQF3_FURNACE_TEMP_PV",
                "value": 820,
                "timestamp_ist": dashboard.datetime(
                    2026, 10, 16, 8, 5, tzinfo=dashboard.IST
                ),
            },
        }
        with (
            patch.object(
                dashboard, "_shift_range_from_request", return_value=(start, end)
            ),
            patch.object(dashboard.cache, "get", return_value=None),
            patch.object(dashboard, "get_db_connection_machine", return_value=database),
            patch.object(dashboard, "_get_sqf_collection", return_value=object()),
            patch.object(
                dashboard, "_has_machine_data_in_range", return_value=None
            ) as range_probe,
            patch.object(
                dashboard, "_scan_machine_docs", return_value=[telemetry]
            ) as recent_scan,
            patch.object(
                dashboard,
                "_scan_machine_docs_in_range",
                side_effect=[
                    [morning_telemetry],
                    [],
                    [],
                    [],
                    [telemetry],
                ],
            ) as range_scan,
            patch.object(
                dashboard,
                "_build_trends_single_pass",
                wraps=dashboard._build_trends_single_pass,
            ) as trend_builder,
        ):
            response = dashboard.furnace_dashboard_data(request)

        self.assertIsInstance(response, JsonResponse)
        payload = json.loads(response.content)
        self.assertEqual(payload["machine_id"], "SQF3")
        self.assertEqual(payload["kpis"]["SQF3_FURNACE_TEMP_PV"], 910)
        self.assertEqual(
            [point["y"] for point in payload["trends"]["temp"]], [820, 910]
        )
        self.assertTrue(payload["fallback"])
        self.assertEqual(recent_scan.call_args.kwargs["limit"], 2000)
        self.assertFalse(recent_scan.call_args.kwargs["fallback_to_recent"])
        scanned_trends = trend_builder.call_args.args[0]
        self.assertEqual(scanned_trends, [morning_telemetry, telemetry])
        self.assertEqual(range_scan.call_count, 5)
        self.assertTrue(
            all(call.kwargs["limit"] == 400 for call in range_scan.call_args_list)
        )
        self.assertTrue(
            all(
                call.kwargs["fallback_to_recent"] is False
                for call in range_scan.call_args_list
            )
        )
        range_probe.assert_not_called()
