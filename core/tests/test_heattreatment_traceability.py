"""Tests for heat-treatment charge traceability reports."""

from unittest.mock import patch

from django.test import SimpleTestCase

from core.views import heattreatment_traceability


class HistoryCardTemplateTests(SimpleTestCase):
    """History-card PDF template loading."""

    @patch.object(heattreatment_traceability.finders, "find", return_value=None)
    def test_loads_source_template_when_static_finder_cannot_find_it(self, _find):
        with patch.object(
            heattreatment_traceability.settings, "STATIC_ROOT", "/missing/static-root"
        ):
            page_one, page_two, width, height = (
                heattreatment_traceability._history_card_template()
            )

        self.assertTrue(page_one)
        self.assertTrue(page_two)
        self.assertGreater(width, 0)
        self.assertGreater(height, 0)
