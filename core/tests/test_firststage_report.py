from datetime import datetime, timezone

from django.test import SimpleTestCase

from core.views.wipreport import _first_stage_report_rows


class FirstStageReportTests(SimpleTestCase):
    def test_saved_first_stage_quality_maps_to_report_row(self):
        rows = _first_stage_report_rows(
            [
                {
                    "timestamp": datetime(2026, 10, 7, 8, tzinfo=timezone.utc),
                    "updated_at": datetime(2026, 10, 7, 9, tzinfo=timezone.utc),
                    "machine_id": "M1",
                    "work_order": "WO-1",
                    "coil_code": "COIL-1",
                    "tool_code": "TOOL-1",
                    "work_order_count": 10,
                    "planned_qty": 20,
                    "flag": 1,
                }
            ]
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(
            {
                key: rows[0][key]
                for key in (
                    "machine_id",
                    "work_order",
                    "work_order_status",
                    "coil_no",
                    "tool_id",
                    "work_order_count",
                    "lot_qty",
                )
            },
            {
                "machine_id": "M1",
                "work_order": "WO-1",
                "work_order_status": "Approved",
                "coil_no": "COIL-1",
                "tool_id": "TOOL-1",
                "work_order_count": 10,
                "lot_qty": 20,
            },
        )
        self.assertEqual(rows[0]["timestamp"], "2026-10-07 13:30:00")

    def test_nested_work_orders_keep_parent_fields(self):
        rows = _first_stage_report_rows(
            [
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
        )

        self.assertEqual(
            [
                (
                    row["work_order"],
                    row["coil_no"],
                    row["tool_id"],
                    row["work_order_count"],
                )
                for row in rows
            ],
            [
                ("WO-1", "COIL-1", "TOOL-1", 10),
                ("WO-2", "COIL-1", "TOOL-1", 15),
            ],
        )

    def test_work_order_filter_keeps_matching_row(self):
        rows = _first_stage_report_rows(
            [
                {"work_order": "WO-1"},
                {"work_order": "WO-2"},
            ],
            "wo-2",
        )

        self.assertEqual([row["work_order"] for row in rows], ["WO-2"])
