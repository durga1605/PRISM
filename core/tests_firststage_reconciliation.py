from datetime import datetime, timezone
from unittest.mock import patch

from django.test import SimpleTestCase

from core.views.pressmachine.firststage_reconciliation import (
    RECONCILIATION_COLLECTION,
    _canonical_material_work_order,
    reconcile_first_stage_sap_work_orders,
)


class FakeFindCollection:
    def __init__(self, documents):
        self.documents = documents

    def find(self, _query, _projection):
        return list(self.documents)


class FakeUpdateCollection:
    def __init__(self):
        self.update = None

    def update_one(self, query, update, upsert):
        self.update = (query, update, upsert)


class FakeSapPlantCollection:
    def find_one(self, _query, _projection):
        return {"sap_plant_code": "1000"}


class FakeDatabase:
    def __init__(self, documents):
        self.collections = {
            "work_order_entry": FakeFindCollection(documents),
            "sapplant": FakeSapPlantCollection(),
            RECONCILIATION_COLLECTION: FakeUpdateCollection(),
        }

    def __getitem__(self, name):
        return self.collections[name]


class FirstStageReconciliationTests(SimpleTestCase):
    @patch(
        "core.views.pressmachine.firststage_reconciliation.get_shift_windows_for_business_day"
    )
    @patch("core.views.pressmachine.firststage_reconciliation.get_business_day")
    @patch("core.views.pressmachine.firststage_reconciliation.call_bapi")
    def test_calls_once_for_each_distinct_old_material(
        self, call_bapi, get_business_day, get_shift_windows
    ):
        start = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
        end = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)
        get_business_day.return_value = datetime(2026, 12, 10).date()
        get_shift_windows.return_value = [
            ("Shift 1", start, start.replace(hour=16, minute=30)),
            ("Shift 2", start.replace(hour=16, minute=30), end.replace(hour=1)),
            ("Shift 3", end.replace(hour=1), end),
        ]
        call_bapi.side_effect = [
            {
                "status": True,
                "data": {"IT_WORK_ORDERS": [{"WONUM": "000000000001"}]},
            },
            {
                "status": True,
                "data": {"IT_WORK_ORDERS": [{"WO": "000000000002"}]},
            },
        ]
        db = FakeDatabase(
            [
                {"old_material": "877", "work_order": "1"},
                {"old_material": "877", "work_order": "2"},
                {"old_material": "878", "work_order": "3"},
            ]
        )

        result = reconcile_first_stage_sap_work_orders(
            "041",
            now=datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc),
            db=db,
        )

        self.assertEqual(result["old_materials"], ["877", "878"])
        self.assertEqual(
            [call.args[1]["OLD_MATERIAL"] for call in call_bapi.call_args_list],
            ["877", "878"],
        )
        for call in call_bapi.call_args_list:
            self.assertEqual(call.args[0], "ZPP_FM_MATWORKCENTER_DET")
            self.assertEqual(call.args[1]["PLANT"], "1000")
            self.assertEqual(call.args[1]["LV_FLAG"], "W")
        self.assertEqual(
            result["sap_work_orders"],
            ["000000000001", "000000000002"],
        )
        self.assertEqual(
            result["sap_material_work_orders"],
            [
                {"old_material": "877", "work_order": "000000000001"},
                {"old_material": "878", "work_order": "000000000002"},
            ],
        )
        self.assertEqual(result["status"], "completed")

    def test_work_order_only_matches_when_old_material_also_matches(self):
        returned_for_other_material = _canonical_material_work_order(
            "1018", "00001W6506419"
        )
        database_record = _canonical_material_work_order("1019", "01W6506419")

        self.assertNotEqual(returned_for_other_material, database_record)
        self.assertEqual(
            _canonical_material_work_order("1019", "00001W6506419"),
            database_record,
        )

    @patch(
        "core.views.pressmachine.firststage_reconciliation.get_shift_windows_for_business_day"
    )
    @patch("core.views.pressmachine.firststage_reconciliation.get_business_day")
    @patch("core.views.pressmachine.firststage_reconciliation.call_bapi")
    def test_records_sap_failure_without_losing_other_results(
        self, call_bapi, get_business_day, get_shift_windows
    ):
        start = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
        end = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)
        get_business_day.return_value = datetime(2026, 12, 10).date()
        get_shift_windows.return_value = [
            ("Shift 1", start, start.replace(hour=16, minute=30)),
            ("Shift 2", start.replace(hour=16, minute=30), end.replace(hour=1)),
            ("Shift 3", end.replace(hour=1), end),
        ]
        call_bapi.return_value = {"status": False, "data": "SAP unavailable"}
        db = FakeDatabase([{"old_material": "877"}])

        result = reconcile_first_stage_sap_work_orders(
            "041",
            now=datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc),
            db=db,
        )

        self.assertEqual(result["status"], "completed_with_errors")
        self.assertEqual(result["errors"][0]["old_material"], "877")
        self.assertEqual(result["errors"][0]["message"], "SAP unavailable")
