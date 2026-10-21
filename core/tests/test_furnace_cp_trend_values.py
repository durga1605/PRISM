"""CP trend points use normalized floating-point values."""

from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from core.views.furnace.dashboard import _build_trends_single_pass
from core.views.furnace.furnace_trend_dashboard import (
    _build_chart_grid,
    _build_trend_point_cache,
    _scan_limit_for_duration,
)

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

    def test_oil_temperature_chart_includes_setpoint_series(self):
        variants = {
            "oil_temp_l_pv": ["SQF3_OIL_TEMP_L_PV"],
            "oil_temp_r_pv": ["SQF3_OIL_TEMP_R_PV"],
            "oil_temp_sp": ["SQF3_OIL_TEMP_SP"],
        }
        cache = {
            "SQF3_OIL_TEMP_L_PV": [{"x": 1000, "y": 120}],
            "SQF3_OIL_TEMP_R_PV": [{"x": 1000, "y": 121}],
            "SQF3_OIL_TEMP_SP": [{"x": 1000, "y": 125}],
        }
        charts = _build_chart_grid(
            "SQF3",
            cache,
            variants,
            {},
            {
                "SQF3_OIL_TEMP_L_PV": variants["oil_temp_l_pv"],
                "SQF3_OIL_TEMP_R_PV": variants["oil_temp_r_pv"],
                "SQF3_OIL_TEMP_SP": variants["oil_temp_sp"],
            },
            requested_chart="oil_temp",
        )

        oil_chart = next(chart for chart in charts if chart["key"] == "oil_temp")
        setpoint = next(series for series in oil_chart["series"] if series["name"] == "SP")
        self.assertEqual(setpoint["data"], cache["SQF3_OIL_TEMP_SP"])

    def test_trend_cache_samples_first_value_in_each_30_second_bucket(self):
        start = datetime(2026, 10, 9, 0, 0, tzinfo=UTC)
        docs = [
            _doc(
                "SQF3_FURNACE_TEMP_PV", 10, datetime(2026, 10, 9, 0, 0, 5, tzinfo=UTC)
            ),
            _doc(
                "SQF3_FURNACE_TEMP_PV", 9, datetime(2026, 10, 9, 0, 0, 20, tzinfo=UTC)
            ),
            _doc(
                "SQF3_FURNACE_TEMP_PV", 8, datetime(2026, 10, 9, 0, 0, 40, tzinfo=UTC)
            ),
        ]
        cache = _build_trend_point_cache(
            docs,
            [["SQF3_FURNACE_TEMP_PV"]],
            "SQF3",
            {"factory/opcua/SQF_3"},
            start,
            start + timedelta(seconds=91),
            sample_interval_seconds=30,
        )

        self.assertEqual(
            cache["SQF3_FURNACE_TEMP_PV"],
            [
                {
                    "x": int(start.timestamp() * 1000),
                    "y": 10.0,
                },
                {
                    "x": int((start + timedelta(seconds=30)).timestamp() * 1000),
                    "y": 8.0,
                },
                {
                    "x": int((start + timedelta(seconds=60)).timestamp() * 1000),
                    "y": 8.0,
                },
                {
                    "x": int((start + timedelta(seconds=90)).timestamp() * 1000),
                    "y": 8.0,
                },
            ],
        )

    def test_full_day_scan_limit_covers_expected_hourly_volume(self):
        self.assertEqual(_scan_limit_for_duration(24 * 60 * 60), 720000)
