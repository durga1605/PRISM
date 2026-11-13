"""Tests for FANUC vs non-FANUC OEE report source split."""

import re
from datetime import datetime, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from core.oee_report_source import (
    _bucket_focas_delta_docs_by_window,
    _bucket_mtlink_docs_by_window,
    _fanuc_mtlink_counts_for_window,
    _fanuc_mtlink_stats_for_window,
    _fetch_mbd_cycle_docs_for_range,
    _focas_cycle_doc_counts,
    _machine_query_clause,
    _mbd_cycle_doc_counts,
    _mbd_duration_stats,
    _mtlink_event_overlaps_window,
    _norm_category,
    _oee_rows_from_counts,
    apply_fanuc_machine_filter,
    dedupe_daily_rows,
    fetch_fanuc_daily_records,
    fetch_live_daily_records,
    machines_by_oee_source_details,
    machines_by_oee_source,
)


class _FakeCollection:
    def __init__(self, docs):
        self._docs = docs
        self.find_queries = []

    def find(self, query=None, projection=None):
        self.find_queries.append((query, projection))
        return list(self._docs)


class _FakeCursor(list):
    def limit(self, _count):
        return self

    def max_time_ms(self, _milliseconds):
        return self


class _FakeCycleCollection:
    def __init__(self, docs):
        self.docs = docs
        self.find_calls = 0

    def find(self, query=None, projection=None):
        self.find_calls += 1
        return _FakeCursor(self.docs)


class _FakeCycleDB:
    def __init__(self, docs):
        self.collection = _FakeCycleCollection(docs)

    def __getitem__(self, _name):
        return self.collection

    def list_collection_names(self):
        return ["Mbd"]


class _FakeMtlinkDB:
    def __init__(self, machine_docs, mtlink_docs):
        self.machine_collection = _FakeCollection(machine_docs)
        self._mtlink_docs = mtlink_docs

    def __getitem__(self, name):
        if name == "mtlink_data":
            return _FakeCollection(self._mtlink_docs)
        return self.machine_collection

    def list_collection_names(self):
        return ["PMS_machine_info", "mtlink_data"]


MACHINES = [
    {"machine_name": "KM-BN-01", "machine_id": "KM-BN-01", "category": "fanuc"},
    {"machine_name": "KM-WL-01", "machine_id": "WL01", "category": "mbd"},
    {"machine_name": "KM-FC-01", "serial_number": "FC-99", "category": "fanuc_focas"},
    {"machine_name": "KM-XX-01", "category": ""},
]


class OeeReportSourceTests(SimpleTestCase):
    """Category lookup and source-selection helpers."""

    def test_mbd_cycle_docs_count_once_and_sum_cycle_runtime(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from core.oee_report_source import _mbd_cycle_doc_counts

        ist = ZoneInfo("Asia/Kolkata")
        start = datetime(2026, 8, 18, 8, 0, tzinfo=ist)
        end = datetime(2026, 8, 18, 16, 0, tzinfo=ist)
        docs = [
            {
                "source": "KM-WL-01",
                "cycle_start": "2026-08-18 09:00:00",
                "cycle_stop": "2026-08-18 09:01:00",
            },
            {
                "source": "KM-WL-01",
                "cycle_start": "2026-08-18 10:00:00",
                "cycle_stop": "2026-08-18 10:02:00",
            },
        ]

        result = _mbd_cycle_doc_counts(None, ["KM-WL-01"], start, end, cycle_docs=docs)

        self.assertEqual(result["KM-WL-01"]["part_count"], 2)
        self.assertEqual(result["KM-WL-01"]["run_time_seconds"], 180)

    def test_focas_cycle_docs_use_elapsed_time_and_down_time(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        ist = ZoneInfo("Asia/Kolkata")
        start = datetime(2026, 8, 18, 8, 0, tzinfo=ist)
        end = datetime(2026, 8, 18, 16, 0, tzinfo=ist)
        docs = [
            {
                "machine_name": "KM-FC-01",
                "cycle_start": "2026-08-18 09:00:00",
                "cycle_stop": "2026-08-18 09:01:00",
                "machine_down_time": 10,
            },
            {
                "machine_name": "KM-FC-01",
                "cycle_start": "2026-08-18 10:00:00",
                "cycle_stop": "2026-08-18 10:02:00",
                "machine_down_time": 5,
            },
        ]

        result = _focas_cycle_doc_counts(
            None, ["KM-FC-01"], start, end, cycle_docs=docs
        )

        self.assertEqual(result["KM-FC-01"]["part_count"], 2)
        self.assertEqual(result["KM-FC-01"]["run_time_seconds"], 180)
        self.assertEqual(result["KM-FC-01"]["downtime_seconds"], 15)

    def test_mbd_duration_tags_convert_milliseconds_and_sum_stations(self):
        runtime, downtime = _mbd_duration_stats(
            {
                "KM-BN-01": {
                    "OVER ALL RUN TIME": 2_000_000,
                    "MACHINE DOWN TIME STATION 1": 1_000_000,
                    "MACHINE DOWN TIME STATION 2": 500_000,
                }
            },
            "KM-BN-01",
        )

        self.assertEqual(runtime, 2000)
        self.assertEqual(downtime, 1500)

    def test_oee_rows_calculate_run_downtime_and_idle(self):
        from datetime import datetime, timezone

        start = datetime(2026, 8, 18, 8, 0, tzinfo=timezone.utc)
        end = datetime(2026, 8, 18, 11, 0, tzinfo=timezone.utc)
        rows = _oee_rows_from_counts(
            None,
            {
                "KM-FC-01": {
                    "part_count": 10,
                    "cycle_time": 120,
                    "run_time_seconds": 3600,
                    "downtime_seconds": 1800,
                    "runtime_from_cycles": True,
                }
            },
            start,
            end,
            "2026-08-18",
            "041",
            total_time_minutes=180,
            unplanned_map={},
        )

        self.assertEqual(rows[0]["run_time_seconds"], 3600)
        self.assertEqual(rows[0]["downtime_seconds"], 1800)
        self.assertEqual(rows[0]["idle_time_seconds"], 5400)
        self.assertEqual(rows[0]["availability"], 33.33)

    def test_prefetched_mbd_cycle_docs_preserve_window_counts(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from core.oee_report_source import _mbd_cycle_doc_counts

        ist = ZoneInfo("Asia/Kolkata")
        start = datetime(2026, 8, 18, 8, 0, tzinfo=ist)
        middle = datetime(2026, 8, 18, 16, 0, tzinfo=ist)
        end = datetime(2026, 8, 19, 8, 0, tzinfo=ist)
        docs = [
            {
                "source": "KM-WL-01",
                "cycle_start": "2026-08-18 09:00:00",
                "cycle_stop": "2026-08-18 09:01:00",
            },
            {
                "source": "KM-WL-01",
                "cycle_start": "2026-08-18 17:00:00",
                "cycle_stop": "2026-08-18 17:01:00",
            },
            {
                "source": "KM-WL-01",
                "cycle_start": "2026-08-19 09:00:00",
                "cycle_stop": "2026-08-19 09:01:00",
            },
        ]
        db = _FakeCycleDB(docs)

        legacy_first = _mbd_cycle_doc_counts(db, ["KM-WL-01"], start, middle)
        legacy_second = _mbd_cycle_doc_counts(db, ["KM-WL-01"], middle, end)
        db.collection.find_calls = 0
        prefetched = _fetch_mbd_cycle_docs_for_range(db, ["KM-WL-01"], start, end)
        first_window = _mbd_cycle_doc_counts(
            db, ["KM-WL-01"], start, middle, cycle_docs=prefetched
        )
        second_window = _mbd_cycle_doc_counts(
            db, ["KM-WL-01"], middle, end, cycle_docs=prefetched
        )

        self.assertEqual(first_window, legacy_first)
        self.assertEqual(second_window, legacy_second)
        self.assertEqual(db.collection.find_calls, 1)

    def test_norm_category_handles_fanuc_variants(self):
        self.assertEqual(_norm_category("FANUC"), "fanuc")
        self.assertEqual(_norm_category("Fanuc FOCAS"), "fanuc_focas")

    def test_split_uses_category_not_hardcoded_ids(self):
        db = _FakeMtlinkDB(MACHINES, [])
        fanuc, live = machines_by_oee_source(db)
        self.assertEqual(fanuc, ["KM-BN-01"])
        self.assertEqual(live, ["KM-FC-01", "KM-WL-01", "KM-XX-01"])

    def test_source_details_respect_selected_machine_filter(self):
        db = _FakeMtlinkDB(MACHINES, [])

        fanuc, mbd, focas = machines_by_oee_source_details(
            db, ["KM-BN-01", "KM-FC-01"]
        )

        self.assertEqual(fanuc, ["KM-BN-01"])
        self.assertEqual(mbd, [])
        self.assertEqual(focas, ["KM-FC-01"])
        query, _projection = db.machine_collection.find_queries[-1]
        self.assertIn("$or", query)

    def test_selected_fanuc_does_not_query_live(self):
        db = _FakeMtlinkDB(MACHINES, [])
        fanuc, live = machines_by_oee_source(db, "KM-BN-01")
        self.assertEqual(fanuc, ["KM-BN-01"])
        self.assertEqual(live, [])
        self.assertEqual(
            fetch_live_daily_records(db, live, "2026-08-17", "2026-08-17", None), []
        )

    def test_selected_machine_list_filters_multiple_sources(self):
        db = _FakeMtlinkDB(MACHINES, [])
        fanuc, live = machines_by_oee_source(db, ["KM-BN-01", "KM-WL-01"])

        self.assertEqual(fanuc, ["KM-BN-01"])
        self.assertEqual(live, ["KM-WL-01"])
        query = db.machine_collection.find_queries[-1][0]
        self.assertEqual(len(query["$or"]), 3)
        name_patterns = query["$or"][0]["machine_name"]["$in"]
        self.assertTrue(all(isinstance(pattern, re.Pattern) for pattern in name_patterns))
        self.assertTrue(any(pattern.fullmatch("km-bn-01") for pattern in name_patterns))

    def test_selected_non_fanuc_does_not_query_daily_oee(self):
        db = _FakeMtlinkDB(MACHINES, [])
        fanuc, live = machines_by_oee_source(db, "KM-WL-01")
        self.assertEqual(fanuc, [])
        self.assertEqual(live, ["KM-WL-01"])
        query = {}
        self.assertFalse(apply_fanuc_machine_filter(query, fanuc, "KM-WL-01"))
        self.assertNotIn("machine", query)

    def test_selected_by_machine_id_maps_to_canonical_name(self):
        db = _FakeMtlinkDB(MACHINES, [])
        fanuc, live = machines_by_oee_source(db, "WL01")
        self.assertEqual(fanuc, [])
        self.assertEqual(live, ["KM-WL-01"])

    def test_unknown_selected_machine_does_not_fallback_to_mbd(self):
        db = _FakeMtlinkDB(MACHINES, [])
        fanuc, live = machines_by_oee_source(db, "NO-SUCH-MACHINE")
        self.assertEqual(fanuc, [])
        self.assertEqual(live, [])

    def test_mtlink_events_are_bucketed_with_existing_window_overlap_rules(self):
        ist = ZoneInfo("Asia/Kolkata")
        first_start = datetime(2026, 8, 18, 8, 0, tzinfo=ist)
        boundary = datetime(2026, 8, 18, 16, 0, tzinfo=ist)
        final_end = datetime(2026, 8, 19, 0, 0, tzinfo=ist)
        windows = [(first_start, boundary), (boundary, final_end)]
        events = [
            {
                "start": datetime(2026, 8, 18, 15, 50, tzinfo=ist),
                "end": datetime(2026, 8, 18, 16, 0, tzinfo=ist),
            },
            {
                "start": datetime(2026, 8, 18, 16, 0, tzinfo=ist),
                "end": datetime(2026, 8, 18, 16, 10, tzinfo=ist),
            },
            {"start": datetime(2026, 8, 18, 17, 0, tzinfo=ist)},
        ]

        buckets = _bucket_mtlink_docs_by_window(events, windows)

        for index, (start, end) in enumerate(windows):
            expected = [
                event
                for event in events
                if _mtlink_event_overlaps_window(event, start, end)
            ]
            self.assertEqual(buckets[index], expected)

    def test_focas_delta_docs_keep_each_window_baseline(self):
        ist = ZoneInfo("Asia/Kolkata")
        first_start = datetime(2026, 8, 18, 8, 0, tzinfo=ist)
        middle = datetime(2026, 8, 19, 8, 0, tzinfo=ist)
        final_end = datetime(2026, 8, 20, 8, 0, tzinfo=ist)
        windows = [(first_start, middle), (middle, final_end)]
        docs = [
            {"cycle_start": datetime(2026, 8, 18, 5, 59, tzinfo=ist)},
            {"cycle_start": datetime(2026, 8, 18, 6, 0, tzinfo=ist)},
            {"cycle_start": datetime(2026, 8, 19, 7, 0, tzinfo=ist)},
            {"cycle_start": datetime(2026, 8, 19, 8, 0, tzinfo=ist)},
            {"cycle_start": datetime(2026, 8, 20, 8, 0, tzinfo=ist)},
        ]

        buckets = _bucket_focas_delta_docs_by_window(docs, windows)

        self.assertEqual(buckets[0], docs[1:3])
        self.assertEqual(buckets[1], docs[2:4])

    def test_fanuc_daily_fetches_one_machine_range_for_all_dates(self):
        ist = ZoneInfo("Asia/Kolkata")
        first_start = datetime(2026, 8, 18, 8, 0, tzinfo=ist)
        middle = datetime(2026, 8, 19, 8, 0, tzinfo=ist)
        final_end = datetime(2026, 8, 20, 8, 0, tzinfo=ist)
        day_windows = [
            (
                first_start.astimezone(timezone.utc),
                middle.astimezone(timezone.utc),
                first_start,
                middle,
                1440,
            ),
            (
                middle.astimezone(timezone.utc),
                final_end.astimezone(timezone.utc),
                middle,
                final_end,
                1440,
            ),
        ]
        db = object()

        with (
            patch(
                "core.oee_report_source.report_day_window_utc",
                side_effect=day_windows,
            ),
            patch(
                "core.oee_report_source._fetch_mtlink_docs_for_range",
                return_value=[],
            ) as fetch_docs,
            patch(
                "core.oee_report_source._fanuc_cycle_map_from_mtlink",
                return_value={},
            ) as build_cycle_map,
            patch(
                "core.oee_report_source.get_daily_planned_qty_map",
                return_value={},
            ),
            patch("core.oee_report_source._oee_rows_from_counts", return_value=[]),
            patch("core.oee_report_source.log_traceability"),
        ):
            result = fetch_fanuc_daily_records(
                db, ["M1"], "2026-08-18", "2026-08-19", "001"
            )

        self.assertEqual(result, [])
        fetch_docs.assert_called_once_with(db, ["M1"], first_start, final_end)
        self.assertEqual(build_cycle_map.call_count, 2)

    def test_live_daily_fetches_focas_ranges_once_for_all_dates(self):
        ist = ZoneInfo("Asia/Kolkata")
        first_start = datetime(2026, 8, 18, 8, 0, tzinfo=ist)
        middle = datetime(2026, 8, 19, 8, 0, tzinfo=ist)
        final_end = datetime(2026, 8, 20, 8, 0, tzinfo=ist)
        day_windows = [
            (
                first_start.astimezone(timezone.utc),
                middle.astimezone(timezone.utc),
                first_start,
                middle,
                1440,
            ),
            (
                middle.astimezone(timezone.utc),
                final_end.astimezone(timezone.utc),
                middle,
                final_end,
                1440,
            ),
        ]
        db = object()

        with (
            patch(
                "core.oee_report_source._categorise_live_machines",
                return_value=(set(), {"M1"}),
            ),
            patch(
                "core.oee_report_source.report_day_window_utc",
                side_effect=day_windows,
            ),
            patch(
                "core.oee_report_source._fetch_focas_cycle_docs_for_range",
                return_value=[],
            ) as fetch_cycle_docs,
            patch(
                "core.oee_report_source._fetch_focas_docs_for_range",
                return_value=[],
            ) as fetch_focas_docs,
            patch(
                "core.oee_report_source.count_each_cycle_map",
                return_value={},
            ),
            patch(
                "core.oee_report_source.get_daily_planned_qty_map",
                return_value={},
            ),
            patch(
                "core.oee_report_source.get_unplanned_downtime_map",
                return_value={},
            ),
            patch("core.oee_report_source._oee_rows_from_counts", return_value=[]),
            patch("core.oee_report_source.log_traceability"),
        ):
            result = fetch_live_daily_records(
                db, ["M1"], "2026-08-18", "2026-08-19", "001"
            )

        self.assertEqual(result, [])
        fetch_cycle_docs.assert_called_once_with(db, {"M1"}, first_start, final_end)
        fetch_focas_docs.assert_called_once_with(db, {"M1"}, first_start, final_end)

    def test_fanuc_filter_uses_canonical_name(self):
        query = {}
        self.assertTrue(apply_fanuc_machine_filter(query, ["KM-BN-01"], "km-bn-01"))
        self.assertEqual(query["machine"], "KM-BN-01")

    def test_machine_query_pushed_to_mongo(self):
        clause = _machine_query_clause(["KM-WL-01"])
        self.assertIn("$or", clause)
        names = clause["$or"][0]["machine_name"]["$in"]
        self.assertIn("KM-WL-01", names)

    def test_dedupe_keeps_first_date_machine_row(self):
        rows = [
            {"date": "2026-08-17", "machine": "KM-BN-01", "overall_oee": 80},
            {"date": "2026-08-17T08:00:00", "machine": "KM-BN-01", "overall_oee": 10},
            {"date": "2026-08-17", "machine": "KM-WL-01", "overall_oee": 50},
        ]
        out = dedupe_daily_rows(rows)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["overall_oee"], 80)

    def test_fanuc_mtlink_counts_non_zero_values_as_one(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        ist = ZoneInfo("Asia/Kolkata")
        start = datetime(2026, 8, 18, 8, 0, tzinfo=ist)
        end = datetime(2026, 8, 18, 16, 30, tzinfo=ist)
        mtlink_docs = [
            {
                "machine": "KM-TU-17",
                "source": "PartCounter",
                "start": "2026-08-18T09:00:00.000+05:30",
                "value": 130,
            },
            {
                "machine": "KM-TU-17",
                "source": "PartCounter",
                "start": "2026-08-18T10:00:00.000+05:30",
                "value": 129,
            },
            {
                "machine": "KM-TU-17",
                "source": "PartCounter",
                "start": "2026-08-18T11:00:00.000+05:30",
                "value": 0,
            },
            {
                "machine": "KM-TU-17",
                "source": "PartCounter",
                "start": "2026-08-18T17:00:00.000+05:30",
                "value": 120,
            },
        ]
        db = _FakeMtlinkDB(MACHINES, mtlink_docs)
        counts = _fanuc_mtlink_counts_for_window(db, ["KM-TU-17"], start, end)
        self.assertEqual(counts.get("KM-TU-17"), 2)

    def test_fanuc_mtlink_dedupes_dual_api_sources(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        ist = ZoneInfo("Asia/Kolkata")
        start = datetime(2026, 8, 18, 8, 0, tzinfo=ist)
        end = datetime(2026, 8, 19, 8, 0, tzinfo=ist)
        mtlink_docs = [
            {
                "machine": "KM-TU-25",
                "source": "PartCounter",
                "start": "2026-08-18T09:00:00.000+05:30",
                "value": 100,
            },
            {
                "machine": "KM-TU-25",
                "source": "PartsNum_path1",
                "start": "2026-08-18T09:00:00.000+05:30",
                "value": 100,
            },
            {
                "machine": "KM-TU-25",
                "source": "PartCounter",
                "start": "2026-08-18T10:00:00.000+05:30",
                "value": 101,
            },
        ]
        db = _FakeMtlinkDB(MACHINES, mtlink_docs)
        counts = _fanuc_mtlink_counts_for_window(db, ["KM-TU-25"], start, end)
        self.assertEqual(counts.get("KM-TU-25"), 2)

    def test_fanuc_mtlink_counts_counter_gaps(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        ist = ZoneInfo("Asia/Kolkata")
        start = datetime(2026, 8, 20, 8, 0, tzinfo=ist)
        end = datetime(2026, 8, 20, 16, 30, tzinfo=ist)
        mtlink_docs = [
            {
                "machine": "KM-TU-30",
                "source": "PartCounter",
                "start": "2026-08-20T08:05:00.000+05:30",
                "value": 1,
            },
            {
                "machine": "KM-TU-30",
                "source": "PartCounter",
                "start": "2026-08-20T08:10:00.000+05:30",
                "value": 2,
            },
            {
                "machine": "KM-TU-30",
                "source": "PartCounter",
                "start": "2026-08-20T10:20:00.000+05:30",
                "value": 66,
            },
        ]
        db = _FakeMtlinkDB(MACHINES, mtlink_docs)
        counts = _fanuc_mtlink_counts_for_window(db, ["KM-TU-30"], start, end)
        self.assertEqual(counts.get("KM-TU-30"), 66)

    def test_fanuc_mtlink_cycle_time_from_start_end(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        ist = ZoneInfo("Asia/Kolkata")
        start = datetime(2026, 8, 18, 8, 0, tzinfo=ist)
        end = datetime(2026, 8, 19, 8, 0, tzinfo=ist)
        mtlink_docs = [
            {
                "machine": "KM-TU-17",
                "source": "PartCounter",
                "start": "2026-08-18T09:00:00.000+05:30",
                "end": "2026-08-18T09:02:00.000+05:30",
                "value": 130,
            },
            {
                "machine": "KM-TU-17",
                "source": "PartCounter",
                "start": "2026-08-18T10:00:00.000+05:30",
                "end": "2026-08-18T10:04:00.000+05:30",
                "value": 131,
            },
        ]
        db = _FakeMtlinkDB(MACHINES, mtlink_docs)
        counts, cycle_times = _fanuc_mtlink_stats_for_window(
            db, ["KM-TU-17"], start, end
        )
        self.assertEqual(counts.get("KM-TU-17"), 2)
        self.assertEqual(cycle_times.get("KM-TU-17"), 180)

    def test_focas_day_count_uses_produced_delta(self):
        """Same logic as Mongo: sum(curr - prev) across the day window."""
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from core.oee_report_source import (
            _focas_delta_snapshot_from_docs,
            _focas_produced_from_series,
        )

        ist = ZoneInfo("Asia/Kolkata")
        start = datetime(2026, 8, 19, 8, 0, tzinfo=ist)
        end = datetime(2026, 8, 20, 8, 0, tzinfo=ist)

        # Baseline just before window: 100
        # In window: 200 (+100), 500 (+300), 50 reset (+50), 200 (+150) = 600
        self.assertEqual(_focas_produced_from_series(100, [200, 500, 50, 200]), 600)

        docs = [
            {
                "machine_name": "GR-TU-68",
                "cycle_start": "2026-08-19 07:59:00",
                "total_part_count": 100,
            },
            {
                "machine_name": "GR-TU-68",
                "cycle_start": "2026-08-19 09:00:00",
                "total_part_count": 200,
            },
            {
                "machine_name": "GR-TU-68",
                "cycle_start": "2026-08-19 18:00:00",
                "total_part_count": 500,
            },
            {
                "machine_name": "GR-TU-68",
                "cycle_start": "2026-08-20 02:00:00",
                "total_part_count": 50,
            },
            {
                "machine_name": "GR-TU-68",
                "cycle_start": "2026-08-20 07:00:00",
                "total_part_count": 200,
            },
        ]
        out = _focas_delta_snapshot_from_docs(docs, ["GR-TU-68"], start, end)
        self.assertEqual(out["GR-TU-68"]["total_part_count"], 600)
