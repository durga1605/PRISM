"""Tests for daily dashboard registry."""

from django.test import SimpleTestCase

from core.views.pressmachine.daily_dashboard import _match_machine_key


class DailyDashboardRegistryTests(SimpleTestCase):
    """Tests for daily dashboard registry."""

    def test_match_machine_key_normalizes_aliases(self):
        """Test that machine key normalization works."""
        registry = [{"key": "M-001", "label": "M-001", "aliases": {"M001", "M-001"}}]

        key, label = _match_machine_key({"machine_id": "m001"}, registry)

        self.assertEqual((key, label), ("M-001", "M-001"))
