"""Tests for heat-treatment charge traceability reports."""

import io
from datetime import datetime

from django.test import SimpleTestCase
from pypdf import PdfReader

from core.views import heattreatment_traceability


class HistoryCardTemplateTests(SimpleTestCase):
    """History-card template and generated PDF behavior."""

    def test_source_template_has_two_pages(self):
        template = PdfReader(
            io.BytesIO(heattreatment_traceability._history_card_template())
        )

        self.assertEqual(len(template.pages), 2)
        self.assertGreater(float(template.pages[0].mediabox.width), 0)
        self.assertGreater(float(template.pages[0].mediabox.height), 0)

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
                "shift": "II",
                "scanned_machine": "SQF-03",
            }
        )
        generated = PdfReader(io.BytesIO(pdf_data))

        self.assertEqual(len(generated.pages), 2)
        first_page_text = generated.pages[0].extract_text()
        second_page_text = generated.pages[1].extract_text()
        self.assertIn("CH-123", first_page_text)
        self.assertIn("CH-123", second_page_text)
        self.assertIn("PART-900", first_page_text)
        self.assertIn("03", first_page_text)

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
