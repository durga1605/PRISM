"""Tests for FANUC timezone utilities."""

from datetime import datetime
from unittest import TestCase
from zoneinfo import ZoneInfo

from core.fanuc.utils.timezone import (
    IST,
    ensure_ist,
    get_ist_now,
    parse_iso,
    to_naive_ist,
)


class GetIstNowTests(TestCase):
    def test_returns_aware_datetime(self):
        now = get_ist_now()
        self.assertIsNotNone(now.tzinfo)

    def test_timezone_is_ist(self):
        now = get_ist_now()
        self.assertEqual(now.tzinfo, IST)


class ParseIsoTests(TestCase):
    def test_utc_z_suffix(self):
        result = parse_iso("2026-10-05T08:30:00Z")
        self.assertEqual(result, datetime(2026, 10, 5, 14, 0, tzinfo=IST))

    def test_ist_offset_input(self):
        result = parse_iso("2026-10-05T14:00:00+05:30")
        self.assertEqual(result, datetime(2026, 10, 5, 14, 0, tzinfo=IST))

    def test_naive_input_treated_as_utc(self):
        result = parse_iso("2026-10-05T08:30:00")
        self.assertEqual(result, datetime(2026, 10, 5, 14, 0, tzinfo=IST))

    def test_datetime_object_passthrough(self):
        dt = datetime(2026, 10, 5, 14, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        result = parse_iso(dt)
        self.assertEqual(result, dt)

    def test_none_returns_none(self):
        self.assertIsNone(parse_iso(None))

    def test_empty_string_returns_none(self):
        self.assertIsNone(parse_iso(""))

    def test_invalid_string_returns_none(self):
        self.assertIsNone(parse_iso("not-a-date"))


class EnsureIstTests(TestCase):
    def test_none_returns_none(self):
        self.assertIsNone(ensure_ist(None))

    def test_naive_localized_to_ist(self):
        dt = datetime(2026, 10, 5, 14, 0)
        result = ensure_ist(dt)
        self.assertEqual(result, datetime(2026, 10, 5, 14, 0, tzinfo=IST))

    def test_utc_converted_to_ist(self):
        dt = datetime(2026, 10, 5, 8, 30, tzinfo=ZoneInfo("UTC"))
        result = ensure_ist(dt)
        self.assertEqual(result, datetime(2026, 10, 5, 14, 0, tzinfo=IST))

    def test_ist_aware_not_double_converted(self):
        dt = datetime(2026, 10, 5, 14, 0, tzinfo=IST)
        result = ensure_ist(dt)
        self.assertEqual(result, dt)

    def test_different_timezone_converted(self):
        dt = datetime(2026, 10, 5, 10, 0, tzinfo=ZoneInfo("US/Eastern"))
        result = ensure_ist(dt)
        self.assertEqual(result, datetime(2026, 10, 5, 19, 30, tzinfo=IST))


class ToNaiveIstTests(TestCase):
    def test_naive_ist_returned(self):
        dt = datetime(2026, 10, 5, 14, 0, tzinfo=IST)
        result = to_naive_ist(dt)
        self.assertIsNone(result.tzinfo)
        self.assertEqual(result, datetime(2026, 10, 5, 14, 0))

    def test_none_returns_none(self):
        self.assertIsNone(to_naive_ist(None))

    def test_utc_converted_to_naive_ist(self):
        dt = datetime(2026, 10, 5, 8, 30, tzinfo=ZoneInfo("UTC"))
        result = to_naive_ist(dt)
        self.assertIsNone(result.tzinfo)
        self.assertEqual(result, datetime(2026, 10, 5, 14, 0))


class DateBoundaryTests(TestCase):
    def test_utc_midnight_becomes_ist_same_day(self):
        result = parse_iso("2026-10-05T00:00:00Z")
        self.assertEqual(result.date(), datetime(2026, 10, 5, 14, 0, tzinfo=IST).date())

    def test_utc_near_midnight_crosses_day(self):
        result = parse_iso("2026-10-05T23:30:00Z")
        self.assertEqual(result, datetime(2026, 10, 6, 5, 0, tzinfo=IST))

    def test_ist_date_preserved(self):
        result = parse_iso("2026-10-05T14:00:00+05:30")
        self.assertEqual(result.date(), datetime(2026, 10, 5).date())


class MidnightTests(TestCase):
    def test_ist_midnight(self):
        result = parse_iso("2026-10-05T00:00:00+05:30")
        self.assertEqual(result, datetime(2026, 10, 5, 0, 0, tzinfo=IST))

    def test_utc_midnight_to_ist(self):
        result = parse_iso("2026-10-05T00:00:00Z")
        self.assertEqual(result, datetime(2026, 10, 5, 5, 30, tzinfo=IST))

    def test_naive_midnight(self):
        result = parse_iso("2026-10-05T00:00:00")
        self.assertEqual(result, datetime(2026, 10, 5, 5, 30, tzinfo=IST))


class AlreadyAwareTests(TestCase):
    def test_ist_aware_passthrough(self):
        dt = datetime(2026, 10, 5, 14, 0, tzinfo=IST)
        result = parse_iso(dt)
        self.assertIs(result, dt)

    def test_ensure_ist_idempotent(self):
        dt = datetime(2026, 10, 5, 14, 0, tzinfo=IST)
        result = ensure_ist(dt)
        self.assertIs(result, dt)
