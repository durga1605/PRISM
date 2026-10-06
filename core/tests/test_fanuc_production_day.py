"""Tests for FANUC production-day utilities."""

from datetime import date, datetime
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from core.fanuc.utils.production_day import get_production_window
from core.fanuc.utils.timezone import IST


class GetProductionWindowTests(TestCase):
    @patch("core.utility.shift_utils.get_active_shifts")
    def test_default_shift_start_08(self, mock_active):
        """2026-10-05 with Shift 1 at 08:00 → 05 08:00 to 06 08:00 IST."""
        mock_active.return_value = [
            {"name": "Shift 1", "start_time": "08:00", "end_time": "16:30"},
        ]
        start, end = get_production_window(date(2026, 10, 5), plant_code="041")
        self.assertEqual(start, datetime(2026, 10, 5, 8, 0, tzinfo=IST))
        self.assertEqual(end, datetime(2026, 10, 6, 8, 0, tzinfo=IST))

    @patch("core.utility.shift_utils.get_active_shifts")
    def test_dynamic_shift_start_07(self, mock_active):
        """If Shift 1 starts at 07:00, boundary must follow — no hardcoded 08:00."""
        mock_active.return_value = [
            {"name": "Shift 1", "start_time": "07:00", "end_time": "15:30"},
        ]
        start, end = get_production_window(date(2026, 10, 5), plant_code="041")
        self.assertEqual(start, datetime(2026, 10, 5, 7, 0, tzinfo=IST))
        self.assertEqual(end, datetime(2026, 10, 6, 7, 0, tzinfo=IST))

    @patch("core.utility.shift_utils.get_active_shifts")
    def test_dynamic_shift_start_06(self, mock_active):
        """Shift 1 at 06:00 → boundary at 06:00."""
        mock_active.return_value = [
            {"name": "Shift 1", "start_time": "06:00", "end_time": "14:30"},
        ]
        start, end = get_production_window(date(2026, 10, 5), plant_code="041")
        self.assertEqual(start, datetime(2026, 10, 5, 6, 0, tzinfo=IST))
        self.assertEqual(end, datetime(2026, 10, 6, 6, 0, tzinfo=IST))

    @patch("core.utility.shift_utils.get_active_shifts")
    def test_shift_with_minutes(self, mock_active):
        """Shift 1 at 08:15 → boundary at 08:15."""
        mock_active.return_value = [
            {"name": "Shift 1", "start_time": "08:15", "end_time": "16:45"},
        ]
        start, end = get_production_window(date(2026, 10, 5), plant_code="041")
        self.assertEqual(start, datetime(2026, 10, 5, 8, 15, tzinfo=IST))
        self.assertEqual(end, datetime(2026, 10, 6, 8, 15, tzinfo=IST))

    def test_none_input_returns_none(self):
        """None production_date must return (None, None)."""
        start, end = get_production_window(None, plant_code="041")
        self.assertIsNone(start)
        self.assertIsNone(end)

    @patch("core.utility.shift_utils.get_active_shifts")
    def test_timezone_aware_output(self, mock_active):
        """Returned datetimes must be timezone-aware in IST."""
        mock_active.return_value = [
            {"name": "Shift 1", "start_time": "08:00", "end_time": "16:30"},
        ]
        start, end = get_production_window(date(2026, 10, 5), plant_code="041")
        self.assertIsNotNone(start.tzinfo)
        self.assertIsNotNone(end.tzinfo)
        self.assertEqual(start.tzinfo, ZoneInfo("Asia/Kolkata"))
        self.assertEqual(end.tzinfo, ZoneInfo("Asia/Kolkata"))

    @patch("core.utility.shift_utils.get_active_shifts")
    def test_produces_full_24h_plus_shift_duration(self, mock_active):
        """Window duration must equal 24h regardless of shift start time."""
        mock_active.return_value = [
            {"name": "Shift 1", "start_time": "08:00", "end_time": "16:30"},
        ]
        start, end = get_production_window(date(2026, 10, 5), plant_code="041")
        duration = (end - start).total_seconds()
        self.assertEqual(duration, 86400)

    @patch("core.utility.shift_utils.get_active_shifts")
    def test_fallback_when_no_shifts(self, mock_active):
        """When PMS_shift_config is empty, fallback to 08:00."""
        mock_active.return_value = []
        start, end = get_production_window(date(2026, 10, 5), plant_code="041")
        self.assertEqual(start, datetime(2026, 10, 5, 8, 0, tzinfo=IST))
        self.assertEqual(end, datetime(2026, 10, 6, 8, 0, tzinfo=IST))
