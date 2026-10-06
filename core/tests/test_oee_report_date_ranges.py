import json
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import RequestFactory, SimpleTestCase

from core.oee_report_source import oee_report_source
from core.views.oeedailyreport import _date_range_query as daily_date_range_query
from core.views.oeereport import _date_range_query as shift_date_range_query

IST = ZoneInfo("Asia/Kolkata")
START_DATE = "2026-01-01"
END_DATE = "2026-02-15"


class OeeReportDateRangeTests(SimpleTestCase):
    def test_shift_report_accepts_range_longer_than_31_days(self):
        query = shift_date_range_query(START_DATE, END_DATE)

        self.assertEqual(query["date"]["$gte"], datetime(2026, 1, 1, tzinfo=IST))
        self.assertEqual(query["date"]["$lt"], datetime(2026, 2, 16, tzinfo=IST))

    def test_daily_report_accepts_range_longer_than_31_days(self):
        query = daily_date_range_query(START_DATE, END_DATE)

        self.assertEqual(
            query["$or"][0]["date"]["$gte"], datetime(2026, 1, 1, tzinfo=IST)
        )
        self.assertEqual(
            query["$or"][0]["date"]["$lt"], datetime(2026, 2, 16, tzinfo=IST)
        )

    @patch("core.oee_report_source.fetch_live_daily_records")
    @patch("core.oee_report_source.machines_by_oee_source", return_value=([], ["M1"]))
    @patch("core.oee_report_source.get_db_connection_machine")
    def test_shared_source_accepts_long_range_and_returns_actual_total(
        self, get_db, _machines, fetch_rows
    ):
        get_db.return_value = object()
        fetch_rows.return_value = [{"actual": 7}, {"total_count": 4}]
        request = RequestFactory().post(
            "/oee/",
            {
                "start_date": START_DATE,
                "end_date": END_DATE,
                "type": "daily",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        request.session = {"plant_code": "TEST"}

        response = oee_report_source(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["total_actual"], 11)
        fetch_rows.assert_called_once()
