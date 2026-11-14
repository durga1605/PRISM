"""Tests for heat-treatment charge traceability reports."""

import hashlib
import io
from datetime import datetime
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, SimpleTestCase
from pypdf import PdfReader

from core.views import heattreatment_part_master, heattreatment_traceability


class HistoryCardTemplateTests(SimpleTestCase):
    """History-card template and generated PDF behavior."""

    def test_source_template_has_two_pages(self):
        template_bytes = heattreatment_traceability._history_card_template()
        template = PdfReader(io.BytesIO(template_bytes))

        self.assertEqual(len(template.pages), 2)
        self.assertGreater(float(template.pages[0].mediabox.width), 0)
        self.assertGreater(float(template.pages[0].mediabox.height), 0)
        self.assertEqual(
            hashlib.sha256(template_bytes).hexdigest(),
            "bb6b9e2945643425b37a61d4318181e9532a4b92b265d27f349b82b6064410ee",
        )

    def test_generated_history_card_fills_values_and_keeps_both_pages(self):
        pdf_data = heattreatment_traceability._build_history_card_pdf(
            {
                "charge_no": "CH-123",
                "date": "27-10-2026",
                "product_no": "PART-900",
                "product_name": "Sample component",
                "total_qty": "4282",
                "material_grade": "20MnCr5",
                "heat_code": "HT-42",
                "part_weight": "2.5",
                "jigging_rod_size": "18",
                "total_load_weight": "10705",
                "shift": "II",
                "scanned_machine": "SQF-03",
                "work_orders": ["WO-100", "WO-101", "WO-102", "WO-103"],
            }
        )
        generated = PdfReader(io.BytesIO(pdf_data))

        self.assertEqual(len(generated.pages), 2)
        first_page_text = generated.pages[0].extract_text()
        second_page_text = generated.pages[1].extract_text()
        self.assertIn("CH-123", first_page_text)
        self.assertIn("CH-123", second_page_text)
        self.assertIn("900", first_page_text)
        self.assertNotIn("PART-900", first_page_text)
        self.assertIn("2.5", first_page_text)
        self.assertIn("18", first_page_text)
        self.assertIn("10705", first_page_text)
        self.assertNotIn("WO No", first_page_text)
        self.assertNotIn("Work Orders", first_page_text)
        self.assertIn("WO-100", first_page_text)
        self.assertIn("WO-101", first_page_text)
        self.assertIn("WO-102", first_page_text)
        self.assertIn("WO-103", first_page_text)
        self.assertIn("03", first_page_text)

    def test_work_orders_fill_three_columns_without_stacking(self):
        work_orders = [f"01W644{index:04}" for index in range(1, 18)]
        pdf_data = heattreatment_traceability._build_history_card_pdf(
            {"charge_no": "CH-123", "work_orders": work_orders}
        )
        page = PdfReader(io.BytesIO(pdf_data)).pages[0]
        work_order_x_positions = set()
        first_pair = []

        def capture_position(text, _cm, tm, _font, _font_size):
            if any(work_order in text for work_order in work_orders):
                work_order_x_positions.add(round(tm[4]))
                if any(work_order in text for work_order in work_orders[:2]):
                    first_pair.append((text, round(tm[4]), tm[5]))

        page.extract_text(visitor_text=capture_position)

        self.assertEqual(work_order_x_positions, {155, 258, 347})
        self.assertEqual(len(first_pair), 1)
        self.assertEqual(first_pair[0][1], 155)
        self.assertIn("01W6440001", first_pair[0][0])
        self.assertIn("01W6440002", first_pair[0][0])
        self.assertAlmostEqual(
            first_pair[0][2], float(page.mediabox.height) - 71.8, places=1
        )
        text = page.extract_text()
        self.assertIn("01W6440001 / 01W6440002", text)
        self.assertNotIn("WO No", text)
        for work_order in work_orders:
            self.assertIn(work_order, text)

    def test_pdf_removes_duplicate_work_orders_case_insensitively(self):
        pdf_data = heattreatment_traceability._build_history_card_pdf(
            {
                "charge_no": "CH-123",
                "work_orders": [
                    " WO-100 ",
                    "wo-100",
                    "WO-101",
                    "01W644609001W6446090",
                    "01w6446090",
                ],
            }
        )
        text = PdfReader(io.BytesIO(pdf_data)).pages[0].extract_text()

        self.assertEqual(text.count("WO-100"), 1)
        self.assertEqual(text.count("WO-101"), 1)
        self.assertEqual(text.count("01W6446090"), 1)

    def test_partial_final_row_fills_third_column(self):
        work_orders = [f"01W644{index:04}" for index in range(1, 15)]
        pdf_data = heattreatment_traceability._build_history_card_pdf(
            {"charge_no": "CH-123", "work_orders": work_orders}
        )
        page = PdfReader(io.BytesIO(pdf_data)).pages[0]
        last_work_order_position = []

        def capture_position(text, _cm, tm, _font, _font_size):
            if work_orders[-1] in text:
                last_work_order_position.append((round(tm[4]), tm[5]))

        page.extract_text(visitor_text=capture_position)

        self.assertEqual(len(last_work_order_position), 1)
        self.assertEqual(last_work_order_position[0][0], 347)
        expected_y = float(page.mediabox.height) - 71.8 - 4 * 15
        self.assertAlmostEqual(last_work_order_position[0][1], expected_y, places=1)

    def test_component_product_and_qty_use_top_row(self):
        pdf_data = heattreatment_traceability._build_history_card_pdf(
            {
                "charge_no": "CH-123",
                "product_no": "1014",
                "total_qty": "5120",
                "part_weight": "0.062",
                "total_load_weight": "317.44",
            }
        )
        page = PdfReader(io.BytesIO(pdf_data)).pages[0]
        positions = {}

        def capture_position(text, _cm, tm, _font, _font_size):
            value = text.strip()
            if value in {"1014", "5120", "0.062", "317.44"}:
                positions.setdefault(value, []).append((round(tm[4]), tm[5]))

        page.extract_text(visitor_text=capture_position)

        product_y = next(y for x, y in positions["1014"] if x == 414)
        qty_y = next(y for x, y in positions["5120"] if x == 500)
        weight_y = next(y for x, y in positions["0.062"] if x == 414)
        load_y = next(y for x, y in positions["317.44"] if x == 500)
        self.assertGreater(product_y, weight_y)
        self.assertGreater(qty_y, load_y)
        self.assertAlmostEqual(weight_y - load_y, 15, places=1)

    def test_history_card_values_uses_work_order_part_no_as_product_no(self):
        values = heattreatment_traceability._history_card_values(
            "CH-123",
            [
                {
                    "work_orders": [
                        {"workorder_no": "WO-100"},
                        {"work_order": "WO-101"},
                    ],
                    "sap_details": {
                        "WO-100": [{"OP_OLDMATERIAL": "PART-900"}],
                        "WO-101": [{"op_oldmaterial": "PART-901"}],
                    },
                },
            ],
        )

        self.assertEqual(values["product_no"], "PART-900")
        self.assertEqual(values["work_orders"], ["WO-100", "WO-101"])

    def test_history_card_values_deduplicates_repeated_work_orders(self):
        values = heattreatment_traceability._history_card_values(
            "CH-123",
            [
                {
                    "work_orders": [
                        {"workorder_no": "01W6446090"},
                        {"workorder_no": "01W6446091"},
                    ],
                },
                {
                    "work_orders": [
                        {"work_order": "01w6446090"},
                        {"work_order": "01W6446092"},
                    ],
                },
            ],
        )

        self.assertEqual(
            values["work_orders"],
            ["01W6446090", "01W6446091", "01W6446092"],
        )

    def test_history_card_values_uses_heat_treatment_furnace(self):
        values = heattreatment_traceability._history_card_values(
            "CH-123",
            [
                {
                    "process_name": "preheating",
                    "start_time": datetime(2026, 10, 27, 3, 0),
                    "scanned_machine": "PRH01",
                },
                {
                    "process_name": "Heat Treatment Process",
                    "start_time": datetime(2026, 10, 27, 5, 0),
                    "scanned_machine": "SQF-03",
                },
            ],
        )

        self.assertEqual(values["scanned_machine"], "SQF-03")

    @patch.object(heattreatment_traceability, "get_db_connection_machine")
    def test_pdf_link_opens_inline_with_original_template(self, get_database):
        record = {
            "chargeno": "CH-123",
            "process_name": "Heat Treatment Process",
            "start_time": datetime(2026, 10, 27, 5, 0),
            "scanned_machine": "SQF-03",
        }
        collection = MagicMock()
        collection.find.return_value.sort.return_value = [record]
        part_master = MagicMock()
        part_master.find_one.return_value = None
        get_database.return_value = {
            "heat_treatment": collection,
            "heat_treatment_part_master": part_master,
        }

        request = RequestFactory().get(
            "/heat_treatment/traceability/history-card/",
            {"charge_no": "CH-123", "print": "1"},
        )
        request.session = {"plant_code": "P1"}
        response = heattreatment_traceability.heat_treatment_traceability_history_card(
            request
        )
        generated = PdfReader(io.BytesIO(response.content))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Disposition"].startswith("inline;"))
        self.assertEqual(len(generated.pages), 2)
        self.assertIn(
            "HEAT TREATMENT PROCESS HISTORY CARD", generated.pages[0].extract_text()
        )
        self.assertIn("Product No", generated.pages[0].extract_text())
        self.assertEqual(len(generated.pages[0].images), 1)
        self.assertEqual(generated.pages[0].images[0].image.size, (181, 89))
        self.assertEqual(response["Cache-Control"], "no-store")

    @patch.object(heattreatment_traceability, "get_db_connection_machine")
    def test_pdf_download_includes_work_orders_and_part_number(self, get_database):
        record = {
            "chargeno": "CH-123",
            "total_qty": "5120",
            "work_orders": [
                {"workorder_no": "WO-100"},
                {"workorder_no": "WO-101"},
            ],
            "sap_details": {
                "WO-100": [{"OP_OLDMATERIAL": "PART-900"}],
                "WO-101": [{"OP_OLDMATERIAL": "PART-901"}],
            },
        }
        collection = MagicMock()
        collection.find.return_value.sort.return_value = [record]
        part_master = MagicMock()
        part_master.find_one.return_value = {
            "part_no": "PART-900",
            "part_name": "Widget",
            "part_weight": 0.062,
            "jigging_rod_size": 5,
        }
        get_database.return_value = {
            "heat_treatment": collection,
            "heat_treatment_part_master": part_master,
        }

        request = RequestFactory().get(
            "/heat_treatment/traceability/history-card/",
            {"charge_no": "CH-123"},
        )
        request.session = {"plant_code": "P1"}
        response = heattreatment_traceability.heat_treatment_traceability_history_card(
            request
        )
        generated = PdfReader(io.BytesIO(response.content))
        first_page_text = generated.pages[0].extract_text()

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Disposition"].startswith("attachment;"))
        self.assertIn("900", first_page_text)
        self.assertNotIn("PART-900", first_page_text)
        self.assertIn("Widget", first_page_text)
        self.assertIn("0.062", first_page_text)
        self.assertIn("5", first_page_text)
        self.assertIn("317.44", first_page_text)
        self.assertIn("WO-100", first_page_text)
        self.assertIn("WO-101", first_page_text)
        part_master.find_one.assert_called_once_with(
            {
                "plant_code": "P1",
                "part_no": {"$regex": "^PART\\-900$", "$options": "i"},
            },
            {
                "_id": 0,
                "part_name": 1,
                "part_weight": 1,
                "jigging_rod_size": 1,
            },
        )


class HeatTreatmentPartMasterTests(SimpleTestCase):
    """Part master persistence and validation."""

    @patch.object(heattreatment_part_master, "render")
    @patch.object(heattreatment_part_master, "get_token", return_value="csrf-value")
    def test_part_master_page_generates_csrf_token(self, _get_token, render):
        request = RequestFactory().get("/heat_treatment/part-master/")
        request.session = {"user_id": "U1", "plant_code": "002"}

        heattreatment_part_master.heattreatment_part_master_page(request)

        self.assertEqual(
            render.call_args.args[2]["csrf_token"],
            "csrf-value",
        )

    @patch.object(heattreatment_part_master, "_collection")
    def test_save_creates_part_master_record(self, get_collection):
        collection = MagicMock()
        collection.find_one.return_value = None
        get_collection.return_value = collection
        request = RequestFactory().post(
            "/heat_treatment/part-master/save/",
            data=(
                '{"plant_code":"P1","part_no":"PART-900",'
                '"part_name":"Widget","part_weight":"2.5",'
                '"jigging_rod_size":"18"}'
            ),
            content_type="application/json",
        )
        request.session = {"user_id": "U1", "username": "tester"}

        response = heattreatment_part_master.heattreatment_part_master_save(request)

        self.assertEqual(response.status_code, 200)
        saved = collection.insert_one.call_args.args[0]
        self.assertEqual(saved["part_no"], "PART-900")
        self.assertEqual(saved["part_name"], "Widget")
        self.assertEqual(saved["part_weight"], 2.5)
        self.assertEqual(saved["jigging_rod_size"], 18)
        self.assertEqual(saved["plant_code"], "P1")

    def test_save_rejects_non_numeric_part_weight(self):
        request = RequestFactory().post(
            "/heat_treatment/part-master/save/",
            data='{"plant_code":"P1","part_no":"PART-900","part_weight":"heavy"}',
            content_type="application/json",
        )
        request.session = {"user_id": "U1"}

        response = heattreatment_part_master.heattreatment_part_master_save(request)

        self.assertEqual(response.status_code, 400)
