"""Press WO time-window matching across IST-naive and UTC BSON storage."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from core.views.pressmachine.wo_utils import (
    flag_allows_dashboard,
    mongo_field_bounds,
    production_event_key,
    to_seconds,
    wo_window_match,
)

IST = ZoneInfo("Asia/Kolkata")


class MongoFieldBoundsTests(SimpleTestCase):
    def test_bounds_cover_ist_naive_and_utc(self):
        start = datetime(2026, 8, 20, 8, 0, tzinfo=IST)
        end = datetime(2026, 8, 21, 8, 0, tzinfo=IST)
        match = mongo_field_bounds(start, end, "timestamp")
        clauses = match["$or"]

        event_utc = datetime(2026, 8, 20, 3, 49, 42, tzinfo=timezone.utc)
        event_naive_utc = event_utc.replace(tzinfo=None)
        event_naive_ist = datetime(2026, 8, 20, 9, 19, 42)

        def matches(value):
            for clause in clauses:
                rng = clause["timestamp"]
                lo, hi = rng["$gte"], rng["$lt"]
                # Only compare same tz-awareness / same type
                if type(lo) is not type(value):
                    continue
                if (
                    getattr(lo, "tzinfo", None) is None
                    and getattr(value, "tzinfo", None) is not None
                ):
                    continue
                if (
                    getattr(lo, "tzinfo", None) is not None
                    and getattr(value, "tzinfo", None) is None
                ):
                    continue
                if lo.tzinfo is not None and value.tzinfo is not None:
                    if lo <= value.astimezone(lo.tzinfo) < hi:
                        return True
                elif lo <= value < hi:
                    return True
            return False

        self.assertTrue(matches(event_utc))
        self.assertTrue(matches(event_naive_utc))
        self.assertTrue(matches(event_naive_ist))

    def test_wo_window_match_includes_work_start(self):
        start = datetime(2026, 8, 20, 8, 0, tzinfo=IST)
        end = datetime(2026, 8, 20, 16, 30, tzinfo=IST)
        match = wo_window_match(start, end)
        fields = {next(iter(c)) for c in match["$or"]}
        self.assertEqual(fields, {"timestamp", "work_start_time"})


class DurationAndKeyTests(SimpleTestCase):
    def test_to_seconds_keeps_numeric_seconds(self):
        self.assertEqual(to_seconds(22759), 22759.0)
        self.assertEqual(to_seconds(4635.69), 4635.69)
        self.assertEqual(to_seconds("01:30:00"), 5400.0)

    def test_production_event_key_prefers_reference(self):
        self.assertEqual(
            production_event_key({"reference": 3458, "_id": "x"}),
            3458,
        )
        self.assertEqual(
            production_event_key({"reference_id": 22351}),
            22351,
        )

    def test_flag_allows_string_zero(self):
        self.assertTrue(flag_allows_dashboard(None))
        self.assertTrue(flag_allows_dashboard(0))
        self.assertTrue(flag_allows_dashboard("0"))
        self.assertFalse(flag_allows_dashboard(2))
        self.assertFalse(flag_allows_dashboard("9"))
