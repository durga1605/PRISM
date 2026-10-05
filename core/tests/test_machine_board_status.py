from datetime import datetime, timedelta

from django.test import SimpleTestCase

from core.views.pressmachine.machine_board import _load_machine_status


class MachineStatusTimelineTests(SimpleTestCase):
    def load_statuses(self, records, known_names=None):
        names = known_names or sorted({record["machine_name"] for record in records})

        class Collection:
            def distinct(self, field):
                self.distinct_field = field
                return names

            def aggregate(self, pipeline, allowDiskUse=False, maxTimeMS=None):
                self.pipeline = pipeline
                self.max_time_ms = maxTimeMS
                return iter(records)

        class Database:
            def __getitem__(self, _):
                return collection

        collection = Collection()
        return _load_machine_status(Database(), known_machine_names=names)

    def record(self, machine_name, start, end, stroke_count, machine_id):
        origin = datetime(2026, 9, 26, 10, 0)
        return {
            "machine_name": machine_name,
            "machine_id": machine_id,
            "start_time": origin + timedelta(seconds=start),
            "end_time": origin + timedelta(seconds=end),
            "stroke_count": stroke_count,
        }

    def test_two_minutes_is_idle_and_more_than_two_minutes_is_interlock(self):
        records = [
            self.record("250T M1", 0, 60, 0, "A"),
            self.record("250T M1", 60, 120, 0, "B"),
        ]
        self.assertEqual(
            self.load_statuses(records)["250T M1"]["machine_status"], "IDLE"
        )

        records.append(self.record("250T M1", 120, 121, 0, "C"))
        self.assertEqual(
            self.load_statuses(records)["250T M1"]["machine_status"], "INTERLOCK"
        )

    def test_single_long_zero_record_remains_idle(self):
        records = [self.record("250T M1", 0, 300, 0, "A")]

        self.assertEqual(
            self.load_statuses(records)["250T M1"]["machine_status"], "IDLE"
        )

    def test_known_machine_without_selected_date_record_is_offline(self):
        records = [self.record("250T M1", 0, 1, 8, "A")]

        statuses = self.load_statuses(records, ["250T M1", "160 T"])

        self.assertEqual(statuses["250T M1"]["machine_status"], "RUNNING")
        self.assertEqual(statuses["160 T"]["machine_status"], "OFFLINE")

    def test_positive_stroke_resets_zero_period_and_equal_counts_stay_running(self):
        records = [
            self.record("250T M1", 0, 1, 0, "A"),
            self.record("250T M1", 1, 122, 0, "A"),
            self.record("250T M1", 122, 123, 100, "A"),
            self.record("250T M1", 123, 124, 100, "B"),
        ]
        self.assertEqual(
            self.load_statuses(records)["250T M1"]["machine_status"], "RUNNING"
        )

        records.append(self.record("250T M1", 124, 125, 0, "B"))
        self.assertEqual(
            self.load_statuses(records)["250T M1"]["machine_status"], "IDLE"
        )

    def test_records_are_grouped_only_by_machine_name(self):
        records = [
            self.record("250T M1", 0, 1, 100, "shared-id"),
            self.record("250T M2", 0, 121, 0, "shared-id"),
        ]
        statuses = self.load_statuses(records)

        self.assertEqual(statuses["250T M1"]["machine_status"], "RUNNING")
        self.assertEqual(statuses["250T M2"]["machine_status"], "IDLE")
        self.assertNotIn("machine_id", statuses["250T M1"])
