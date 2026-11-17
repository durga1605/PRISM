from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from zoneinfo import ZoneInfo

from django.http import QueryDict
from django.test import SimpleTestCase

from core.views.pressmachine.firststage import first_stage_entry

IST = ZoneInfo("Asia/Kolkata")


class FirstStageEntryWindowTests(SimpleTestCase):
    @patch("core.views.pressmachine.firststage.render")
    @patch("core.views.pressmachine.firststage.get_shift_windows_for_report_date")
    @patch("core.views.pressmachine.firststage.get_db_connection_machine")
    @patch("core.views.pressmachine.firststage._now_ist")
    def test_uses_selected_dates_and_shift_bounds(
        self, now_ist, get_db, get_shift_windows, render
    ):
        now = datetime(2026, 11, 17, 9, 0, tzinfo=IST)
        now_ist.return_value = now
        start = datetime(2026, 11, 16, 8, 0, tzinfo=IST)
        first_end = datetime(2026, 11, 17, 8, 0, tzinfo=IST)
        end = datetime(2026, 11, 18, 8, 0, tzinfo=IST)
        get_shift_windows.side_effect = [
            [
                ("Shift 1", start, datetime(2026, 11, 16, 16, 30, tzinfo=IST)),
                (
                    "Shift 2",
                    datetime(2026, 11, 16, 16, 30, tzinfo=IST),
                    datetime(2026, 11, 17, 1, 0, tzinfo=IST),
                ),
                (
                    "Shift 3",
                    datetime(2026, 11, 17, 1, 0, tzinfo=IST),
                    first_end,
                ),
            ],
            [
                (
                    "Shift 1",
                    first_end,
                    datetime(2026, 11, 17, 16, 30, tzinfo=IST),
                ),
                (
                    "Shift 2",
                    datetime(2026, 11, 17, 16, 30, tzinfo=IST),
                    datetime(2026, 11, 18, 1, 0, tzinfo=IST),
                ),
                (
                    "Shift 3",
                    datetime(2026, 11, 18, 1, 0, tzinfo=IST),
                    end,
                ),
            ],
        ]
        entries = Mock()
        entries.find.return_value.sort.return_value = []
        entries.distinct.return_value = []
        sapplant = Mock()
        sapplant.find_one.return_value = {"sap_plant_code": "SAP"}
        db = {"work_order_entry": entries, "sapplant": sapplant}
        get_db.return_value = db
        request = SimpleNamespace(
            GET=QueryDict("from_date=2026-11-16&to_date=2026-11-17"),
            headers={},
            session={"user_id": "test-user", "plant_code": "plant-1"},
        )

        first_stage_entry(request)

        entries.find.assert_called_once_with(
            {"timestamp": {"$gte": start, "$lt": end}}
        )
        self.assertEqual(
            [call.args[0] for call in get_shift_windows.call_args_list],
            [date(2026, 11, 16), date(2026, 11, 17)],
        )
        context = render.call_args.args[2]
        self.assertEqual(context["from_date"], "2026-11-16")
        self.assertEqual(context["to_date"], "2026-11-17")
        self.assertEqual(context["shift_window_start"], "2026-11-16 08:00")
        self.assertEqual(context["shift_window_end"], "2026-11-18 08:00")

