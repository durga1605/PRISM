import json
from datetime import date, datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from django.test import RequestFactory

from core.views.hourlyreport import (
    _as_ist_wall,
    _build_machine_metadata,
    _cycle_time_seconds,
    _get_hourly_data,
    _hourly_chart_buckets,
    _scoped_machines,
    _shift_report_rows,
    _trace_part_and_machine_options,
    hourly_chart_data_api,
    hourly_report_page,
)

IST = ZoneInfo("Asia/Kolkata")


class _MongoCursor(list):
    def sort(self, *_args, **_kwargs):
        return self

    def limit(self, _limit):
        return self

    def max_time_ms(self, _timeout):
        return self


class _MongoCollection:
    def __init__(self, documents):
        self.documents = documents

    def find(self, *_args, **_kwargs):
        return _MongoCursor(self.documents)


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


class HourlyReportMachineOptionsTests(TestCase):
    @patch("core.views.hourlyreport._get_machines", return_value=["Machine A"])
    @patch(
        "core.views.hourlyreport._machines_by_cell_name_match",
        return_value=[],
    )
    @patch("core.views.hourlyreport._machines_by_cell_ids", return_value=[])
    @patch("core.views.hourlyreport._cells_for_project", return_value=["CELL-1"])
    def test_empty_project_cell_match_falls_back_to_all_machines(
        self, _cells, _by_cell, _by_name, _all_machines
    ):
        request = type("Request", (), {"session": {"selected_project": "Project A"}})()

        self.assertEqual(_scoped_machines(db=None, request=request), ["Machine A"])

    @patch("core.views.hourlyreport.render")
    @patch("core.views.hourlyreport._get_machines")
    @patch("core.views.hourlyreport._scoped_machines", return_value=["KM-BN-01"])
    @patch("core.views.hourlyreport.get_db_connection_machine")
    def test_page_passes_master_machines_for_dropdown(
        self, get_db, _scoped_machines, get_machines, render
    ):
        machine_names = [
            "KM-BN-01",
            "KM-BP-03",
            "KM-GR-05",
            "KM-RT-03",
            "KM-TU-13",
            "KM-TU-16",
            "KM-TU-17",
            "KM-TU-20",
            "KM-TU-22",
        ]
        get_machines.return_value = machine_names
        request = RequestFactory().get("/hourly-report/")
        request.session = {"user_id": "test-user", "plant_code": "123"}

        hourly_report_page(request)

        context = render.call_args.args[2]
        self.assertEqual(context["all_machines"], machine_names)
        self.assertEqual(context["machines"], ["KM-BN-01"])


class HourlyReportPlanTests(TestCase):
    @patch(
        "core.views.hourlyreport._build_machine_metadata",
        return_value=({}, {}),
    )
    @patch("core.views.hourlyreport._machine_plan_metadata")
    @patch("core.views.hourlyreport.get_shift_windows_for_report_date")
    @patch("core.views.hourlyreport._get_hourly_data")
    def test_daily_plan_uses_22_5_hours_and_reports_shift_rows(
        self, mock_hourly_data, mock_windows, mock_metadata, mock_machine_metadata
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
        mock_machine_metadata.assert_called_once_with(None, ["MACHINE-1"])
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

    @patch(
        "core.views.hourlyreport._build_machine_metadata",
        return_value=({}, {}),
    )
    @patch("core.views.hourlyreport._machine_plan_metadata")
    @patch("core.views.hourlyreport.get_shift_windows_for_report_date")
    @patch("core.views.hourlyreport._get_hourly_data")
    def test_partial_first_hour_of_shift_two_is_not_skipped(
        self, mock_hourly_data, mock_windows, mock_metadata, _mock_machine_metadata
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


class HourlyChartApiTests(TestCase):
    @patch("core.views.hourlyreport._timestamp_convention", return_value="local")
    def test_part_machine_options_come_from_trace_not_machine_master(
        self, _timestamp_convention
    ):
        start = datetime(2026, 10, 27, 8)
        end = datetime(2026, 10, 28, 8)

        machine_master = MagicMock()
        machine_master.distinct.return_value = [
            "KM-TU-16",
            "KM-TU-30",
            "KM-OTHER",
        ]
        trace_collection = MagicMock()
        trace_collection.distinct.return_value = ["PMD3841"]
        trace_collection.find.return_value = [
            {"machine_id": "MACHINE-16"},
            {"machine_name": "KM-TU-30"},
            {"machine_id": "KM-MANUAL"},
        ]
        db = {
            "PMS_machine_info": machine_master,
            "PCB_Trace": trace_collection,
        }

        alias = {
            "MACHINE-16": "KM-TU-16",
            "KM-TU-16": "KM-TU-16",
            "KM-TU-30": "KM-TU-30",
            "KM-MANUAL": "KM-MANUAL",
        }
        categories = {
            "KM-TU-16": "fanuc",
            "KM-TU-30": "mbd",
            "KM-MANUAL": "manual",
        }
        with (
            patch(
                "core.views.hourlyreport._get_machines",
                return_value=["KM-TU-16", "KM-TU-30", "KM-OTHER"],
            ),
            patch(
                "core.views.hourlyreport._build_machine_metadata",
                return_value=(alias, categories),
            ),
        ):
            part_numbers, selected_part, machine_options = (
                _trace_part_and_machine_options(
                    db,
                    "001",
                    ["KM-TU-16"],
                    "PMD3841",
                    start,
                    end,
                    [],
                )
            )

        self.assertEqual(part_numbers, ["PMD3841"])
        self.assertEqual(selected_part, "PMD3841")
        self.assertEqual(machine_options, ["KM-TU-16", "KM-TU-30"])

    @patch(
        "core.views.hourlyreport._build_machine_metadata",
        return_value=(
            {
                "KM-LM-04": "KM-LM-04",
                "MACHINE-004": "KM-LM-04",
            },
            {"KM-LM-04": "fanuc_focas"},
        ),
    )
    @patch("core.views.hourlyreport._timestamp_convention", return_value="local")
    def test_part_options_use_date_window_independent_of_machine_scope(
        self, _timestamp_convention, _machine_metadata
    ):
        start = datetime(2026, 10, 27, 8)
        end = datetime(2026, 10, 28, 8)
        trace_collection = MagicMock()
        trace_collection.distinct.return_value = [
            "PN-200",
            " PN-100 ",
            "",
            None,
            "PN-200",
        ]
        trace_collection.find.return_value = [{"machine_id": "MACHINE-004"}]
        db = {
            "PMS_machine_info": MagicMock(),
            "PCB_Trace": trace_collection,
        }

        part_numbers, selected_part, machine_options = _trace_part_and_machine_options(
            db,
            "001",
            ["KM-LM-04"],
            "PN-200",
            start,
            end,
            [],
        )

        self.assertEqual(part_numbers, ["PN-100", "PN-200"])
        self.assertEqual(selected_part, "PN-200")
        self.assertEqual(machine_options, ["KM-LM-04"])
        self.assertEqual(
            trace_collection.distinct.call_args.args,
            (
                "part_name",
                {
                    "timestamp": {"$gte": start, "$lt": end},
                    "flag": {"$in": [0, 1, None, "0", "1"]},
                },
            ),
        )
        self.assertEqual(
            trace_collection.find.call_args.args,
            (
                {
                    "timestamp": {"$gte": start, "$lt": end},
                    "flag": {"$in": [0, 1, None, "0", "1"]},
                    "part_name": "PN-200",
                },
                {"_id": 0, "machine_id": 1, "machine_name": 1},
            ),
        )

    def test_current_hour_bucket_uses_ceiling_at_partial_and_exact_hours(self):
        start = datetime(2026, 10, 27, 8)
        end = datetime(2026, 10, 28, 8)

        for now, expected_last in (
            (datetime(2026, 10, 27, 12, 53), "12–13"),
            (datetime(2026, 10, 27, 12, 1), "12–13"),
            (datetime(2026, 10, 27, 13, 0), "13–14"),
        ):
            with self.subTest(now=now):
                labels, actual_end = _hourly_chart_buckets(start, end, now.date(), now)
                self.assertEqual(labels[-1], expected_last)
                self.assertEqual(actual_end, now)
                self.assertNotIn(
                    f"{(now.hour + 1) % 24:02d}–{(now.hour + 2) % 24:02d}",
                    labels,
                )

    def test_historical_and_overnight_windows_keep_partial_hour_boundaries(self):
        labels, actual_end = _hourly_chart_buckets(
            datetime(2026, 10, 14, 23, 30),
            datetime(2026, 10, 15, 1, 15),
            date(2026, 10, 14),
            datetime(2026, 10, 27, 12, 53),
        )

        self.assertEqual(labels, ["23–00", "00–01", "01–02"])
        self.assertEqual(actual_end, datetime(2026, 10, 15, 1, 15))

    def test_today_before_shift_start_has_no_elapsed_hour_buckets(self):
        labels, actual_end = _hourly_chart_buckets(
            datetime(2026, 10, 27, 16, 30),
            datetime(2026, 10, 28, 1),
            date(2026, 10, 27),
            datetime(2026, 10, 27, 12, 53),
        )

        self.assertEqual(labels, [])
        self.assertEqual(actual_end, datetime(2026, 10, 27, 12, 53))

    def test_exact_shift_start_includes_its_current_hour_bucket(self):
        labels, actual_end = _hourly_chart_buckets(
            datetime(2026, 10, 27, 13),
            datetime(2026, 10, 27, 21),
            date(2026, 10, 27),
            datetime(2026, 10, 27, 13),
        )

        self.assertEqual(labels, ["13–14"])
        self.assertEqual(actual_end, datetime(2026, 10, 27, 13))

    def test_active_overnight_production_period_stops_at_current_time(self):
        labels, actual_end = _hourly_chart_buckets(
            datetime(2026, 10, 27, 16),
            datetime(2026, 10, 28, 1),
            date(2026, 10, 27),
            datetime(2026, 10, 28, 0, 53),
        )

        self.assertEqual(labels[-1], "00–01")
        self.assertEqual(actual_end, datetime(2026, 10, 28, 0, 53))

    def test_api_uses_configured_overnight_shift_windows(self):
        machine_master = MagicMock()
        machine_master.find.return_value = [
            {
                "machine_name": "KM-LM-04",
                "machine_id": "MACHINE-004",
                "category": "FANUC Focus",
            }
        ]
        trace_collection = MagicMock()
        trace_collection.find.return_value = []
        db = {"PMS_machine_info": machine_master, "PCB_Trace": trace_collection}
        shifts = [
            {
                "name": "Shift 1",
                "display_order": 1,
                "start_time": "08:00",
                "end_time": "16:00",
            },
            {
                "name": "Shift 2",
                "display_order": 2,
                "start_time": "16:00",
                "end_time": "00:00",
            },
            {
                "name": "Shift 3",
                "display_order": 3,
                "start_time": "00:00",
                "end_time": "08:00",
            },
        ]

        with (
            patch("core.views.hourlyreport.get_db_connection_machine", return_value=db),
            patch(
                "core.views.hourlyreport._scoped_machines",
                return_value=["KM-LM-04"],
            ),
            patch(
                "core.views.hourlyreport._configured_working_shifts",
                return_value=shifts,
            ),
            patch(
                "core.views.hourlyreport._get_hourly_data",
                return_value=([], [], []),
            ) as hourly_data,
        ):
            for shift, expected_start, expected_end, interval_count in (
                (
                    "1",
                    datetime(2026, 10, 14, 8),
                    datetime(2026, 10, 14, 16),
                    8,
                ),
                (
                    "2",
                    datetime(2026, 10, 14, 16),
                    datetime(2026, 10, 15, 0),
                    8,
                ),
                (
                    "3",
                    datetime(2026, 10, 15, 0),
                    datetime(2026, 10, 15, 8),
                    8,
                ),
                (
                    "fullday",
                    datetime(2026, 10, 14, 8),
                    datetime(2026, 10, 15, 8),
                    24,
                ),
            ):
                with self.subTest(shift=shift):
                    request = RequestFactory().get(
                        "/machine_dashboard/api/hourly-chart/",
                        {
                            "machine": "KM-LM-04",
                            "date": "2026-10-14",
                            "shift": shift,
                        },
                        HTTP_ACCEPT="application/json",
                    )
                    request.session = {
                        "user_id": "test-user",
                        "plant_code": "001",
                    }
                    response = hourly_chart_data_api(request)
                    self.assertEqual(response.status_code, 200)
                    payload = json.loads(response.content)
                    self.assertEqual(payload["categories"], [])
                    self.assertEqual(
                        payload["time_intervals"],
                        [
                            f"{(expected_start + timedelta(hours=index)).hour:02d}–"
                            f"{(expected_start + timedelta(hours=index + 1)).hour:02d}"
                            for index in range(interval_count)
                        ],
                    )
                    self.assertEqual(payload["source_collection"], "machine_data")
                    self.assertEqual(payload["machine_category"], "fanuc_focas")
                    query_start, query_end = hourly_data.call_args.args[1:3]
                    self.assertEqual(
                        query_start.astimezone(IST).replace(tzinfo=None),
                        expected_start,
                    )
                    self.assertEqual(
                        query_end.astimezone(IST).replace(tzinfo=None),
                        expected_end,
                    )

    def test_hourly_chart_returns_collection_routed_hourly_counts(self):
        machine_master = MagicMock()
        machine_master.find.return_value = [
            {
                "machine_name": "KM-LM-04",
                "machine_id": "MACHINE-004",
                "category": "FANUC",
            },
            {
                "machine_name": "KM-VP-06",
                "machine_id": "MACHINE-006",
                "category": "FANUC",
            },
        ]
        trace_collection = MagicMock()
        trace_collection.find.return_value = [
            {
                "_id": "event-1",
                "timestamp": datetime(2026, 10, 14, 9, 15),
                "machine_id": "MACHINE-004",
                "part_name": "PN-100",
                "work_order_count": 4,
                "operator_id": "operator-1",
                "flag": 1,
            },
            {
                "_id": "event-2",
                "timestamp": datetime(2026, 10, 14, 9, 45),
                "machine_id": "MACHINE-004",
                "part_name": "PN-100",
                "work_order_count": 3,
                "operator_id": "operator-1",
                "flag": 1,
            },
            {
                "_id": "event-3",
                "timestamp": datetime(2026, 10, 14, 10, 15),
                "machine_id": "MACHINE-004",
                "part_name": "PN-300",
                "work_order_count": 2,
                "flag": 1,
            },
            {
                "_id": "event-4",
                "timestamp": datetime(2026, 10, 14, 10, 25),
                "machine_id": "MACHINE-006",
                "part_name": "PN-200",
                "work_order_count": 5,
                "flag": 1,
            },
        ]
        db = {
            "PMS_machine_info": machine_master,
            "PCB_Trace": trace_collection,
        }
        shifts = [
            {
                "name": "Shift 1",
                "display_order": 1,
                "start_time": "08:00",
                "end_time": "16:00",
            },
            {
                "name": "Shift 2",
                "display_order": 2,
                "start_time": "16:00",
                "end_time": "00:00",
            },
            {
                "name": "Shift 3",
                "display_order": 3,
                "start_time": "00:00",
                "end_time": "08:00",
            },
        ]
        request = RequestFactory().get(
            "/machine_dashboard/api/hourly-chart/",
            {
                "machine": "KM-LM-04",
                "date": "2026-10-14",
                "shift": "fullday",
                "part_number": "PN-100",
            },
            HTTP_ACCEPT="application/json",
        )
        request.session = {"user_id": "test-user", "plant_code": "001"}

        with (
            patch("core.views.hourlyreport.get_db_connection_machine", return_value=db),
            patch(
                "core.views.hourlyreport._scoped_machines",
                return_value=["KM-LM-04", "KM-VP-06"],
            ),
            patch(
                "core.views.hourlyreport._configured_working_shifts",
                return_value=shifts,
            ),
            patch(
                "core.views.hourlyreport._get_hourly_data",
                return_value=(
                    [
                        {"hour": "2026-10-14 09:00", "KM-LM-04": 7},
                        {"hour": "2026-10-14 10:00", "KM-LM-04": 2},
                    ],
                    [],
                    ["KM-LM-04"],
                ),
            ),
        ):
            response = hourly_chart_data_api(request)

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload["machine"], "KM-LM-04")
        self.assertEqual(payload["part_number"], "")
        self.assertEqual(payload["part_numbers"], [])
        self.assertEqual(payload["source_collection"], "mtlink_data")
        self.assertEqual(payload["machine_options"], ["KM-LM-04", "KM-VP-06"])
        self.assertEqual(payload["categories"][0], "08–09")
        self.assertEqual(payload["categories"][-1], "07–08")
        self.assertEqual(payload["values"][1], 7)
        self.assertEqual(payload["total_count"], 9)
        self.assertFalse(payload["operator_data_available"])
        self.assertEqual(len(payload["categories"]), 24)
        self.assertEqual(
            payload["shift_options"],
            [
                {"value": "fullday", "text": "Full Day"},
                {"value": "1", "text": "Shift 1 (08:00-16:00)"},
                {"value": "2", "text": "Shift 2 (16:00-00:00)"},
                {"value": "3", "text": "Shift 3 (00:00-08:00)"},
            ],
        )
        request = RequestFactory().get(
            "/machine_dashboard/api/hourly-chart/",
            {
                "machine": "KM-LM-04",
                "date": "2026-10-14",
                "shift": "fullday",
                "part_number": "PN-200",
                "changed_filter": "part",
            },
            HTTP_ACCEPT="application/json",
        )
        request.session = {"user_id": "test-user", "plant_code": "001"}
        with (
            patch("core.views.hourlyreport.get_db_connection_machine", return_value=db),
            patch(
                "core.views.hourlyreport._scoped_machines",
                return_value=["KM-LM-04", "KM-VP-06"],
            ),
            patch(
                "core.views.hourlyreport._configured_working_shifts",
                return_value=shifts,
            ),
            patch(
                "core.views.hourlyreport._get_hourly_data",
                return_value=(
                    [{"hour": "2026-10-14 10:00", "KM-LM-04": 5}],
                    [],
                    ["KM-LM-04"],
                ),
            ),
        ):
            response = hourly_chart_data_api(request)

        payload = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["machine"], "KM-LM-04")
        self.assertEqual(payload["machine_options"], ["KM-LM-04", "KM-VP-06"])
        self.assertEqual(payload["part_number"], "")
        self.assertEqual(payload["categories"][2], "10–11")
        self.assertEqual(payload["values"][2], 5)

    def test_multi_machine_chart_matches_sum_of_individual_machine_counts(self):
        production_day = datetime.now(IST).date() - timedelta(days=2)
        production_day_key = production_day.strftime("%Y-%m-%d")
        machines = ["KM-FANUC-01", "KM-MBD-01", "KM-FOCAS-01"]
        counts_by_machine = {
            machines[0]: {
                f"{production_day_key} 09:00": 4,
                f"{production_day_key} 10:00": 2,
            },
            machines[1]: {
                f"{production_day_key} 09:00": 3,
                f"{production_day_key} 10:00": 5,
            },
            machines[2]: {
                f"{production_day_key} 09:00": 6,
                f"{production_day_key} 10:00": 1,
            },
        }
        machine_master = MagicMock()
        machine_master.find.return_value = [
            {"machine_name": machines[0], "category": "FANUC"},
            {"machine_name": machines[1], "category": "MBD"},
            {"machine_name": machines[2], "category": "FANUC Focus"},
        ]
        db = {"PMS_machine_info": machine_master}
        shifts = [
            {
                "name": "Shift 1",
                "display_order": 1,
                "start_time": "08:00",
                "end_time": "16:00",
            },
            {
                "name": "Shift 2",
                "display_order": 2,
                "start_time": "16:00",
                "end_time": "00:00",
            },
            {
                "name": "Shift 3",
                "display_order": 3,
                "start_time": "00:00",
                "end_time": "08:00",
            },
        ]
        rows_by_hour = sorted(
            {hour for counts in counts_by_machine.values() for hour in counts}
        )

        def hourly_data(selected_machines, *_args):
            return (
                [
                    {
                        "hour": hour,
                        **{
                            machine: counts_by_machine[machine].get(hour, 0)
                            for machine in selected_machines
                        },
                    }
                    for hour in rows_by_hour
                ],
                rows_by_hour,
                selected_machines,
            )

        def request_for(selected_machines):
            machine_query = "&".join(
                f"machine={machine}" for machine in selected_machines
            )
            request = RequestFactory().get(
                "/machine_dashboard/api/hourly-chart/"
                f"?{machine_query}&date={production_day_key}&shift=fullday"
                "&part_number=PN-100&changed_filter=filter"
            )
            request.session = {"user_id": "test-user", "plant_code": "001"}
            return request

        with (
            patch("core.views.hourlyreport.get_db_connection_machine", return_value=db),
            patch(
                "core.views.hourlyreport._scoped_machines",
                return_value=machines,
            ),
            patch(
                "core.views.hourlyreport._configured_working_shifts",
                return_value=shifts,
            ),
            patch(
                "core.views.hourlyreport._trace_part_and_machine_options",
                return_value=(["PN-100"], "PN-100", machines),
            ),
            patch(
                "core.views.hourlyreport._get_hourly_data",
                side_effect=hourly_data,
            ) as aggregate,
        ):
            individual_payloads = []
            for machine in machines:
                response = hourly_chart_data_api(request_for([machine]))
                self.assertEqual(response.status_code, 200)
                individual_payloads.append(json.loads(response.content))

            combined_response = hourly_chart_data_api(request_for(machines))
            removed_machine_response = hourly_chart_data_api(
                request_for([machines[0], machines[2]])
            )

        self.assertEqual(combined_response.status_code, 200)
        combined_payload = json.loads(combined_response.content)
        self.assertEqual(
            combined_payload["values"],
            [
                sum(payload["values"][index] for payload in individual_payloads)
                for index in range(len(combined_payload["values"]))
            ],
        )
        self.assertEqual(
            combined_payload["total_count"],
            sum(payload["total_count"] for payload in individual_payloads),
        )
        self.assertEqual(individual_payloads[0]["values"][1:3], [4, 2])
        self.assertEqual(individual_payloads[1]["values"][1:3], [3, 5])
        self.assertEqual(individual_payloads[2]["values"][1:3], [6, 1])
        self.assertEqual(combined_payload["values"][1:3], [13, 8])
        self.assertEqual(
            [combined_payload["machine_values"][machine][1:3] for machine in machines],
            [[4, 2], [3, 5], [6, 1]],
        )
        self.assertEqual(aggregate.call_args_list[3].args[0], machines)

        self.assertEqual(removed_machine_response.status_code, 200)
        removed_machine_payload = json.loads(removed_machine_response.content)
        self.assertEqual(removed_machine_payload["values"][1:3], [10, 3])
        self.assertEqual(
            removed_machine_payload["total_count"],
            individual_payloads[0]["total_count"]
            + individual_payloads[2]["total_count"],
        )
        self.assertEqual(
            aggregate.call_args_list[4].args[0], [machines[0], machines[2]]
        )

    def test_selected_part_filters_machines_but_counts_use_machine_category(self):
        machines = [
            {
                "machine_name": "KM-LM-04",
                "machine_id": "MACHINE-004",
                "category": "FANUC",
            },
            {
                "machine_name": "KM-VP-06",
                "machine_id": "MACHINE-006",
                "category": "FANUC Focus",
            },
        ]
        machine_master = MagicMock()
        machine_master.find.return_value = machines
        trace_collection = MagicMock()

        def distinct(field, query):
            if field == "part_name":
                return ["PN-200", "PN-100", " ", None]
            if query.get("part_name") == "PN-100" and field == "machine_id":
                return ["MACHINE-004"]
            return []

        trace_collection.distinct.side_effect = distinct
        trace_collection.find.return_value = [{"machine_id": "MACHINE-004"}]
        db = {"PMS_machine_info": machine_master, "PCB_Trace": trace_collection}
        request = RequestFactory().get(
            "/machine_dashboard/api/hourly-chart/",
            {
                "machine": "KM-VP-06",
                "part_number": "PN-100",
                "date": "2026-10-14",
                "shift": "fullday",
            },
        )
        request.session = {"user_id": "test-user", "plant_code": "001"}

        with (
            patch("core.views.hourlyreport.get_db_connection_machine", return_value=db),
            patch(
                "core.views.hourlyreport._scoped_machines",
                return_value=["KM-LM-04", "KM-VP-06"],
            ),
            patch(
                "core.views.hourlyreport._configured_working_shifts",
                return_value=[
                    {
                        "name": "Shift 1",
                        "display_order": 1,
                        "start_time": "08:00",
                        "end_time": "16:00",
                    },
                    {
                        "name": "Shift 2",
                        "display_order": 2,
                        "start_time": "16:00",
                        "end_time": "00:00",
                    },
                    {
                        "name": "Shift 3",
                        "display_order": 3,
                        "start_time": "00:00",
                        "end_time": "08:00",
                    },
                ],
            ),
            patch(
                "core.views.hourlyreport._get_production_data",
                return_value=[
                    {
                        "part_name": "PN-100",
                        "_canonical_machine": "KM-LM-04",
                    },
                    {
                        "part_name": "PN-200",
                        "_canonical_machine": "KM-VP-06",
                    },
                ],
            ),
            patch(
                "core.views.hourlyreport._get_hourly_data",
                return_value=(
                    [{"hour": "2026-10-14 09:00", "KM-LM-04": 6}],
                    [],
                    ["KM-LM-04"],
                ),
            ) as hourly_data,
        ):
            response = hourly_chart_data_api(request)

        payload = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["part_numbers"], ["PN-100", "PN-200"])
        self.assertEqual(payload["part_number"], "PN-100")
        self.assertEqual(payload["machine_options"], ["KM-LM-04"])
        self.assertEqual(payload["machine"], "KM-LM-04")
        self.assertEqual(payload["source_collection"], "mtlink_data")
        self.assertEqual(payload["values"][1], 6)
        self.assertEqual(payload["total_count"], 6)
        self.assertEqual(hourly_data.call_args.args[0], ["KM-LM-04"])
        self.assertEqual(trace_collection.find.call_args.args[0]["part_name"], "PN-100")

    def test_date_refresh_reloads_part_and_machine_options(self):
        machine_master = MagicMock()
        machine_master.find.return_value = [
            {"machine_name": "KM-LM-04", "category": "FANUC"}
        ]
        trace_collection = MagicMock()
        db = {"PMS_machine_info": machine_master, "PCB_Trace": trace_collection}
        request = RequestFactory().get(
            "/machine_dashboard/api/hourly-chart/",
            {
                "machine": "KM-LM-04",
                "part_number": "PN-100",
                "date": "2026-10-14",
                "shift": "fullday",
                "changed_filter": "date",
            },
        )
        request.session = {"user_id": "test-user", "plant_code": "001"}

        with (
            patch("core.views.hourlyreport.get_db_connection_machine", return_value=db),
            patch(
                "core.views.hourlyreport._scoped_machines",
                return_value=["KM-LM-04"],
            ),
            patch(
                "core.views.hourlyreport._configured_working_shifts",
                return_value=[
                    {
                        "name": "Shift 1",
                        "display_order": 1,
                        "start_time": "08:00",
                        "end_time": "16:00",
                    },
                    {
                        "name": "Shift 2",
                        "display_order": 2,
                        "start_time": "16:00",
                        "end_time": "00:00",
                    },
                    {
                        "name": "Shift 3",
                        "display_order": 3,
                        "start_time": "00:00",
                        "end_time": "08:00",
                    },
                ],
            ),
            patch(
                "core.views.hourlyreport._get_hourly_data",
                return_value=([], [], ["KM-LM-04"]),
            ) as hourly_data,
        ):
            response = hourly_chart_data_api(request)

        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload["machine"], "KM-LM-04")
        self.assertEqual(payload["part_numbers"], [])
        self.assertEqual(payload["machine_options"], ["KM-LM-04"])
        trace_collection.distinct.assert_called_once()
        self.assertEqual(hourly_data.call_args.args[0], ["KM-LM-04"])

    def test_hourly_report_routes_each_category_to_its_mapped_collection(self):
        machines = ["FANUC-1", "FOCUS-1", "MBD-1"]
        start = datetime(2026, 10, 14, 8, tzinfo=IST).astimezone(timezone.utc)
        end = datetime(2026, 10, 14, 9, tzinfo=IST).astimezone(timezone.utc)

        with (
            patch("core.views.hourlyreport.cache.get", return_value=None),
            patch("core.views.hourlyreport.cache.set"),
            patch(
                "core.views.hourlyreport._get_hourly_from_mtlink_data",
                return_value={"FANUC-1": {}},
            ) as mtlink,
            patch(
                "core.views.hourlyreport._get_hourly_from_machine_data",
                return_value={"FOCUS-1": {}},
            ) as machine_data,
            patch(
                "core.views.hourlyreport._get_hourly_from_mbd",
                return_value={"MBD-1": {}},
            ) as mbd,
        ):
            _get_hourly_data(
                machines,
                start,
                end,
                {},
                IST,
                (
                    {},
                    {
                        "FANUC-1": "fanuc",
                        "FOCUS-1": "fanuc_focas",
                        "MBD-1": "mbd",
                    },
                ),
            )

        self.assertEqual(mtlink.call_args.args[0], ["FANUC-1"])
        self.assertEqual(machine_data.call_args.args[0], ["FOCUS-1"])
        self.assertEqual(mbd.call_args.args[0], ["MBD-1"])

    def test_machine_metadata_combines_aliases_and_categories_in_one_query(self):
        machine_master = MagicMock()
        machine_master.find.return_value = [
            {
                "machine_name": "KM-01",
                "machine_id": "MACHINE-001",
                "serial_number": "SERIAL-001",
                "cell_id": "CELL-1",
                "category": "FANUC Focus",
            }
        ]

        alias, categories = _build_machine_metadata(
            {"PMS_machine_info": machine_master}, ["KM-01"]
        )

        machine_master.find.assert_called_once_with(
            {"machine_name": {"$in": ["KM-01"]}},
            {
                "machine_name": 1,
                "category": 1,
                "machine_id": 1,
                "serial_number": 1,
                "cell_id": 1,
            },
        )
        self.assertEqual(categories, {"KM-01": "fanuc_focas"})
        self.assertEqual(alias["MACHINE-001"], "KM-01")
        self.assertEqual(alias["SERIAL-001"], "KM-01")
        self.assertEqual(alias["CELL-1"], "KM-01")

    @patch("core.views.hourlyreport.cache.get", return_value=None)
    @patch("core.views.hourlyreport.cache.set")
    @patch(
        "core.views.hourlyreport._get_hourly_from_mtlink_data",
        return_value={"KM-01": {}},
    )
    def test_hourly_aggregation_reuses_supplied_machine_metadata(
        self, _mtlink, _cache_set, _cache_get
    ):
        machine_master = MagicMock()
        start = datetime(2026, 10, 14, 8, tzinfo=IST).astimezone(timezone.utc)
        end = datetime(2026, 10, 14, 9, tzinfo=IST).astimezone(timezone.utc)

        _get_hourly_data(
            ["KM-01"],
            start,
            end,
            {"PMS_machine_info": machine_master},
            IST,
            (
                {"KM-01": "KM-01"},
                {"KM-01": "fanuc"},
            ),
        )

        machine_master.find.assert_not_called()


class HourlyCollectionAggregationTests(TestCase):
    def test_fanuc_uses_completed_count_events_and_deduplicates(self):
        from core.views.hourlyreport import _get_hourly_from_mtlink_data

        start = datetime(2026, 10, 14, 8, tzinfo=IST)
        end = datetime(2026, 10, 14, 11, tzinfo=IST)
        docs = [
            {
                "_id": "event-1",
                "machine": "MACHINE-1",
                "source": "PartCounter",
                "status": "completed",
                "count": 1,
                "start": "2026-10-14T09:10:00+05:30",
                "updated_at": "2026-10-14T09:11:00+05:30",
            },
            {
                "_id": "event-1-copy",
                "event_key": "event-1",
                "machine": "MACHINE-1",
                "source": "PartCounter",
                "status": "completed",
                "count": 1,
                "start": "2026-10-14T09:10:00+05:30",
                "updated_at": "2026-10-14T09:12:00+05:30",
            },
            {
                "_id": "event-2",
                "machine": "MACHINE-1",
                "source": "PartCounter",
                "status": "open",
                "count": 4,
                "start": "2026-10-14T09:20:00+05:30",
            },
            {
                "_id": "event-3",
                "machine": "MACHINE-1",
                "source": "PartCounter",
                "status": "completed",
                "count": 2,
                "start": "2026-10-14T10:20:00+05:30",
            },
        ]
        result = _get_hourly_from_mtlink_data(
            ["KM-TU-16"],
            start.astimezone(timezone.utc),
            end.astimezone(timezone.utc),
            IST,
            {"mtlink_data": _MongoCollection(docs)},
            {"MACHINE-1": "KM-TU-16"},
        )

        self.assertEqual(
            result["KM-TU-16"],
            {
                "2026-10-14 09:00": 1,
                "2026-10-14 10:00": 2,
            },
        )

    def test_fanuc_cumulative_counter_fallback_handles_resets(self):
        from core.views.hourlyreport import _get_hourly_from_mtlink_data

        start = datetime(2026, 10, 14, 8, tzinfo=IST)
        end = datetime(2026, 10, 14, 11, tzinfo=IST)
        counter_docs = [
            {
                "machine_name": "KM-TU-13",
                "timestamp": "2026-10-14T07:00:00+05:30",
                "total_part_count": 100,
            },
            {
                "machine_name": "KM-TU-13",
                "timestamp": "2026-10-14T08:30:00+05:30",
                "total_part_count": 105,
            },
            {
                "machine_name": "KM-TU-13",
                "timestamp": "2026-10-14T09:30:00+05:30",
                "total_part_count": 2,
            },
        ]
        collection = MagicMock()
        collection.find.side_effect = [
            _MongoCursor([]),
            _MongoCursor(counter_docs),
        ]
        result = _get_hourly_from_mtlink_data(
            ["KM-TU-13"],
            start.astimezone(timezone.utc),
            end.astimezone(timezone.utc),
            IST,
            {"mtlink_data": collection},
            {"KM-TU-13": "KM-TU-13"},
        )

        self.assertEqual(
            result["KM-TU-13"],
            {"2026-10-14 08:00": 5, "2026-10-14 09:00": 2},
        )

    def test_mbd_counter_uses_baseline_and_handles_reset(self):
        from core.views.hourlyreport import _get_hourly_from_mbd

        start = datetime(2026, 10, 14, 8, tzinfo=IST)
        end = datetime(2026, 10, 14, 11, tzinfo=IST)
        docs = [
            {
                "source": "KM-BN-01",
                "tag": "TOTAL PART COUNT",
                "timestamp": datetime(2026, 10, 14, 7, 0, tzinfo=IST),
                "value": 100,
            },
            {
                "source": "KM-BN-01",
                "tag": "TOTAL PART COUNT",
                "timestamp": datetime(2026, 10, 14, 8, 30, tzinfo=IST),
                "value": 105,
            },
            {
                "source": "KM-BN-01",
                "tag": "TOTAL PART COUNT",
                "timestamp": datetime(2026, 10, 14, 9, 15, tzinfo=IST),
                "value": 2,
            },
            {
                "source": "KM-BN-01",
                "tag": "TOTAL PART COUNT",
                "timestamp": datetime(2026, 10, 14, 10, 15, tzinfo=IST),
                "value": 6,
            },
        ]
        result = _get_hourly_from_mbd(
            ["KM-BN-01"],
            start.astimezone(timezone.utc),
            end.astimezone(timezone.utc),
            IST,
            {"Mbd": _MongoCollection(docs)},
            {"KM-BN-01": "KM-BN-01"},
        )

        self.assertEqual(
            result["KM-BN-01"],
            {
                "2026-10-14 08:00": 5,
                "2026-10-14 09:00": 2,
                "2026-10-14 10:00": 4,
            },
        )

    def test_fanuc_focus_deduplicates_cycles_and_falls_back_to_counter(self):
        from core.views.hourlyreport import _get_hourly_from_machine_data

        start = datetime(2026, 10, 14, 8, tzinfo=IST)
        end = datetime(2026, 10, 14, 11, tzinfo=IST)
        cycle_doc = {
            "machine_name": "KM-TU-17",
            "cycle_start": "2026-10-14T09:10:00+05:30",
            "cycle_stop": "2026-10-14T09:11:00+05:30",
        }
        cycles = _get_hourly_from_machine_data(
            ["KM-TU-17"],
            start.astimezone(timezone.utc),
            end.astimezone(timezone.utc),
            IST,
            {
                "machine_data": _MongoCollection(
                    [
                        cycle_doc,
                        dict(cycle_doc),
                        {
                            "machine_name": "KM-TU-17",
                            "cycle_start": "2026-10-14T09:20:00+05:30",
                            "cycle_stop": "2026-10-14T09:21:00+05:30",
                        },
                    ]
                )
            },
            {"KM-TU-17": "KM-TU-17"},
        )
        self.assertEqual(cycles["KM-TU-17"], {"2026-10-14 09:00": 2})

        counters = _get_hourly_from_machine_data(
            ["KM-TU-17"],
            start.astimezone(timezone.utc),
            end.astimezone(timezone.utc),
            IST,
            {
                "machine_data": _MongoCollection(
                    [
                        {
                            "machine_name": "KM-TU-17",
                            "timestamp": "2026-10-14T07:00:00+05:30",
                            "total_part_count": 100,
                        },
                        {
                            "machine_name": "KM-TU-17",
                            "timestamp": "2026-10-14T08:30:00+05:30",
                            "total_part_count": 105,
                        },
                        {
                            "machine_name": "KM-TU-17",
                            "timestamp": "2026-10-14T09:30:00+05:30",
                            "total_part_count": 2,
                        },
                    ]
                )
            },
            {"KM-TU-17": "KM-TU-17"},
        )
        self.assertEqual(
            counters["KM-TU-17"],
            {"2026-10-14 08:00": 5, "2026-10-14 09:00": 2},
        )
