from datetime import date, datetime
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from core.views.hourlyreport import (
    _as_ist_wall,
    _cycle_time_seconds,
    _shift_report_rows,
)

IST = ZoneInfo("Asia/Kolkata")


class HourlyReportCycleTimeTests(TestCase):
    def test_cycle_time_supports_minute_seconds_and_full_time(self):
        self.assertEqual(_cycle_time_seconds("01:30"), 90)
        self.assertEqual(_cycle_time_seconds("00:01:30"), 90)
        self.assertEqual(_cycle_time_seconds("bad"), 0)

    def test_timezone_marked_utc_timestamps_convert_to_ist(self):
        self.assertEqual(
            _as_ist_wall("2026-10-14T11:00:00Z", IST),
            datetime(2026, 10, 14, 16, 30, tzinfo=IST),
        )


class HourlyReportPlanTests(TestCase):
    @patch("core.views.hourlyreport._machine_plan_metadata")
    @patch("core.views.hourlyreport.get_shift_windows_for_report_date")
    @patch("core.views.hourlyreport._get_hourly_data")
    def test_daily_plan_uses_22_5_hours_and_reports_shift_rows(
        self, mock_hourly_data, mock_windows, mock_metadata
    ):
        start = datetime(2026, 10, 13, 8, 0, tzinfo=IST)
        next_day_start = datetime(2026, 10, 14, 8, 0, tzinfo=IST)
        report_windows = [
            ("Shift 1", start, datetime(2026, 10, 13, 16, 30, tzinfo=IST)),
            (
                "Shift 2",
                datetime(2026, 10, 13, 16, 30, tzinfo=IST),
                datetime(2026, 10, 14, 1, 0, tzinfo=IST),
            ),
            (
                "Shift 3",
                datetime(2026, 10, 14, 1, 0, tzinfo=IST),
                next_day_start,
            ),
        ]
        mock_windows.side_effect = lambda report_date, *_args, **_kwargs: (
            report_windows if report_date == date(2026, 10, 13) else []
        )
        mock_metadata.return_value = {
            "MACHINE-1": {
                "part_name": "Part A",
                "part_number": "123",
                "processno": "4",
                "cycle_seconds": 90,
            }
        }
        mock_hourly_data.side_effect = lambda machines, start_utc, *_args: (
            (
                (
                    [{"hour": "2026-10-13 16:00", "MACHINE-1": 7}]
                    if start_utc.astimezone(IST).hour == 16
                    and start_utc.astimezone(IST).minute == 30
                    else []
                ),
                [],
                machines,
            )
        )

        rows, columns = _shift_report_rows(
            db=None,
            plant_code="2400",
            machines=["MACHINE-1"],
            start_ist=start,
            end_ist=next_day_start,
        )

        self.assertEqual(sum(row["planned_qty"] for row in rows), 900)
        self.assertEqual([row["planned_qty"] for row in rows], [319, 319, 262])
        self.assertEqual(rows[0]["hourly_target"], 40)
        self.assertEqual(rows[0]["part_name"], "Part A")
        self.assertEqual(rows[0]["op_no"], "4")
        shift_two_row = next(row for row in rows if row["shift"] == "Shift 2")
        self.assertEqual(shift_two_row["hour_9"], 7)
        self.assertEqual(rows[0]["hour_9"], 0)
        self.assertIn(
            {
                "title": "16:00 – 17:00",
                "field": "hour_9",
                "width": 72,
                "headerWordWrap": True,
                "cssClass": "hourly-time-column",
            },
            columns,
        )

    @patch("core.views.hourlyreport._machine_plan_metadata")
    @patch("core.views.hourlyreport.get_shift_windows_for_report_date")
    @patch("core.views.hourlyreport._get_hourly_data")
    def test_partial_first_hour_of_shift_two_is_not_skipped(
        self, mock_hourly_data, mock_windows, mock_metadata
    ):
        start = datetime(2026, 10, 14, 8, 0, tzinfo=IST)
        end = datetime(2026, 10, 14, 16, 36, tzinfo=IST)
        day_windows = [
            ("Shift 1", start, datetime(2026, 10, 14, 16, 30, tzinfo=IST)),
            (
                "Shift 2",
                datetime(2026, 10, 14, 16, 30, tzinfo=IST),
                datetime(2026, 10, 15, 1, 0, tzinfo=IST),
            ),
            (
                "Shift 3",
                datetime(2026, 10, 15, 1, 0, tzinfo=IST),
                datetime(2026, 10, 15, 8, 0, tzinfo=IST),
            ),
        ]
        mock_windows.side_effect = lambda report_date, *_args, **_kwargs: (
            day_windows if report_date == date(2026, 10, 14) else []
        )
        mock_metadata.return_value = {
            "MACHINE-1": {"cycle_seconds": 90},
        }
        mock_hourly_data.side_effect = lambda machines, start_utc, *_args: (
            (
                (
                    [{"hour": "2026-10-14 16:00", "MACHINE-1": 3}]
                    if start_utc.astimezone(IST).hour == 16
                    and start_utc.astimezone(IST).minute == 30
                    else []
                ),
                [],
                machines,
            )
        )

        rows, columns = _shift_report_rows(
            db=None,
            plant_code="2400",
            machines=["MACHINE-1"],
            start_ist=start,
            end_ist=end,
        )

        shift_two_row = next(row for row in rows if row["shift"] == "Shift 2")
        self.assertEqual(shift_two_row["hour_9"], 3)
        self.assertEqual(shift_two_row["actual_qty"], 3)
        hour_nine = next(column for column in columns if column["field"] == "hour_9")
        self.assertEqual(hour_nine["title"], "16:00 – 17:00")
        self.assertTrue(all(column["headerWordWrap"] for column in columns))
