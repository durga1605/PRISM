"""Tests for FANUC shift utilities."""

from datetime import date, datetime
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from core.fanuc.utils.shift import get_shift_windows
from core.fanuc.utils.timezone import IST


class GetShiftWindowsTests(TestCase):
    @patch("core.fanuc.utils.shift.get_shift_windows_for_business_day")
    @patch("core.fanuc.utils.shift.get_active_shifts")
    def test_returns_structured_data(self, mock_active, mock_windows):
        """Each shift dict contains name, display_order, start, end, duration_seconds."""
        mock_active.return_value = [
            {
                "name": "Shift 1",
                "start_time": "08:00",
                "end_time": "16:30",
                "display_order": 1,
            },
            {
                "name": "Shift 2",
                "start_time": "16:30",
                "end_time": "01:00",
                "display_order": 2,
            },
            {
                "name": "Shift 3",
                "start_time": "01:00",
                "end_time": "08:00",
                "display_order": 3,
            },
        ]
        mock_windows.return_value = [
            (
                "Shift 1",
                datetime(2026, 10, 5, 8, 0, tzinfo=IST),
                datetime(2026, 10, 5, 16, 30, tzinfo=IST),
            ),
            (
                "Shift 2",
                datetime(2026, 10, 5, 16, 30, tzinfo=IST),
                datetime(2026, 10, 6, 1, 0, tzinfo=IST),
            ),
            (
                "Shift 3",
                datetime(2026, 10, 6, 1, 0, tzinfo=IST),
                datetime(2026, 10, 6, 8, 0, tzinfo=IST),
            ),
        ]

        result = get_shift_windows(date(2026, 10, 5), plant_code="041")

        self.assertEqual(len(result), 3)
        for shift in result:
            self.assertIn("name", shift)
            self.assertIn("display_order", shift)
            self.assertIn("start", shift)
            self.assertIn("end", shift)
            self.assertIn("duration_seconds", shift)

    @patch("core.fanuc.utils.shift.get_shift_windows_for_business_day")
    @patch("core.fanuc.utils.shift.get_active_shifts")
    def test_shift_1_window(self, mock_active, mock_windows):
        """Shift 1: 08:00 → 16:30 on production date."""
        mock_active.return_value = [
            {
                "name": "Shift 1",
                "start_time": "08:00",
                "end_time": "16:30",
                "display_order": 1,
            },
        ]
        mock_windows.return_value = [
            (
                "Shift 1",
                datetime(2026, 10, 5, 8, 0, tzinfo=IST),
                datetime(2026, 10, 5, 16, 30, tzinfo=IST),
            ),
        ]

        result = get_shift_windows(date(2026, 10, 5), plant_code="041")
        self.assertEqual(result[0]["name"], "Shift 1")
        self.assertEqual(result[0]["display_order"], 1)
        self.assertEqual(
            result[0]["start"], datetime(2026, 10, 5, 8, 0, tzinfo=IST).isoformat()
        )
        self.assertEqual(
            result[0]["end"], datetime(2026, 10, 5, 16, 30, tzinfo=IST).isoformat()
        )
        self.assertEqual(result[0]["duration_seconds"], 30600)

    @patch("core.fanuc.utils.shift.get_shift_windows_for_business_day")
    @patch("core.fanuc.utils.shift.get_active_shifts")
    def test_shift_2_crosses_midnight(self, mock_active, mock_windows):
        """Shift 2: 16:30 → 01:00+1d on production date."""
        mock_active.return_value = [
            {
                "name": "Shift 2",
                "start_time": "16:30",
                "end_time": "01:00",
                "display_order": 2,
            },
        ]
        mock_windows.return_value = [
            (
                "Shift 2",
                datetime(2026, 10, 5, 16, 30, tzinfo=IST),
                datetime(2026, 10, 6, 1, 0, tzinfo=IST),
            ),
        ]

        result = get_shift_windows(date(2026, 10, 5), plant_code="041")
        self.assertEqual(
            result[0]["start"], datetime(2026, 10, 5, 16, 30, tzinfo=IST).isoformat()
        )
        self.assertEqual(
            result[0]["end"], datetime(2026, 10, 6, 1, 0, tzinfo=IST).isoformat()
        )
        self.assertEqual(result[0]["duration_seconds"], 30600)

    @patch("core.fanuc.utils.shift.get_shift_windows_for_business_day")
    @patch("core.fanuc.utils.shift.get_active_shifts")
    def test_shift_3_crosses_midnight(self, mock_active, mock_windows):
        """Shift 3: 01:00 → 08:00 on next day."""
        mock_active.return_value = [
            {
                "name": "Shift 3",
                "start_time": "01:00",
                "end_time": "08:00",
                "display_order": 3,
            },
        ]
        mock_windows.return_value = [
            (
                "Shift 3",
                datetime(2026, 10, 6, 1, 0, tzinfo=IST),
                datetime(2026, 10, 6, 8, 0, tzinfo=IST),
            ),
        ]

        result = get_shift_windows(date(2026, 10, 5), plant_code="041")
        self.assertEqual(
            result[0]["start"], datetime(2026, 10, 6, 1, 0, tzinfo=IST).isoformat()
        )
        self.assertEqual(
            result[0]["end"], datetime(2026, 10, 6, 8, 0, tzinfo=IST).isoformat()
        )
        self.assertEqual(result[0]["duration_seconds"], 25200)

    @patch("core.fanuc.utils.shift.get_shift_windows_for_business_day")
    @patch("core.fanuc.utils.shift.get_active_shifts")
    def test_sorted_by_display_order(self, mock_active, mock_windows):
        """Shifts must be sorted by display_order, not DB order."""
        mock_active.return_value = [
            {
                "name": "Shift 3",
                "start_time": "01:00",
                "end_time": "08:00",
                "display_order": 3,
            },
            {
                "name": "Shift 1",
                "start_time": "08:00",
                "end_time": "16:30",
                "display_order": 1,
            },
            {
                "name": "Shift 2",
                "start_time": "16:30",
                "end_time": "01:00",
                "display_order": 2,
            },
        ]
        mock_windows.return_value = [
            (
                "Shift 3",
                datetime(2026, 10, 6, 1, 0, tzinfo=IST),
                datetime(2026, 10, 6, 8, 0, tzinfo=IST),
            ),
            (
                "Shift 1",
                datetime(2026, 10, 5, 8, 0, tzinfo=IST),
                datetime(2026, 10, 5, 16, 30, tzinfo=IST),
            ),
            (
                "Shift 2",
                datetime(2026, 10, 5, 16, 30, tzinfo=IST),
                datetime(2026, 10, 6, 1, 0, tzinfo=IST),
            ),
        ]

        result = get_shift_windows(date(2026, 10, 5), plant_code="041")
        names = [s["name"] for s in result]
        self.assertEqual(names, ["Shift 1", "Shift 2", "Shift 3"])

    def test_none_production_date(self):
        """None production_date returns empty list."""
        result = get_shift_windows(None, plant_code="041")
        self.assertEqual(result, [])

    @patch("core.fanuc.utils.shift.get_shift_windows_for_business_day")
    @patch("core.fanuc.utils.shift.get_active_shifts")
    def test_empty_shifts_returns_empty(self, mock_active, mock_windows):
        """If no shifts configured, return empty list."""
        mock_active.return_value = []
        mock_windows.return_value = []

        result = get_shift_windows(date(2026, 10, 5), plant_code="041")
        self.assertEqual(result, [])

    @patch("core.fanuc.utils.shift.get_shift_windows_for_business_day")
    @patch("core.fanuc.utils.shift.get_active_shifts")
    def test_dynamic_shift_times(self, mock_active, mock_windows):
        """If shift times change in DB, the output must reflect them."""
        mock_active.return_value = [
            {
                "name": "Shift 1",
                "start_time": "07:00",
                "end_time": "15:00",
                "display_order": 1,
            },
        ]
        mock_windows.return_value = [
            (
                "Shift 1",
                datetime(2026, 10, 5, 7, 0, tzinfo=IST),
                datetime(2026, 10, 5, 15, 0, tzinfo=IST),
            ),
        ]

        result = get_shift_windows(date(2026, 10, 5), plant_code="041")
        self.assertEqual(
            result[0]["start"], datetime(2026, 10, 5, 7, 0, tzinfo=IST).isoformat()
        )
        self.assertEqual(
            result[0]["end"], datetime(2026, 10, 5, 15, 0, tzinfo=IST).isoformat()
        )
