"""Tests for furnace charge-report Excel 2-minute telemetry resampling."""

from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from core.views.furnace.dashboard import _build_2min_timeline, _resample_telemetry

UTC = timezone.utc


def _doc(topic, name, value, ts):
    """Build a telemetry doc with a doc-level timestamp (real OPC shape)."""
    return {
        "_id": ts,
        "topic": topic,
        "message": {"name": name, "value": value},
        "timestamp": ts,
    }


class Build2MinTimelineTests(SimpleTestCase):
    """2-minute bucket timeline builder for the Excel telemetry sheet."""

    def test_two_minute_buckets_across_window(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 10, 6, 0, tzinfo=UTC)
        timeline = _build_2min_timeline(start, end)
        self.assertEqual(len(timeline), 4)
        for i, bucket in enumerate(timeline):
            self.assertEqual(bucket, start + timedelta(minutes=2 * i))

    def test_rejects_inverted_window(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 9, 0, 0, tzinfo=UTC)
        self.assertEqual(_build_2min_timeline(start, end), [])


class ResampleTelemetryTests(SimpleTestCase):
    """2-minute telemetry resampling for the charge Excel sheet."""

    def test_doc_level_timestamp_populates_carry_forward(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 10, 6, 0, tzinfo=UTC)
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
                start + timedelta(seconds=200),
            ),
        ]
        params = ["SQF1_FURNACE_TEMP_PV"]
        rows = _resample_telemetry(docs, params, _build_2min_timeline(start, end))
        self.assertTrue(rows)
        # First bucket (t=0) precedes every sample → empty.
        self.assertIsNone(rows[0]["SQF1_FURNACE_TEMP_PV"])
        # Bucket at t=120s sees the 800 point.
        self.assertEqual(rows[1]["SQF1_FURNACE_TEMP_PV"], 800.0)
        # Bucket at t=240s sees the 820 point, carried forward thereafter.
        self.assertEqual(rows[2]["SQF1_FURNACE_TEMP_PV"], 820.0)
        for row in rows[2:]:
            self.assertEqual(row["SQF1_FURNACE_TEMP_PV"], 820.0)

    def test_message_level_timestamp_still_supported(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 10, 4, 0, tzinfo=UTC)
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
        rows = _resample_telemetry([doc], params, _build_2min_timeline(start, end))
        self.assertIsNone(rows[0]["SQF1_FURNACE_CP_PV"])
        self.assertAlmostEqual(rows[1]["SQF1_FURNACE_CP_PV"], 0.92)

    def test_empty_docs_yield_all_none(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 10, 4, 0, tzinfo=UTC)
        rows = _resample_telemetry([], ["SQF1_T"], _build_2min_timeline(start, end))
        self.assertTrue(rows)
        self.assertTrue(all(r["SQF1_T"] is None for r in rows))

    def test_unmatched_tags_are_ignored(self):
        start = datetime(2026, 8, 1, 10, 0, 0, tzinfo=UTC)
        end = datetime(2026, 8, 1, 10, 2, 0, tzinfo=UTC)
        docs = [_doc("factory/opcua/SQF_1", "OTHER_TAG", 5.0, start)]
        params = ["SQF1_FURNACE_TEMP_PV"]
        rows = _resample_telemetry(docs, params, _build_2min_timeline(start, end))
        self.assertTrue(rows)
        self.assertTrue(all(r["SQF1_FURNACE_TEMP_PV"] is None for r in rows))
