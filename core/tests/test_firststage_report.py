from datetime import datetime, timezone

from django.test import SimpleTestCase

from core.views.wipreport import _first_stage_report_rows


class SortedCursor(list):
    def sort(self, field, direction):
        super().sort(key=lambda item: item.get(field), reverse=direction < 0)
        return self


class FirstStageWorkOrderCollection:
    def find(self, query, projection):
        self.query = query
        return SortedCursor(
            [
                {
                    "work_order_no": "WO-1",
                    "status": "CLOSED",
                    "updated_at": datetime(2026, 1, 2, tzinfo=timezone.utc),
                },
                {
                    "wonum": "WO-2",
                    "status": "OPEN",
                    "updated_at": datetime(2026, 1, 2, tzinfo=timezone.utc),
                },
            ]
        )


class FirstStageProductionCollection:
    def find(self, query, projection):
        self.query = query
        return SortedCursor(
            [
                {
                    "transaction_id": "TX-1",
                    "coil_changed": True,
                    "changed_coil": "COIL-2",
                    "updated_at": datetime(2026, 1, 3, tzinfo=timezone.utc),
                }
            ]
        )


class FirstStageDatabase(dict):
    def __init__(self):
        super().__init__()
        self["first_stage_work_orders"] = FirstStageWorkOrderCollection()
        self["first_stage_production"] = FirstStageProductionCollection()


class FirstStageReportTests(SimpleTestCase):
    def test_nested_work_orders_include_status_coil_and_tool(self):
        db = FirstStageDatabase()
        documents = [
            {
                "machine_id": "M1",
                "coil_no": "COIL-1",
                "tool_id": "TOOL-1",
                "work_orders": [
                    {"wo_order": "WO-1", "lot_qty": 10, "consumed_qty": 10},
                    {"wonum": "WO-2", "lot_qty": 20, "consumed_qty": 15},
                ],
            }
        ]

        rows = _first_stage_report_rows(db, documents)

        self.assertEqual(len(rows), 2)
        self.assertEqual(
            [
                (
                    row["work_order"],
                    row["work_order_status"],
                    row["coil_no"],
                    row["tool_id"],
                    row["work_order_count"],
                )
                for row in rows
            ],
            [
                ("WO-1", "CLOSED", "COIL-1", "TOOL-1", 10),
                ("WO-2", "OPEN", "COIL-1", "TOOL-1", 15),
            ],
        )

    def test_work_order_filter_keeps_matching_nested_row_only(self):
        rows = _first_stage_report_rows(
            FirstStageDatabase(),
            [
                {
                    "work_orders": [
                        {"wo_order": "WO-1"},
                        {"wo_order": "WO-2"},
                    ]
                }
            ],
            "WO-2",
        )

        self.assertEqual([row["work_order"] for row in rows], ["WO-2"])

    def test_coil_change_details_join_by_transaction_id(self):
        db = FirstStageDatabase()
        rows = _first_stage_report_rows(
            db,
            [
                {
                    "transaction_id": "TX-1",
                    "coil_no": "COIL-1",
                    "work_orders": [{"wo_order": "WO-1"}],
                }
            ],
        )

        self.assertEqual(
            db["first_stage_production"].query,
            {"transaction_id": {"$in": ["TX-1"]}},
        )
        self.assertEqual(rows[0]["coil_changed"], "Yes")
        self.assertEqual(rows[0]["changed_coil"], "COIL-2")
