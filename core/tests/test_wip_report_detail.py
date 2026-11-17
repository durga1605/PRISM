import json
from datetime import datetime
from unittest import TestCase
from unittest.mock import Mock, patch

from django.test import RequestFactory

from core.views.wip_report import FI_COUNT_API_URL, wip_report_detail


class _Collection:
    def __init__(self, documents=()):
        self.documents = list(documents)

    def find_one(self, *_args, **_kwargs):
        return self.documents[0] if self.documents else None

    def distinct(self, field):
        return [document.get(field) for document in self.documents]

    def find(self, query, _projection=None):
        for document in self.documents:
            if any(
                document.get(field) != value
                for field, value in query.items()
                if field not in ("$or", "timestamp")
            ):
                continue
            part_conditions = query.get("$or", [])
            if part_conditions and not any(
                any(
                    document.get(field) == value
                    for field, value in condition.items()
                )
                for condition in part_conditions
            ):
                continue
            timestamp_filter = query.get("timestamp", {})
            timestamp = document.get("timestamp")
            if (
                not timestamp
                or timestamp < timestamp_filter["$gte"]
                or timestamp >= timestamp_filter["$lt"]
            ):
                continue
            yield document


class _Database:
    def __init__(self, collections):
        self.collections = collections

    def __getitem__(self, name):
        return self.collections[name]


class WipReportDetailFilterTests(TestCase):
    def setUp(self):
        self.trace = _Collection(
            [
                {"part_name": "P-100"},
                {"part_name": "P-100"},
                {"part_name": " p-100 "},
                {"part_name": "P-200"},
                {"part_name": ""},
                {"part_name": None},
            ]
        )
        self.db = _Database(
            {
                "PCB_Trace": self.trace,
                "sapplant": _Collection([{"sap_plant_code": "SAP-123"}]),
            }
        )

    @patch("core.views.wip_report.render")
    @patch("core.views.wip_report.get_db_connection_machine")
    def test_page_loads_distinct_nonempty_trace_part_options(self, get_db, render):
        get_db.return_value = self.db
        request = RequestFactory().get("/wip_report_detail/")
        request.session = {"plant_code": "123"}

        wip_report_detail(request)

        context = render.call_args.args[2]
        self.assertEqual(context["part_options"], ["P-100", "P-200"])
        self.assertEqual(context["sap_plant_code"], "SAP-123")

    @patch("core.views.wip_report.get_db_connection_machine")
    @patch("core.views.wip_report.render")
    def test_page_uses_session_plant_when_sap_plant_is_missing(self, render, get_db):
        get_db.return_value = self.db
        self.db.collections["sapplant"] = _Collection()
        request = RequestFactory().get("/wip_report_detail/")
        request.session = {"plant_code": "123"}

        wip_report_detail(request)

        context = render.call_args.args[2]
        self.assertEqual(context["sap_plant_code"], "123")

    @patch("core.views.wip_report.get_db_connection_machine")
    def test_counts_lot_qty_and_collects_work_orders_per_process(self, get_db):
        get_db.return_value = self.db
        self.trace.documents.extend(
            [
                {
                    "part_name": "P-100",
                    "plant_code": "123",
                    "timestamp": datetime(2026, 11, 3, 10),
                    "process_name": "First operation",
                    "sap_response": {
                        "sap_data": {
                            "INPUT2": [
                                {"WO_ORDER": "WO-1", "LOT_QTY": "23.000"}
                            ]
                        }
                    },
                },
                {
                    "part_name": "P-100",
                    "plant_code": "123",
                    "timestamp": datetime(2026, 11, 4, 10),
                    "process_name": "First operation",
                    "sap_response": {
                        "sap_data": {
                            "INPUT2": [
                                {"WO_ORDER": "WO-1", "LOT_QTY": "5"},
                                {"WO_ORDER": "WO-2", "LOT_QTY": "1.5"},
                            ]
                        }
                    },
                },
                {
                    "part_name": "P-100",
                    "plant_code": "123",
                    "timestamp": datetime(2026, 11, 4, 10),
                    "process_name": "Second operation",
                    "sap_data": {
                        "INPUT2": [{"WO_ORDER": "WO-3", "LOT_QTY": 8}]
                    },
                },
                {
                    "part_name": "P-100",
                    "plant_code": "123",
                    "timestamp": datetime(2026, 10, 31, 23),
                    "process_name": "First operation",
                    "sap_data": {
                        "INPUT2": [{"WO_ORDER": "WO-OLD", "LOT_QTY": 100}]
                    },
                },
            ]
        )
        request = RequestFactory().post(
            "/wip_report_detail/",
            data=json.dumps(
                {
                    "part_number": "P-100",
                    "start_date": "2026-11-01",
                    "end_date": "2026-11-17",
                    "machine_data": [
                        {
                            "process_name": "PROC-1",
                            "description": "First operation",
                            "machine_nos": ["M-1"],
                        },
                        {
                            "process_name": "PROC-1",
                            "description": "First operation",
                            "machine_nos": ["M-1B"],
                        },
                        {
                            "process_name": "PROC-2",
                            "description": "Second operation",
                            "machine_nos": ["M-2"],
                        },
                    ],
                }
            ),
            content_type="application/json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        request.session = {"plant_code": "123"}

        response = wip_report_detail(request)

        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)
        self.assertEqual(
            [process["count"] for process in result["processes"]],
            [29.5, 8],
        )
        self.assertEqual(
            [process["work_orders"] for process in result["processes"]],
            [["WO-1", "WO-2"], ["WO-3"]],
        )
        self.assertEqual(result["total_count"], 0)
        self.assertEqual(
            result["processes"][0]["machine_nos"],
            ["M-1", "M-1B"],
        )

    @patch("core.views.wip_report.get_db_connection_machine")
    def test_selected_part_no_matches_trace_cnc_process_and_reads_lot_qty(
        self, get_db
    ):
        get_db.return_value = self.db
        self.trace.documents.append(
            {
                "part_name": "PMD3841",
                "part_no": "PMD3841",
                "material_code": "MB0238410FG010",
                "plant_code": "123",
                "timestamp": datetime(2026, 11, 17, 12),
                "process_name": "3841-PS RAD GEN6 NCAR-CNC I",
                "process_selected": "3841-PS RAD GEN6 NCAR-CNC I",
                "sap_response": {
                    "sap_data": {
                        "INPUT2": [{"WO_ORDER": "09W6415095", "LOT_QTY": "23.000"}]
                    }
                },
            }
        )
        request = RequestFactory().post(
            "/wip_report_detail/",
            data=json.dumps(
                {
                    "part_number": "PMD3841",
                    "start_date": "2026-11-17",
                    "end_date": "2026-11-17",
                    "machine_data": [
                        {
                            "process_name": "MB023841020030",
                            "description": "3841-PS RAD GEN6 NCAR-CNC I",
                        }
                    ],
                }
            ),
            content_type="application/json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        request.session = {"plant_code": "123"}

        response = wip_report_detail(request)

        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)
        self.assertEqual(result["processes"][0]["count"], 23)
        self.assertEqual(result["processes"][0]["work_orders"], ["09W6415095"])
        self.assertEqual(result["total_count"], 0)

    @patch("core.views.wip_report.requests.post")
    @patch("core.views.wip_report.get_db_connection_machine")
    def test_final_inspection_count_comes_from_api_and_work_orders_from_trace(
        self, get_db, post
    ):
        get_db.return_value = self.db
        api_response = Mock()
        api_response.json.return_value = {"total_count": 8}
        post.return_value = api_response
        self.trace.documents.append(
            {
                "part_name": "P-100",
                "plant_code": "123",
                "timestamp": datetime(2026, 11, 4),
                "process_name": "3841-PS RAD GEN6 NCAR-FINAL INSPECTION",
                "sap_data": {
                    "INPUT2": [{"WO_ORDER": "WO-FI-1", "LOT_QTY": "900"}]
                },
            }
        )
        request = RequestFactory().post(
            "/wip_report_detail/",
            data=json.dumps(
                {
                    "part_number": "P-100",
                    "start_date": "2026-11-01",
                    "end_date": "2026-11-04",
                    "machine_data": [
                        {
                            "process_name": "MB023841093110",
                            "description": "3841-PS RAD GEN6 NCAR-FINAL INSPECTION",
                        }
                    ],
                }
            ),
            content_type="application/json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        request.session = {"plant_code": "123"}

        response = wip_report_detail(request)

        self.assertEqual(response.status_code, 200)
        result = json.loads(response.content)
        self.assertEqual(result["processes"][0]["count"], 8)
        self.assertEqual(result["processes"][0]["work_orders"], ["WO-FI-1"])
        self.assertEqual(result["total_count"], 8)
        post.assert_called_once_with(
            FI_COUNT_API_URL,
            json={
                "plantcode": "123",
                "materialcode": "P-100",
                "operation_name": "MB023841093110",
                "start_date": "2026-11-01",
                "end_date": "2026-11-04",
            },
            headers={"Content-Type": "application/json"},
            timeout=30,
        )

    @patch("core.views.wip_report.get_db_connection_machine")
    def test_invalid_lot_qty_returns_a_trace_data_error(self, get_db):
        get_db.return_value = self.db
        self.trace.documents.append(
            {
                "part_name": "P-100",
                "plant_code": "123",
                "timestamp": datetime(2026, 11, 4),
                "process_name": "First operation",
                "sap_data": {"INPUT2": [{"WO_ORDER": "WO-1", "LOT_QTY": "bad"}]},
            }
        )
        request = RequestFactory().post(
            "/wip_report_detail/",
            data=json.dumps(
                {
                    "part_number": "P-100",
                    "start_date": "2026-11-01",
                    "end_date": "2026-11-04",
                    "machine_data": [
                        {"process_name": "PROC-1", "description": "First operation"}
                    ],
                }
            ),
            content_type="application/json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        request.session = {"plant_code": "123"}

        with self.assertLogs("core.views.wip_report", level="ERROR"):
            response = wip_report_detail(request)

        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            json.loads(response.content),
            {"error": "PCB_Trace contains an invalid LOT_QTY value."},
        )
