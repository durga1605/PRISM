"""Tests for plant-specific shift windows from PMS_shift_config."""

from datetime import date, datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from core.utility.shift_utils import get_shift_windows_for_report_date
from core.views.oeereport import get_plant_shift_options

IST = ZoneInfo("Asia/Kolkata")

PALAYAM_SHIFTS = [
    {
        "name": "Shift 1",
        "start_time": "08:00",
        "end_time": "16:40",
        "display_order": 1,
        "is_active": True,
    },
    {
        "name": "Shift 2",
        "start_time": "16:40",
        "end_time": "01:20",
        "display_order": 2,
        "is_active": True,
    },
    {
        "name": "Shift 3",
        "start_time": "01:20",
        "end_time": "08:00",
        "display_order": 3,
        "is_active": True,
    },
]


class ShiftWindowReportDateTests(SimpleTestCase):
    @patch("core.utility.shift_utils.get_active_shifts")
    def test_report_windows_use_configured_clock_times(self, mock_active):
        mock_active.return_value = PALAYAM_SHIFTS
        report_d = date(2026, 8, 20)
        windows = get_shift_windows_for_report_date(report_d, "123")

        expected = [
            (
                "Shift 1",
                datetime(2026, 8, 20, 8, 0, tzinfo=IST),
                datetime(2026, 8, 20, 16, 40, tzinfo=IST),
            ),
            (
                "Shift 2",
                datetime(2026, 8, 20, 16, 40, tzinfo=IST),
                datetime(2026, 8, 21, 1, 20, tzinfo=IST),
            ),
            (
                "Shift 3",
                datetime(2026, 8, 21, 1, 20, tzinfo=IST),
                datetime(2026, 8, 21, 8, 0, tzinfo=IST),
            ),
        ]
        self.assertEqual(windows, expected)


class ShiftReportDateLabelTests(SimpleTestCase):
    @patch(
        "core.oee_report_source.get_active_shifts",
        return_value=[{"name": "Shift 1", "start_time": "08:00"}],
    )
    @patch("core.oee_report_source.get_shift_windows_for_report_date")
    def test_shift_three_uses_start_calendar_date(self, mock_windows, _shifts):
        from core.oee_report_source import _iter_report_shift_windows

        ist = ZoneInfo("Asia/Kolkata")
        mock_windows.side_effect = lambda report_d, plant_code, **_kwargs: {
            date(2026, 8, 19): [
                (
                    "Shift 1",
                    datetime(2026, 8, 19, 8, 0, tzinfo=ist),
                    datetime(2026, 8, 19, 16, 40, tzinfo=ist),
                ),
                (
                    "Shift 2",
                    datetime(2026, 8, 19, 16, 40, tzinfo=ist),
                    datetime(2026, 8, 20, 1, 20, tzinfo=ist),
                ),
                (
                    "Shift 3",
                    datetime(2026, 8, 20, 1, 20, tzinfo=ist),
                    datetime(2026, 8, 20, 8, 0, tzinfo=ist),
                ),
            ],
            date(2026, 8, 20): [
                (
                    "Shift 1",
                    datetime(2026, 8, 20, 8, 0, tzinfo=ist),
                    datetime(2026, 8, 20, 16, 40, tzinfo=ist),
                ),
                (
                    "Shift 2",
                    datetime(2026, 8, 20, 16, 40, tzinfo=ist),
                    datetime(2026, 8, 21, 1, 20, tzinfo=ist),
                ),
            ],
        }.get(report_d, [])

        rows = list(_iter_report_shift_windows("2026-08-19", "2026-08-20", "123"))
        labels = [(row[0], row[1]) for row in rows]

        self.assertIn(("2026-08-19", "Shift 1"), labels)
        self.assertIn(("2026-08-19", "Shift 2"), labels)
        self.assertIn(("2026-08-20", "Shift 3"), labels)
        self.assertNotIn(("2026-08-19", "Shift 3"), labels)
        self.assertEqual(labels.count(("2026-08-20", "Shift 3")), 1)
        _shifts.assert_called_once()


class OEEPlantShiftDropdownTests(SimpleTestCase):
    @patch("core.views.oeereport.get_shift_dropdown_options")
    def test_get_plant_shift_options_uses_saved_plant_times(self, mock_options):
        mock_options.return_value = [
            ("Shift 1", "Shift 1 (08:00 AM – 16:40 PM)"),
            ("Shift 2", "Shift 2 (16:40 PM – 01:20 AM)"),
            ("Shift 3", "Shift 3 (01:20 AM – 08:00 AM)"),
        ]

        options = get_plant_shift_options("123", db=None)

        self.assertEqual(options, mock_options.return_value)
        mock_options.assert_called_once_with("123", db=None)
