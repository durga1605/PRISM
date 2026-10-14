"""CP trend points use normalized floating-point values."""

from datetime import datetime, timezone

from django.test import SimpleTestCase

from core.views.furnace.dashboard import _build_trends_single_pass
from core.views.furnace.furnace_trend_dashboard import _build_trend_point_cache

UTC = timezone.utc


def _doc(name, value, timestamp):
    return {
        "topic": "factory/opcua/SQF_3",
        "timestamp": timestamp,
        "message": {"name": name, "value": value},
    }


class CpTrendValueTests(SimpleTestCase):
    def setUp(self):
        self.start = datetime(2026, 10, 9, 0, 0, tzinfo=UTC)
        self.end = datetime(2026, 10, 9, 1, 0, tzinfo=UTC)
        self.docs = [
            _doc(
                "SQF3_FURNACE_CP_PV",
                101,
                datetime(2026, 10, 9, 0, 10, tzinfo=UTC),
            ),
            _doc(
                "SQF3_FURNACE_CP_SP",
                100,
                datetime(2026, 10, 9, 0, 20, tzinfo=UTC),
            ),
        ]

    def test_dashboard_trends_normalize_cp_values(self):
        trends = _build_trends_single_pass(
            self.docs,
            machine_id="SQF3",
            topics={"factory/opcua/SQF_3"},
            series_defs=[
                ("cp", ["SQF3_FURNACE_CP_PV"]),
                ("cp_sp", ["SQF3_FURNACE_CP_SP"]),
            ],
            time_start=self.start,
            time_end=self.end,
        )

        self.assertAlmostEqual(trends["cp"][0]["y"], 1.01)
        self.assertAlmostEqual(trends["cp_sp"][0]["y"], 1.0)

    def test_trend_report_cache_normalizes_cp_values(self):
        variants = {
            "cp_pv": ["SQF3_FURNACE_CP_PV"],
            "cp_sp": ["SQF3_FURNACE_CP_SP"],
        }
        cache = _build_trend_point_cache(
            self.docs,
            [variants["cp_pv"], variants["cp_sp"]],
            "SQF3",
            {"factory/opcua/SQF_3"},
            self.start,
            self.end,
        )

        self.assertAlmostEqual(cache["SQF3_FURNACE_CP_PV"][0]["y"], 1.01)
        self.assertAlmostEqual(cache["SQF3_FURNACE_CP_SP"][0]["y"], 1.0)
