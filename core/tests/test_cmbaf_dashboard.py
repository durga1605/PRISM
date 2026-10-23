from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from django.test import SimpleTestCase

from core.views.furnace.cmbaf import _trend_docs


class CmbafTrendTests(SimpleTestCase):
    def test_filtered_window_buckets_the_full_range(self):
        start = datetime(2026, 10, 20, 0, tzinfo=timezone.utc)
        end = start + timedelta(hours=24)
        docs = [
            {"message": {"name": "CPPV", "value": 1, "timestamp": start.timestamp()}},
            {
                "message": {
                    "name": "CPPV",
                    "value": 2,
                    "timestamp": (start + timedelta(seconds=1)).timestamp(),
                }
            },
            {
                "message": {
                    "name": "CPPV",
                    "value": 3,
                    "timestamp": (end - timedelta(seconds=1)).timestamp(),
                }
            },
        ]
        query = {"topic": {"$regex": "cmbaf"}}
        collection = Mock()
        collection.find.return_value.sort.return_value = iter(docs)

        result = _trend_docs(collection, query, start, end)

        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["message"]["value"], 2)
        self.assertEqual(result[1]["message"]["value"], 3)
        collection.find.assert_called_once_with(query, {"_id": 1, "message": 1})
        collection.find.return_value.sort.assert_called_once_with(
            "message.timestamp", 1
        )

    def test_unfiltered_window_keeps_latest_docs_in_time_order(self):
        docs = [{"timestamp": 3}, {"timestamp": 2}, {"timestamp": 1}]
        collection = Mock()
        collection.find.return_value.sort.return_value.limit.return_value = docs

        result = _trend_docs(collection, {}, None, None)

        self.assertEqual(result, list(reversed(docs)))
        collection.find.return_value.sort.assert_called_once_with(
            "message.timestamp", -1
        )
        collection.find.return_value.sort.return_value.limit.assert_called_once_with(
            10000
        )
