from django.test import SimpleTestCase
from openpyxl import load_workbook

from core.views.furnace.single_report_excel import build_single_report_workbook


class FurnaceSingleReportExcelTests(SimpleTestCase):
    def test_workbook_styles_header_freezes_it_and_embeds_logos(self):
        payload = {
            "info_rows": [
                ["Furnace Single Report"],
                [],
                ["Machine", "SQF1"],
            ],
            "header": ["Timestamp (IST)", "RPM", "TEMP_PV"],
            "data_rows": [["2026-10-20 10:00:00", "1200", 807]],
        }

        workbook_file = build_single_report_workbook(payload)
        workbook = load_workbook(workbook_file)
        report_sheet = workbook["Report Info"]
        telemetry_sheet = workbook["30 Sec Telemetry"]

        self.assertEqual(telemetry_sheet["B1"].value, "FAN RPM")
        self.assertEqual(telemetry_sheet.freeze_panes, "A2")
        self.assertEqual(telemetry_sheet["A1"].fill.fgColor.rgb[-6:], "C00000")
        self.assertEqual(len(report_sheet._images), 2)

    def test_rejects_rows_that_do_not_match_header_width(self):
        payload = {
            "info_rows": [["Furnace Single Report"]],
            "header": ["Timestamp (IST)", "RPM"],
            "data_rows": [["2026-10-20 10:00:00"]],
        }

        with self.assertRaisesMessage(ValueError, "Report data must match"):
            build_single_report_workbook(payload)
