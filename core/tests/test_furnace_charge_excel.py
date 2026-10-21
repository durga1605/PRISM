"""Tests for furnace charge-report Excel 30-second telemetry resampling."""

from datetime import datetime, timedelta, timezone

from django.test import RequestFactory, SimpleTestCase
from openpyxl import Workbook

from core.views.furnace.dashboard import (
    _add_charge_report_logos,
    _build_30sec_timeline,
    _charge_excel_scan_limit,
    _charge_excel_params,
    _charge_excel_window,
    _resample_telemetry,
)

UTC = timezone.utc


def _doc(topic, name, value, ts):
    """Build a telemetry doc with a doc-level timestamp (real OPC shape)."""
    return {
        "_id": ts,
        "topic": topic,
        "message": {"name": name, "value": value},
        "timestamp": ts,
    }


class Build30SecTimelineTests(SimpleTestCase):
    """30-second bucket timeline builder for the Excel telemetry sheet."""

    def test_thirty_second_buckets_across_window(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 10, 1, 30, tzinfo=UTC)
        timeline = _build_30sec_timeline(start, end)
        self.assertEqual(len(timeline), 4)
        for i, bucket in enumerate(timeline):
            self.assertEqual(bucket, start + timedelta(seconds=30 * i))

    def test_rejects_inverted_window(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 9, 0, 0, tzinfo=UTC)
        self.assertEqual(_build_30sec_timeline(start, end), [])

    def test_full_day_keeps_all_30_second_ticks(self):
        start = datetime(2026, 8, 1, 8, 0, 0, tzinfo=UTC)
        end = start + timedelta(days=1)
        self.assertEqual(len(_build_30sec_timeline(start, end)), 2881)


class ChargeExcelWindowTests(SimpleTestCase):
    def test_export_uses_chart_window_instead_of_charge_document_window(self):
        request = RequestFactory().get(
            "/furnace/ajax/charge-report/excel/",
            {
                "start_date": "2026-10-21",
                "start_time": "04:47:01",
                "end_date": "2026-10-21",
                "end_time": "12:24:24",
            },
        )
        charge_doc = {
            "start_time": datetime(2026, 10, 21, 3, 41, 6, tzinfo=UTC),
            "end_time": datetime(2026, 10, 21, 4, 23, 14, tzinfo=UTC),
        }

        start, end = _charge_excel_window(request, charge_doc)

        self.assertEqual(start.strftime("%Y-%m-%d %H:%M:%S"), "2026-10-21 04:47:01")
        self.assertEqual(end.strftime("%Y-%m-%d %H:%M:%S"), "2026-10-21 12:24:24")

    def test_rejects_incomplete_chart_window(self):
        request = RequestFactory().get(
            "/furnace/ajax/charge-report/excel/",
            {"start_date": "2026-10-21"},
        )

        with self.assertRaisesMessage(ValueError, "Both start date and time"):
            _charge_excel_window(request, {"start_time": None, "end_time": None})


class ResampleTelemetryTests(SimpleTestCase):
    """30-second telemetry resampling for the charge Excel sheet."""

    def test_doc_level_timestamp_populates_carry_forward(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 10, 1, 30, tzinfo=UTC)
        docs = [
            _doc(
                "factory/opcua/SQF_1",
                "SQF1_FURNACE_TEMP_PV",
                800.0,
                start + timedelta(seconds=1),
            ),
            _doc(
                "factory/opcua/SQF_1",
                "SQF1_FURNACE_TEMP_PV",
                820.0,
                start + timedelta(seconds=61),
            ),
        ]
        params = ["SQF1_FURNACE_TEMP_PV"]
        rows = _resample_telemetry(docs, params, _build_30sec_timeline(start, end))
        self.assertTrue(rows)
        # First bucket precedes every sample, so it remains empty.
        self.assertIsNone(rows[0]["SQF1_FURNACE_TEMP_PV"])
        self.assertEqual(rows[1]["SQF1_FURNACE_TEMP_PV"], 800.0)
        # Bucket at t=90 sees 820, then carries it forward.
        self.assertEqual(rows[3]["SQF1_FURNACE_TEMP_PV"], 820.0)
        for row in rows[3:]:
            self.assertEqual(row["SQF1_FURNACE_TEMP_PV"], 820.0)

    def test_message_level_timestamp_still_supported(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 10, 1, 0, tzinfo=UTC)
        doc = {
            "_id": 1,
            "topic": "factory/opcua/SQF_1",
            "message": {
                "name": "SQF1_FURNACE_CP_PV",
                "value": 0.92,
                "timestamp": start + timedelta(seconds=1),
            },
        }
        params = ["SQF1_FURNACE_CP_PV"]
        rows = _resample_telemetry([doc], params, _build_30sec_timeline(start, end))
        self.assertIsNone(rows[0]["SQF1_FURNACE_CP_PV"])
        self.assertAlmostEqual(rows[1]["SQF1_FURNACE_CP_PV"], 0.92)

    def test_empty_docs_yield_all_none(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 10, 1, 0, tzinfo=UTC)
        rows = _resample_telemetry([], ["SQF1_T"], _build_30sec_timeline(start, end))
        self.assertTrue(rows)
        self.assertTrue(all(r["SQF1_T"] is None for r in rows))

    def test_unmatched_tags_are_ignored(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 10, 0, 30, tzinfo=UTC)
        docs = [_doc("factory/opcua/SQF_1", "OTHER_TAG", 5.0, start)]
        params = ["SQF1_FURNACE_TEMP_PV"]
        rows = _resample_telemetry(docs, params, _build_30sec_timeline(start, end))
        self.assertTrue(rows)
        self.assertTrue(all(r["SQF1_FURNACE_TEMP_PV"] is None for r in rows))

    def test_actual_pv_and_sp_tags_keep_distinct_values(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        docs = [
            _doc("factory/opcua/SQF_1", "SQF1_FURNACE_TEMP_PV", 807, start),
            _doc("factory/opcua/SQF_1", "SQF1_FURNACE_TEMP_SP", 650, start),
        ]
        params = ["SQF1_FURNACE_TEMP_PV", "SQF1_FURNACE_TEMP_SP"]
        rows = _resample_telemetry(docs, params, _build_30sec_timeline(start, start))
        self.assertEqual(rows[0]["SQF1_FURNACE_TEMP_PV"], 807)
        self.assertEqual(rows[0]["SQF1_FURNACE_TEMP_SP"], 650)

    def test_charge_export_excludes_alarms_and_numeric_sp_tags(self):
        docs = [
            _doc("factory/opcua/SQF_1", "Alarm1", 1, 1),
            _doc("factory/opcua/SQF_1", "SQF1_Alarm4", 1, 2),
            _doc("factory/opcua/SQF_1", "SP10", 10, 3),
            _doc("factory/opcua/SQF_1", "SQF1_SP2", 2, 4),
            _doc("factory/opcua/SQF_1", "SQF1_FURNACE_TEMP_SP", 650, 5),
            _doc("factory/opcua/SQF_1", "SQF1_FURNACE_TEMP_PV", 807, 6),
        ]
        self.assertEqual(
            _charge_excel_params(docs),
            ["SQF1_FURNACE_TEMP_PV", "SQF1_FURNACE_TEMP_SP"],
        )

    def test_charge_report_sheet_embeds_both_logos(self):
        sheet = Workbook().active
        _add_charge_report_logos(sheet)
        self.assertEqual(len(sheet._images), 2)
        self.assertEqual(sheet._images[0].anchor, "A1")
        self.assertEqual(sheet._images[1].anchor, "G1")

    def test_export_query_scales_for_30_second_tag_volume(self):
        self.assertGreaterEqual(_charge_excel_scan_limit(42), 5000)
