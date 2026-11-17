"""Tests for Line Monitoring production-date shift windows.

Covers Shift 1/2/3, Shift 3 midnight crossing, All Shifts / Full Day,
IST timezone handling, and historical dates.

These tests exercise the existing _shift_window_bounds logic in
core/views/line_monitoring.py without changing shift definitions.
"""

import json
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import RequestFactory, SimpleTestCase

from core.utility.shift_utils import ShiftConfigurationError
from core.views.line_monitoring import (
    _build_oee_cycle_maps,
    _configured_working_shifts,
    _get_production_data,
    _shift_number_for_wall_time,
    _shift_window_bounds,
    _shift_working_seconds,
)

IST = ZoneInfo("Asia/Kolkata")
CONFIGURED_SHIFTS = [
    {
        "name": "Shift 1",
        "start_time": "08:00",
        "end_time": "16:30",
        "shift_type": "Working Shift",
        "display_order": 1,
        "is_active": True,
    },
    {
        "name": "Shift 2",
        "start_time": "16:30",
        "end_time": "01:00",
        "shift_type": "Working Shift",
        "display_order": 2,
        "is_active": True,
    },
    {
        "name": "Shift 3",
        "start_time": "01:00",
        "end_time": "08:00",
        "shift_type": "Working Shift",
        "display_order": 3,
        "is_active": True,
    },
]


class _Cursor(list):
    def sort(self, key, direction=1):
        super().sort(key=lambda item: item.get(key, 0), reverse=direction < 0)
        return self


class _ConfigCollection:
    def __init__(self, documents):
        self.documents = documents
        self.inserted = False

    def find(self, query, projection):
        return _Cursor(self.documents)

    def insert_one(self, document):
        self.inserted = True


class _ConfigDb:
    def __init__(self, documents):
        self.collection = _ConfigCollection(documents)

    def __getitem__(self, name):
        return self.collection


class _TraceCollection:
    def __init__(self, documents):
        self.documents = documents

    def find(self, query):
        bounds = query["timestamp"]
        machine_values = query["$or"][0]["machine_id"]["$in"]
        return [
            doc
            for doc in self.documents
            if bounds["$gte"] <= doc["timestamp"] < bounds["$lt"]
            and doc.get("machine_id") in machine_values
        ]


class _TraceDb:
    def __init__(self, documents):
        self.trace_collection = _TraceCollection(documents)

    def __getitem__(self, name):
        if name == "PMS_machine_info":
            return _ConfigCollection([])
        return self.trace_collection


class ShiftWindowBoundsTests(SimpleTestCase):
    """Production date drives the window (business date, not doc calendar date)."""

    def test_shift1_window_same_day(self):
        start, end = _shift_window_bounds("1", "2026-08-20", CONFIGURED_SHIFTS)
        self.assertEqual(start, datetime(2026, 8, 20, 8, 0, tzinfo=None))
        self.assertEqual(end, datetime(2026, 8, 20, 16, 30, tzinfo=None))

    def test_shift2_window_crosses_midnight(self):
        start, end = _shift_window_bounds("2", "2026-08-20", CONFIGURED_SHIFTS)
        self.assertEqual(start, datetime(2026, 8, 20, 16, 30, tzinfo=None))
        self.assertEqual(end, datetime(2026, 8, 21, 1, 0, tzinfo=None))

    def test_shift3_window_crosses_midnight(self):
        start, end = _shift_window_bounds("3", "2026-08-20", CONFIGURED_SHIFTS)
        # Shift 3 on business date 20 Aug begins 01:00 on 21 Aug, ends 08:00 on 21 Aug.
        self.assertEqual(start, datetime(2026, 8, 21, 1, 0, tzinfo=None))
        self.assertEqual(end, datetime(2026, 8, 21, 8, 0, tzinfo=None))

    def test_all_shifts_full_day_window(self):
        start, end = _shift_window_bounds("all", "2026-08-20", CONFIGURED_SHIFTS)
        self.assertEqual(start, datetime(2026, 8, 20, 8, 0, tzinfo=None))
        self.assertEqual(end, datetime(2026, 8, 21, 8, 0, tzinfo=None))

        start, end = _shift_window_bounds("fullday", "2026-08-20", CONFIGURED_SHIFTS)
        self.assertEqual(start, datetime(2026, 8, 20, 8, 0, tzinfo=None))
        self.assertEqual(end, datetime(2026, 8, 21, 8, 0, tzinfo=None))

    def test_historical_date(self):
        start, end = _shift_window_bounds("1", "2025-12-31", CONFIGURED_SHIFTS)
        self.assertEqual(start, datetime(2025, 12, 31, 8, 0, tzinfo=None))
        self.assertEqual(end, datetime(2025, 12, 31, 16, 30, tzinfo=None))

    def test_no_date_defaults_to_today_ist(self):
        start, end = _shift_window_bounds("all", None, CONFIGURED_SHIFTS)
        today_ist = datetime.now(IST).date()
        self.assertEqual(start.date(), today_ist)
        self.assertEqual(end.date(), today_ist + timedelta(days=1))

    def test_naive_wall_clock_returned(self):
        start, end = _shift_window_bounds("1", "2026-08-20", CONFIGURED_SHIFTS)
        self.assertIsNone(start.tzinfo)
        self.assertIsNone(end.tzinfo)


class ShiftNumberForWallTimeTests(SimpleTestCase):
    """Wall-clock hour/minute -> shift number, overnight-safe."""

    def test_shift1_morning(self):
        self.assertEqual(_shift_number_for_wall_time(8, 0, CONFIGURED_SHIFTS), 1)
        self.assertEqual(_shift_number_for_wall_time(12, 0, CONFIGURED_SHIFTS), 1)
        self.assertEqual(_shift_number_for_wall_time(16, 29, CONFIGURED_SHIFTS), 1)

    def test_shift2_afternoon_evening(self):
        self.assertEqual(_shift_number_for_wall_time(16, 30, CONFIGURED_SHIFTS), 2)
        self.assertEqual(_shift_number_for_wall_time(20, 0, CONFIGURED_SHIFTS), 2)
        self.assertEqual(_shift_number_for_wall_time(23, 59, CONFIGURED_SHIFTS), 2)

    def test_shift3_overnight(self):
        self.assertEqual(_shift_number_for_wall_time(0, 0, CONFIGURED_SHIFTS), 2)
        self.assertEqual(_shift_number_for_wall_time(1, 0, CONFIGURED_SHIFTS), 3)
        self.assertEqual(_shift_number_for_wall_time(7, 59, CONFIGURED_SHIFTS), 3)


class ConfiguredShiftTests(SimpleTestCase):
    shifts = [
        {"start_time": "06:00", "end_time": "13:00"},
        {"start_time": "13:00", "end_time": "21:00"},
        {"start_time": "21:00", "end_time": "06:00"},
    ]

    def test_custom_shift_windows_follow_config(self):
        self.assertEqual(
            _shift_window_bounds("1", "2026-08-20", self.shifts),
            (datetime(2026, 8, 20, 6), datetime(2026, 8, 20, 13)),
        )
        self.assertEqual(
            _shift_window_bounds("2", "2026-08-20", self.shifts),
            (datetime(2026, 8, 20, 13), datetime(2026, 8, 20, 21)),
        )
        self.assertEqual(
            _shift_window_bounds("3", "2026-08-20", self.shifts),
            (datetime(2026, 8, 20, 21), datetime(2026, 8, 21, 6)),
        )

    def test_custom_shift_windows_define_all_shifts_day(self):
        self.assertEqual(
            _shift_window_bounds("all", "2026-08-20", self.shifts),
            (datetime(2026, 8, 20, 6), datetime(2026, 8, 21, 6)),
        )

    def test_shift_filter_uses_database_display_order_identifier(self):
        configured = [
            {**self.shifts[0], "display_order": 10},
            {**self.shifts[1], "display_order": 20},
            {**self.shifts[2], "display_order": 30},
        ]

        self.assertEqual(
            _shift_window_bounds("20", "2026-08-20", configured),
            (datetime(2026, 8, 20, 13), datetime(2026, 8, 20, 21)),
        )
        self.assertEqual(_shift_working_seconds("30", configured), 8.5 * 3600)

    def test_custom_shift_times_drive_plan_working_seconds(self):
        self.assertEqual(_shift_working_seconds("1", self.shifts), 6.5 * 3600)
        self.assertEqual(_shift_working_seconds("2", self.shifts), 7.5 * 3600)
        self.assertEqual(_shift_working_seconds("3", self.shifts), 8.5 * 3600)
        self.assertEqual(_shift_working_seconds("all", self.shifts), 22.5 * 3600)

    def test_custom_times_classify_wall_clock(self):
        self.assertEqual(_shift_number_for_wall_time(6, 0, self.shifts), 1)
        self.assertEqual(_shift_number_for_wall_time(13, 0, self.shifts), 2)
        self.assertEqual(_shift_number_for_wall_time(21, 0, self.shifts), 3)
        self.assertEqual(_shift_number_for_wall_time(5, 59, self.shifts), 3)

    def test_dashboard_reads_changed_database_times_without_seeding(self):
        changed_config = [
            {**CONFIGURED_SHIFTS[0], "start_time": "06:00", "end_time": "13:00"},
            {**CONFIGURED_SHIFTS[1], "start_time": "13:00", "end_time": "21:00"},
            {**CONFIGURED_SHIFTS[2], "start_time": "21:00", "end_time": "06:00"},
        ]
        db = _ConfigDb(changed_config)

        loaded = _configured_working_shifts(db, "041")
        self.assertEqual(loaded, changed_config)
        self.assertEqual(
            _shift_window_bounds("all", "2026-08-20", loaded),
            (datetime(2026, 8, 20, 6), datetime(2026, 8, 21, 6)),
        )
        self.assertFalse(db.collection.inserted)

    def test_missing_database_config_raises_instead_of_using_defaults(self):
        db = _ConfigDb([])
        with self.assertRaises(ShiftConfigurationError):
            _configured_working_shifts(db, "041")
        self.assertFalse(db.collection.inserted)

    def test_invalid_or_noncontiguous_configuration_is_reported(self):
        invalid_time = [
            {**CONFIGURED_SHIFTS[0], "start_time": "not-a-time"},
            *CONFIGURED_SHIFTS[1:],
        ]
        with self.assertRaises(ShiftConfigurationError):
            _configured_working_shifts(_ConfigDb(invalid_time), "041")

        gap = [
            {**CONFIGURED_SHIFTS[0], "end_time": "16:29"},
            *CONFIGURED_SHIFTS[1:],
        ]
        with self.assertRaises(ShiftConfigurationError):
            _configured_working_shifts(_ConfigDb(gap), "041")

        incomplete_full_shift = [
            *CONFIGURED_SHIFTS[:2],
            {**CONFIGURED_SHIFTS[2], "end_time": "07:59"},
        ]
        with self.assertRaises(ShiftConfigurationError):
            _configured_working_shifts(_ConfigDb(incomplete_full_shift), "041")

    def test_half_open_boundaries_partition_full_shift_without_duplicates(self):
        production_date = "2026-08-20"
        windows = [
            _shift_window_bounds(str(index), production_date, CONFIGURED_SHIFTS)
            for index in range(1, 4)
        ]
        full_start, full_end = _shift_window_bounds(
            "all", production_date, CONFIGURED_SHIFTS
        )
        timestamps = {
            full_start - timedelta(microseconds=1),
            full_start,
            *(end for _, end in windows[:-1]),
            *(start for start, _ in windows[1:]),
            *(end - timedelta(microseconds=1) for _, end in windows),
            full_end - timedelta(microseconds=1),
            full_end,
        }
        docs = [
            {
                "_id": index,
                "timestamp": timestamp,
                "machine_id": "M-1",
                "flag": 1,
            }
            for index, timestamp in enumerate(sorted(timestamps))
        ]

        per_shift_total = 0
        for start, end in windows:
            per_shift_total += len(
                _get_production_data(_TraceDb(docs), "trace", ["M-1"], start, end)
            )
        full_shift_docs = _get_production_data(
            _TraceDb(docs), "trace", ["M-1"], full_start, full_end
        )

        self.assertEqual(per_shift_total, len(full_shift_docs))
        self.assertEqual(
            [doc["timestamp"] for doc in full_shift_docs],
            sorted(
                timestamp
                for timestamp in timestamps
                if full_start <= timestamp < full_end
            ),
        )


class ToWallClockTests(SimpleTestCase):
    """Timezone handling: stored UTC converted to IST wall clock (local = naive strip)."""

    def test_local_convention_strips_tz(self):
        from core.views.line_monitoring import _to_wall_clock

        ts = datetime(2026, 8, 20, 10, 30, tzinfo=IST)
        result = _to_wall_clock(ts, "local")
        self.assertEqual(result, datetime(2026, 8, 20, 10, 30))
        self.assertIsNone(result.tzinfo)

    def test_utc_convention_converts_to_ist(self):
        from core.views.line_monitoring import _to_wall_clock

        # Stored UTC 03:00 -> IST 08:30 same day
        ts = datetime(2026, 8, 20, 3, 0, tzinfo=dt_timezone.utc)
        result = _to_wall_clock(ts, "utc")
        self.assertEqual(result, datetime(2026, 8, 20, 8, 30))
        self.assertIsNone(result.tzinfo)

    def test_utc_convention_crosses_midnight(self):
        from core.views.line_monitoring import _to_wall_clock

        # Stored UTC 18:30 on 20 Aug -> IST 00:00 on 21 Aug
        ts = datetime(2026, 8, 20, 18, 30, tzinfo=dt_timezone.utc)
        result = _to_wall_clock(ts, "utc")
        self.assertEqual(result, datetime(2026, 8, 21, 0, 0))
        self.assertIsNone(result.tzinfo)

    def test_none_returns_none(self):
        from core.views.line_monitoring import _to_wall_clock

        self.assertIsNone(_to_wall_clock(None, "local"))
        self.assertIsNone(_to_wall_clock(None, "utc"))


class ProductionEventKeyTests(SimpleTestCase):
    """Dedup key priority: reference_id -> reference -> _id."""

    def test_reference_id_priority(self):
        from core.views.line_monitoring import _production_event_key

        doc = {"reference_id": 5001, "reference": "ref-1", "_id": "oid-1"}
        self.assertEqual(_production_event_key(doc), 5001)

    def test_reference_fallback(self):
        from core.views.line_monitoring import _production_event_key

        doc = {"reference": "ref-1", "_id": "oid-1"}
        self.assertEqual(_production_event_key(doc), "ref-1")

    def test_oid_fallback(self):
        from core.views.line_monitoring import _production_event_key

        doc = {"_id": "oid-1"}
        self.assertEqual(_production_event_key(doc), "oid-1")

    def test_empty_strings_skipped(self):
        from core.views.line_monitoring import _production_event_key

        doc = {"reference_id": "", "reference": "", "_id": "oid-1"}
        self.assertEqual(_production_event_key(doc), "oid-1")


class DedupProductionDocsTests(SimpleTestCase):
    """Keep latest snapshot per event, never over-count."""

    def test_keeps_latest_snapshot(self):
        from core.views.line_monitoring import _dedup_production_docs

        base = datetime(2026, 8, 20, 10, 0, tzinfo=IST)
        docs = [
            {"reference_id": 1, "work_order_count": 10, "timestamp": base},
            {
                "reference_id": 1,
                "work_order_count": 45,
                "timestamp": base + timedelta(minutes=30),
            },
            {"reference_id": 2, "work_order_count": 20, "timestamp": base},
        ]
        result = _dedup_production_docs(docs)
        self.assertEqual(len(result), 2)
        kept = {d["reference_id"]: d for d in result}
        self.assertEqual(kept[1]["work_order_count"], 45)
        self.assertEqual(kept[2]["work_order_count"], 20)

    def test_distinct_work_orders_retained(self):
        from core.views.line_monitoring import _dedup_production_docs

        base = datetime(2026, 8, 20, 10, 0, tzinfo=IST)
        docs = [
            {
                "reference_id": 1,
                "work_order": "WO-A",
                "work_order_count": 10,
                "timestamp": base,
            },
            {
                "reference_id": 2,
                "work_order": "WO-A",
                "work_order_count": 30,
                "timestamp": base,
            },
        ]
        result = _dedup_production_docs(docs)
        self.assertEqual(len(result), 2)

    def test_no_reference_uses_oid(self):
        from core.views.line_monitoring import _dedup_production_docs

        docs = [
            {"_id": "a", "work_order_count": 5},
            {"_id": "b", "work_order_count": 7},
        ]
        result = _dedup_production_docs(docs)
        self.assertEqual(len(result), 2)


class AggregationConsistencyTests(SimpleTestCase):
    """Part total must equal sum of its eligible machine quantities."""

    def test_part_total_equals_sum_of_machine_quantities(self):
        from core.views.line_monitoring import (
            _dedup_production_docs,
            _production_event_key,
        )

        base = datetime(2026, 8, 20, 10, 0, tzinfo=IST)
        docs = [
            # Same event snapshot duplicated -> dedup to one
            {
                "reference_id": 1,
                "machine_id": "M1",
                "part_name": "GEAR-001",
                "work_order": "WO-1",
                "work_order_count": 45,
                "flag": 0,
                "timestamp": base,
            },
            {
                "reference_id": 1,
                "machine_id": "M1",
                "part_name": "GEAR-001",
                "work_order": "WO-1",
                "work_order_count": 45,
                "flag": 0,
                "timestamp": base + timedelta(minutes=5),
            },
            # Next machine in same work order chain -> distinct event
            {
                "reference_id": 2,
                "machine_id": "M2",
                "part_name": "GEAR-001",
                "work_order": "WO-1",
                "work_order_count": 43,
                "flag": 0,
                "timestamp": base,
            },
            # Inactive flag -> excluded
            {
                "reference_id": 3,
                "machine_id": "M1",
                "part_name": "GEAR-001",
                "work_order": "WO-2",
                "work_order_count": 99,
                "flag": -1,
                "timestamp": base,
            },
            # Missing part_name -> excluded from part grouping
            {
                "reference_id": 4,
                "machine_id": "M1",
                "part_name": None,
                "work_order": "WO-3",
                "work_order_count": 10,
                "flag": 0,
                "timestamp": base,
            },
        ]
        deduped = _dedup_production_docs(docs)

        # Mirror the DB flag filter (0/1 active, missing active; -1/9/99 excluded)
        eligible = [
            d for d in deduped if d.get("flag") in (0, 1) or d.get("flag") is None
        ]

        # Aggregate per (part, machine)
        part_machine_qty = {}
        for doc in eligible:
            part = doc.get("part_name")
            machine = doc.get("machine_id")
            qty = int(float(doc.get("work_order_count") or 0))
            if not part:
                continue
            part_machine_qty[(part, machine)] = (
                part_machine_qty.get((part, machine), 0) + qty
            )

        part_total = sum(
            q for (p, _m), q in part_machine_qty.items() if p == "GEAR-001"
        )
        machine_sum = sum(
            q for (p, m), q in part_machine_qty.items() if p == "GEAR-001"
        )
        self.assertEqual(part_total, machine_sum)
        self.assertEqual(part_total, 88)  # 45 (M1) + 43 (M2)


class _FakeSourceCollection:
    def __init__(self, docs):
        self.docs = docs

    def find(self, _query=None, _projection=None):
        return list(self.docs)


class _FakeSourceDB:
    def __init__(self, collections):
        self.collections = {
            name: _FakeSourceCollection(docs) for name, docs in collections.items()
        }

    def list_collection_names(self):
        return list(self.collections)

    def __getitem__(self, name):
        return self.collections[name]


class CategoryMachineMetricTests(SimpleTestCase):
    def test_fanuc_focus_category_uses_focas_machine_metrics(self):
        from core.views.line_monitoring import _category_machine_metrics

        machine = {"machine_name": "KM-TU-17", "category": "FANUC Focus"}
        start = datetime(2026, 8, 20, 8, 0, tzinfo=IST)
        end = datetime(2026, 8, 20, 16, 30, tzinfo=IST)
        with (
            patch(
                "core.views.line_monitoring._mtlink_machine_metrics",
                return_value={},
            ) as mtlink,
            patch(
                "core.views.line_monitoring._mbd_machine_metrics",
                return_value={},
            ) as mbd,
            patch(
                "core.views.line_monitoring._focas_machine_metrics",
                return_value={"KM-TU-17": {"actual": 2}},
            ) as focas,
        ):
            result = _category_machine_metrics(None, [machine], start, end, "041")

        self.assertEqual(result["KM-TU-17"]["actual"], 2)
        mtlink.assert_called_once_with(None, [], start, end, "041")
        mbd.assert_called_once_with(None, [], start, end, "041")
        focas.assert_called_once_with(None, [machine], start, end, "041")

    def test_fanuc_uses_completed_count_and_deduplicates_event_keys(self):
        from core.views.line_monitoring import _mtlink_machine_metrics

        start = datetime(2026, 8, 20, 8, 0, tzinfo=IST)
        end = datetime(2026, 8, 20, 16, 30, tzinfo=IST)
        docs = [
            {
                "machine": "KM-TU-16",
                "source": "PartsNum_path1",
                "event_key": "event-1",
                "status": "completed",
                "count": 1,
                "value": 10,
                "start": "2026-08-20T09:00:00+05:30",
                "end": "2026-08-20T09:01:00+05:30",
            },
            {
                "machine": "KM-TU-16",
                "source": "PartsNum_path1",
                "event_key": "event-1",
                "status": "completed",
                "count": 1,
                "value": 10,
                "start": "2026-08-20T09:00:00+05:30",
                "end": "2026-08-20T09:02:00+05:30",
            },
            {
                "machine": "KM-TU-16",
                "source": "PartsNum_path1",
                "event_key": "event-2",
                "status": "open",
                "count": 1,
                "value": 11,
                "start": "2026-08-20T10:00:00+05:30",
                "end": "2026-08-20T10:01:00+05:30",
            },
            {
                "machine": "KM-TU-16",
                "source": "PartsNum_path1",
                "event_key": "event-3",
                "status": "completed",
                "count": 1,
                "value": 12,
                "start": "2026-08-20T16:30:00+05:30",
                "end": "2026-08-20T16:31:00+05:30",
            },
        ]
        db = _FakeSourceDB({"mtlink_data": docs})
        metrics = _mtlink_machine_metrics(
            db, [{"machine_name": "KM-TU-16"}], start, end, "041"
        )

        self.assertEqual(metrics["KM-TU-16"]["actual"], 1)
        self.assertEqual(metrics["KM-TU-16"]["part_count"], 10)
        self.assertEqual(metrics["KM-TU-16"]["cycle_seconds"], 120)
        self.assertIsNone(metrics["KM-TU-16"]["runtime_seconds"])

    def test_fanuc_counter_snapshot_fallback_handles_resets(self):
        from core.views.line_monitoring import _mtlink_machine_metrics

        start = datetime(2026, 8, 20, 8, 0, tzinfo=IST)
        end = datetime(2026, 8, 20, 16, 30, tzinfo=IST)
        docs = [
            {
                "machine_name": "KM-TU-13",
                "timestamp": "2026-08-20T07:00:00+05:30",
                "total_part_count": 100,
            },
            {
                "machine_name": "KM-TU-13",
                "timestamp": "2026-08-20T09:00:00+05:30",
                "total_part_count": 106,
            },
            {
                "machine_name": "KM-TU-13",
                "timestamp": "2026-08-20T10:00:00+05:30",
                "total_part_count": 2,
            },
        ]
        db = _FakeSourceDB({"mtlink_data": docs})
        metrics = _mtlink_machine_metrics(
            db, [{"machine_name": "KM-TU-13"}], start, end, "041"
        )

        self.assertEqual(metrics["KM-TU-13"]["actual"], 8)
        self.assertEqual(metrics["KM-TU-13"]["part_count"], 2)

    def test_mbd_counter_resets_and_millisecond_runtime_are_window_scoped(self):
        from core.views.line_monitoring import _mbd_machine_metrics

        start = datetime(2026, 8, 20, 8, 0, tzinfo=IST)
        end = datetime(2026, 8, 20, 16, 30, tzinfo=IST)
        docs = []
        for tag, values in (
            (
                "TOTAL PART COUNT",
                [
                    (datetime(2026, 8, 19, 8, 0), 100),
                    (datetime(2026, 8, 20, 9, 0), 110),
                    (datetime(2026, 8, 20, 10, 0), 2),
                ],
            ),
            (
                "OVER ALL RUN TIME",
                [
                    (datetime(2026, 8, 19, 8, 0), 1_000_000),
                    (datetime(2026, 8, 20, 9, 0), 1_100_000),
                    (datetime(2026, 8, 20, 10, 0), 100_000),
                ],
            ),
            ("MACHINE CYCLE TIME", [(datetime(2026, 8, 20, 10, 0), 48_000)]),
        ):
            docs.extend(
                {
                    "source": "KM-BN-01",
                    "tag": tag,
                    "timestamp": timestamp.replace(tzinfo=IST),
                    "value": value,
                }
                for timestamp, value in values
            )
        db = _FakeSourceDB({"Mbd": docs})

        metrics = _mbd_machine_metrics(
            db, [{"machine_name": "KM-BN-01"}], start, end, "041"
        )

        self.assertEqual(metrics["KM-BN-01"]["actual"], 12)
        self.assertEqual(metrics["KM-BN-01"]["part_count"], 2)
        self.assertEqual(metrics["KM-BN-01"]["cycle_seconds"], 48)
        self.assertEqual(metrics["KM-BN-01"]["runtime_seconds"], 200)

    def test_focas_cycle_docs_are_one_part_each_and_runtime_is_scoped(self):
        from core.views.line_monitoring import _focas_machine_metrics

        start = datetime(2026, 8, 20, 8, 0, tzinfo=IST)
        end = datetime(2026, 8, 20, 16, 30, tzinfo=IST)
        docs = [
            {
                "machine_name": "KM-TMC-22",
                "timestamp": "2026-08-20 07:00:00",
                "total_part_count": 100,
                "overall_run_time": 1500,
            },
            {
                "machine_name": "KM-TMC-22",
                "timestamp": "2026-08-20 09:01:00",
                "cycle_start": "2026-08-20 09:00:00",
                "cycle_stop": "2026-08-20 09:01:00",
                "machine_cycle_time": 60.5,
                "total_part_count": 101,
                "overall_run_time": 1560,
            },
            {
                "machine_name": "KM-TMC-22",
                "timestamp": "2026-08-20 10:01:30",
                "cycle_start": "2026-08-20 10:00:00",
                "cycle_stop": "2026-08-20 10:01:30",
                "machine_cycle_time": 90,
                "total_part_count": 102,
                "overall_run_time": 1590,
            },
        ]
        db = _FakeSourceDB({"machine_data": docs})

        metrics = _focas_machine_metrics(
            db, [{"machine_name": "KM-TMC-22"}], start, end, "041"
        )

        self.assertEqual(metrics["KM-TMC-22"]["actual"], 2)
        self.assertEqual(metrics["KM-TMC-22"]["part_count"], 102)
        self.assertEqual(metrics["KM-TMC-22"]["cycle_seconds"], 75)
        self.assertEqual(metrics["KM-TMC-22"]["runtime_seconds"], 90)


class DashboardChartAggregationTests(SimpleTestCase):
    def test_machine_becomes_idle_after_30_minutes_without_activity(self):
        from core.views.line_monitoring import (
            _build_dashboard_kpis_payload,
            _build_production_dashboard_payload,
        )

        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                current = cls(2026, 8, 20, 14, 15)
                return current.replace(tzinfo=tz) if tz else current

        machines = [
            {
                "machine_name": "M-OLD",
                "category": "other",
                "enabled": True,
                "status": "Active",
            },
            {
                "machine_name": "M-RECENT",
                "category": "other",
                "enabled": True,
                "status": "Active",
            },
            {
                "machine_name": "M-ZERO-RECENT",
                "category": "other",
                "enabled": True,
                "status": "Active",
            },
        ]
        docs = [
            {
                "_canonical_machine": "M-OLD",
                "timestamp": datetime(2026, 8, 20, 13, 44),
                "work_order_count": 0,
            },
            {
                "_canonical_machine": "M-RECENT",
                "timestamp": datetime(2026, 8, 20, 13, 46),
                "work_order_count": 1,
            },
            {
                "_canonical_machine": "M-ZERO-RECENT",
                "timestamp": datetime(2026, 8, 20, 13, 46),
                "work_order_count": 0,
            },
        ]

        with (
            patch(
                "core.views.line_monitoring._configured_working_shifts",
                return_value=CONFIGURED_SHIFTS,
            ),
            patch(
                "core.views.line_monitoring._machines_for_line",
                return_value=machines,
            ),
            patch(
                "core.views.line_monitoring._build_oee_cycle_maps",
                return_value={"parts": {}, "machines": {}},
            ),
            patch(
                "core.views.line_monitoring._timestamp_convention",
                return_value="local",
            ),
            patch(
                "core.views.line_monitoring._trace_collection_name",
                return_value="trace",
            ),
            patch(
                "core.views.line_monitoring._get_production_data",
                return_value=docs,
            ),
            patch(
                "core.views.line_monitoring._category_machine_metrics",
                return_value={},
            ),
            patch(
                "core.views.line_monitoring._unplanned_downtime_minutes",
                return_value={},
            ),
            patch(
                "core.views.line_monitoring._rad_trace_summary_actual",
                return_value=0,
            ),
            patch("core.views.line_monitoring.datetime", FrozenDateTime),
        ):
            payload = _build_production_dashboard_payload(
                None, "041", "Line 1", "2026-08-20", "all"
            )
            kpis = _build_dashboard_kpis_payload(
                None, "041", "Line 1", "2026-08-20", "all", "", ""
            )

        self.assertEqual(payload["running"], 1)
        self.assertEqual(payload["idle"], 2)
        self.assertEqual((kpis["running"], kpis["idle"]), (1, 2))
        self.assertEqual(
            [card["today_production"] for card in payload["machine_cards"]],
            [0, 1, 0],
        )
        self.assertEqual(
            [card["status"] for card in payload["machine_cards"]],
            ["Idle", "Running", "Idle"],
        )
        self.assertEqual(
            [card["status_class"] for card in payload["machine_cards"]],
            ["idle", "running", "idle"],
        )
        self.assertEqual(
            [card["idle_time_display"] for card in payload["machine_cards"]],
            ["00 h 31 m 00 s", "—", "00 h 29 m 00 s"],
        )
        self.assertEqual(
            [card["unplanned_downtime_display"] for card in payload["machine_cards"]],
            ["—", "—", "—"],
        )

    def test_part_lookup_resolves_trace_part_names_to_part_numbers(self):
        from core.views.line_monitoring import _part_number_lookup

        class PartCollection:
            def find(self, _query, _projection):
                return [
                    {
                        "_id": "part-id-1",
                        "part_number": "PN-100",
                        "part_name": "Finished Part",
                    }
                ]

        class PartDB:
            def __getitem__(self, _collection_name):
                return PartCollection()

        display_names = {}
        numbers_by_name = {}
        numbers_by_id = _part_number_lookup(PartDB(), display_names, numbers_by_name)

        self.assertEqual(numbers_by_id, {"part-id-1": "PN-100"})
        self.assertEqual(numbers_by_name, {"finished part": "PN-100"})
        self.assertEqual(display_names["PN-100"], "Finished Part")

    def test_trace_panels_share_all_records_and_selected_part_filter(self):
        from core.views.line_monitoring import _build_production_dashboard_payload

        machines = [
            {
                "machine_name": "M-1",
                "category": "other",
                "enabled": True,
                "status": "Active",
            }
        ]
        docs = [
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 8, 5),
                "work_order_count": 2,
                "wo_qty": 8,
                "work_order": "WO-1",
                "part_name": "P-1",
                "operator_id": "OP-1",
            },
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 8, 45),
                "work_order_count": 3,
                "wo_qty": 8,
                "work_order": "WO-2",
                "part_name": "P-1",
                "operator_id": "OP-1",
            },
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 9, 10),
                "work_order_count": 5,
                "wo_qty": 10,
                "work_order": "WO-3",
                "part_name": "P-2",
                "operator_id": "OP-2",
            },
        ]

        def cycle_maps(_db, _machine_names, plant_code=None, part_names=None):
            part_names.update({"P-1": "Part One", "P-2": "Part Two"})
            return {
                "parts": {"P-1": {"M-1": 60}, "P-2": {"M-1": 120}},
                "machines": {"M-1": 60},
            }

        with (
            patch(
                "core.views.line_monitoring._configured_working_shifts",
                return_value=CONFIGURED_SHIFTS,
            ),
            patch(
                "core.views.line_monitoring._machines_for_line",
                return_value=machines,
            ),
            patch(
                "core.views.line_monitoring._build_oee_cycle_maps",
                side_effect=cycle_maps,
            ),
            patch(
                "core.views.line_monitoring._timestamp_convention",
                return_value="local",
            ),
            patch(
                "core.views.line_monitoring._trace_collection_name",
                return_value="trace",
            ),
            patch(
                "core.views.line_monitoring._get_production_data",
                return_value=docs,
            ),
            patch(
                "core.views.line_monitoring._category_machine_metrics",
                return_value={},
            ),
        ):
            payload = _build_production_dashboard_payload(
                None, "041", "Line 1", "2026-08-20", "1"
            )
            filtered_payload = _build_production_dashboard_payload(
                None, "041", "Line 1", "2026-08-20", "1", part_number="P-2"
            )

        self.assertEqual(payload["trace_total_production"], 0)
        self.assertFalse(payload["hourly_data_available"])
        self.assertEqual(sum(payload["hourly_units"]), 0)
        self.assertEqual(sum(row["quantity"] for row in payload["part_wise"]), 10)
        self.assertEqual(payload["production_summary"], [])
        self.assertEqual(payload["summary_actual"], 0)
        self.assertEqual(
            {(row["part_no"], row["wo"], row["name"]) for row in payload["part_wise"]},
            {
                ("P-1", "WO-1", "Part One"),
                ("P-1", "WO-2", "Part One"),
                ("P-2", "WO-3", "Part Two"),
            },
        )
        self.assertEqual(
            payload["trace_total_target"],
            sum(row["target"] for row in payload["part_wise"]),
        )
        self.assertEqual(
            payload["trace_achievement"],
            round(
                payload["trace_total_production"] / payload["trace_total_target"] * 100,
                1,
            ),
        )

        self.assertEqual(filtered_payload["trace_total_production"], 0)
        self.assertFalse(filtered_payload["hourly_data_available"])
        self.assertEqual(sum(filtered_payload["hourly_units"]), 0)
        self.assertEqual(
            sum(row["quantity"] for row in filtered_payload["part_wise"]), 5
        )
        self.assertEqual(filtered_payload["production_summary"], [])
        self.assertEqual(filtered_payload["summary_actual"], 0)
        self.assertEqual(filtered_payload["part_wise"][0]["part_no"], "P-2")

    def test_summary_and_hourly_chart_use_category_hourly_source(self):
        from core.views.line_monitoring import _build_production_dashboard_payload

        machines = [
            {
                "machine_name": "M-1",
                "category": "fanuc",
                "enabled": True,
                "status": "Active",
            }
        ]
        docs = [
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 9, 10),
                "work_order_count": 3,
                "wo_qty": 100,
                "work_order": "WO-1",
                "part_name": "M-1",
                "operator_id": "OP-1",
            }
        ]
        source_rows = [
            {"hour": "2026-08-20 08:00", "M-1": 2},
            {"hour": "2026-08-20 09:00", "M-1": 4},
        ]

        with (
            patch(
                "core.views.line_monitoring._configured_working_shifts",
                return_value=CONFIGURED_SHIFTS,
            ),
            patch(
                "core.views.line_monitoring._machines_for_line",
                return_value=machines,
            ),
            patch(
                "core.views.line_monitoring._build_oee_cycle_maps",
                return_value={
                    "parts": {"P-1": {"M-1": 60}},
                    "machines": {"M-1": 60},
                    "part_numbers_by_name": {"m-1": "P-1"},
                },
            ),
            patch(
                "core.views.line_monitoring._timestamp_convention",
                return_value="local",
            ),
            patch(
                "core.views.line_monitoring._trace_collection_name",
                return_value="trace",
            ),
            patch(
                "core.views.line_monitoring._get_production_data",
                return_value=docs,
            ),
            patch(
                "core.views.line_monitoring._category_machine_metrics",
                return_value={
                    "M-1": {
                        "actual": 6,
                        "part_count": 6,
                        "cycle_seconds": 60,
                        "runtime_seconds": None,
                        "source": "mtlink_data",
                    }
                },
            ),
            patch(
                "core.views.hourlyreport._get_hourly_data",
                return_value=(source_rows, [], ["M-1"]),
            ) as hourly_source,
            patch(
                "core.views.hourlyreport._machine_plan_metadata",
                return_value={"M-1": {"part_number": "P-1"}},
            ),
        ):
            payload = _build_production_dashboard_payload(
                None, "041", "Line 1", "2026-08-20", "1"
            )

        hourly_source.assert_called_once()
        self.assertEqual(payload["hourly_units"][:2], [2, 4])
        self.assertEqual(payload["trace_total_production"], 6)
        self.assertEqual(sum(payload["hourly_units"]), 6)
        self.assertEqual(payload["summary_actual"], 6)
        self.assertEqual(payload["summary_planned"], 480)
        self.assertEqual(
            payload["production_summary"],
            [
                {
                    "label": "P-1",
                    "count": 6,
                    "planned": 480,
                    "share": 100.0,
                    "color": "#06d6a0",
                }
            ],
        )
        self.assertEqual(
            payload["trace_achievement"],
            round(
                payload["trace_total_production"] / payload["trace_total_target"] * 100,
                1,
            ),
        )

    def test_machine_card_actual_uses_category_source_with_part_filter(self):
        from core.views.line_monitoring import _build_production_dashboard_payload

        machines = [
            {
                "machine_name": "M-1",
                "category": "fanuc",
                "enabled": True,
                "status": "Active",
            }
        ]
        docs = [
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 9, 0),
                "work_order_count": 24,
                "work_order": "WO-1",
                "part_name": "PMD3841",
            }
        ]

        with (
            patch(
                "core.views.line_monitoring._configured_working_shifts",
                return_value=CONFIGURED_SHIFTS,
            ),
            patch(
                "core.views.line_monitoring._machines_for_line",
                return_value=machines,
            ),
            patch(
                "core.views.line_monitoring._build_oee_cycle_maps",
                return_value={"parts": {}, "machines": {}},
            ),
            patch(
                "core.views.line_monitoring._timestamp_convention",
                return_value="local",
            ),
            patch(
                "core.views.line_monitoring._trace_collection_name",
                return_value="trace",
            ),
            patch(
                "core.views.line_monitoring._get_production_data",
                return_value=docs,
            ),
            patch(
                "core.views.line_monitoring._category_machine_metrics",
                return_value={
                    "M-1": {
                        "actual": 149,
                        "part_count": 148,
                        "cycle_seconds": 151,
                        "runtime_seconds": None,
                        "source": "mtlink_data",
                    }
                },
            ),
            patch(
                "core.views.hourlyreport._machine_plan_metadata",
                return_value={},
            ),
            patch(
                "core.views.hourlyreport._get_hourly_data",
                return_value=([], [], []),
            ),
        ):
            payload = _build_production_dashboard_payload(
                None,
                "041",
                "Line 1",
                "2026-08-20",
                "all",
                part_number="PMD3841",
            )

        self.assertEqual(payload["machine_cards"][0]["today_production"], 149)
        self.assertEqual(payload["machine_cards"][0]["actual_source"], "mtlink_data")
        self.assertEqual(payload["total_production"], 149)
        self.assertEqual(payload["part_wise"][0]["quantity"], 24)
        self.assertIsNone(payload["part_wise"][0]["target"])
        self.assertIsNone(payload["part_wise"][0]["achievement"])
        self.assertIsNone(payload["trace_total_target"])
        self.assertIsNone(payload["trace_achievement"])

    def test_card_cycle_uses_active_part_mapping_and_plan_uses_machine_cycle(self):
        from core.views.line_monitoring import _build_production_dashboard_payload

        machines = [
            {
                "machine_name": "M-1",
                "category": "fanuc",
                "enabled": True,
                "status": "Active",
            }
        ]
        docs = [
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 9, 0),
                "work_order_count": 1,
                "part_name": "P-1",
            }
        ]

        payloads = {}
        with (
            patch(
                "core.views.line_monitoring._configured_working_shifts",
                return_value=CONFIGURED_SHIFTS,
            ),
            patch(
                "core.views.line_monitoring._machines_for_line",
                return_value=machines,
            ),
            patch(
                "core.views.line_monitoring._build_oee_cycle_maps",
                return_value={
                    "parts": {"P-1": {"M-1": 60}},
                    "machines": {"M-1": 120},
                },
            ),
            patch(
                "core.views.line_monitoring._timestamp_convention",
                return_value="local",
            ),
            patch(
                "core.views.line_monitoring._trace_collection_name",
                return_value="trace",
            ),
            patch(
                "core.views.line_monitoring._get_production_data",
                return_value=docs,
            ),
            patch(
                "core.views.line_monitoring._category_machine_metrics",
                return_value={
                    "M-1": {
                        "actual": 1,
                        "part_count": 1,
                        "cycle_seconds": 300,
                        "runtime_seconds": None,
                        "source": "fanuc",
                    }
                },
            ),
            patch(
                "core.views.hourlyreport._get_hourly_data",
                return_value=([], [], ["M-1"]),
            ),
            patch(
                "core.views.hourlyreport._machine_plan_metadata",
                return_value={"M-1": {"part_number": "P-1"}},
            ),
        ):
            for shift_filter in ("all", "1", "2", "3"):
                payloads[shift_filter] = _build_production_dashboard_payload(
                    None,
                    "041",
                    "Line 1",
                    "2026-08-20",
                    shift_filter,
                )

        expected_targets = {"all": 675, "1": 240, "2": 240, "3": 195}
        for shift_filter, payload in payloads.items():
            machine_card = payload["machine_cards"][0]
            self.assertEqual(machine_card["cycle_time_seconds"], 60)
            self.assertEqual(machine_card["cycle_time"], "1.00")
            self.assertEqual(machine_card["target"], expected_targets[shift_filter])

    def test_oee_cycle_map_uses_active_part_machine_entries_and_parses_time(self):
        documents = [
            {
                "part_name": "PMD3841",
                "processes": [
                    {
                        "process": [
                            {
                                "processno": "2",
                                "isChecked": 0,
                                "machines": [
                                    {
                                        "machineName": "KM-TU-16",
                                        "processStatus": "Active",
                                        "cycleTime": "01:30",
                                    },
                                    {
                                        "machineName": "KM-TU-30",
                                        "processStatus": "Active",
                                        "cycleTime": "01:30",
                                    },
                                ],
                            }
                        ]
                    }
                ],
            },
            {
                "part_name": "PART-12",
                "processes": [
                    {
                        "process": [
                            {
                                "processno": "1",
                                "isChecked": 1,
                                "machines": [
                                    {
                                        "machineName": "KM-TU-16",
                                        "processStatus": "Active",
                                        "cycleTime": "12:00",
                                        "setupTime": "12:00",
                                    },
                                    {
                                        "machineName": "KM-TU-30",
                                        "processStatus": "Inactive",
                                        "cycleTime": "00:30",
                                    },
                                ],
                            }
                        ]
                    }
                ],
            },
        ]

        class _OeeCollection:
            def find(self, query, projection):
                return documents

        class _OeeDb:
            def __getitem__(self, collection_name):
                return _OeeCollection()

        with (
            patch(
                "core.views.line_monitoring._build_machine_alias_map",
                return_value={},
            ),
            patch(
                "core.views.line_monitoring._part_number_lookup",
                return_value={},
            ),
        ):
            cycle_maps = _build_oee_cycle_maps(
                _OeeDb(), ["KM-TU-16", "KM-TU-30"], plant_code="041"
            )

        self.assertEqual(cycle_maps["parts"]["PMD3841"]["KM-TU-16"], 90)
        self.assertEqual(cycle_maps["parts"]["PMD3841"]["KM-TU-30"], 90)
        self.assertEqual(cycle_maps["parts"]["PART-12"]["KM-TU-16"], 720)
        self.assertEqual(cycle_maps["part_plan_seconds"]["PART-12"]["KM-TU-16"], 1440)
        self.assertNotIn("KM-TU-30", cycle_maps["parts"]["PART-12"])
        self.assertEqual(cycle_maps["machines"]["KM-TU-16"], 90)
        self.assertEqual(cycle_maps["machine_plan_seconds"]["KM-TU-16"], 90)

    def test_hourly_trace_units_and_unique_operators_follow_buckets(self):
        from core.views.line_monitoring import _build_production_dashboard_payload

        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                current = cls(2026, 8, 20, 14, 15)
                return current.replace(tzinfo=tz) if tz else current

        machines = [
            {
                "machine_name": "M-1",
                "category": "fanuc",
                "enabled": True,
                "status": "Active",
            }
        ]
        docs = [
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 8, 5),
                "work_order_count": 2,
                "work_order": "WO-1",
                "part_name": "P-1",
                "operator_id": "OP-1",
            },
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 8, 40),
                "work_order_count": 3,
                "work_order": "WO-2",
                "part_name": "P-2",
                "operator_id": "OP-1",
            },
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 8, 50),
                "work_order_count": 1,
                "work_order": "WO-3",
                "part_name": "P-3",
                "operator_id": "OP-2",
            },
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 9, 10),
                "work_order_count": 4,
                "work_order": "WO-4",
                "part_name": "P-4",
                "operator_id": "OP-2",
            },
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 12, 10),
                "work_order_count": 5,
                "work_order": "WO-5",
                "part_name": "P-5",
                "operator_id": "",
            },
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 13, 10),
                "work_order_count": 2,
                "work_order": "WO-6",
                "part_name": "P-6",
                "operator_id": "",
            },
            {
                "_canonical_machine": "M-1",
                "timestamp": datetime(2026, 8, 20, 14, 10),
                "work_order": "WO-7",
                "operator_id": "OP-3",
            },
        ]
        shifts = [
            {"name": "Shift 1", "start_time": "08:00", "end_time": "16:30"},
            {"name": "Shift 2", "start_time": "16:30", "end_time": "01:00"},
            {"name": "Shift 3", "start_time": "01:00", "end_time": "08:00"},
        ]

        with (
            patch(
                "core.views.line_monitoring._configured_working_shifts",
                return_value=shifts,
            ),
            patch(
                "core.views.line_monitoring._machines_for_line",
                return_value=machines,
            ),
            patch(
                "core.views.line_monitoring._build_oee_cycle_maps",
                return_value={
                    "parts": {f"P-{index}": {"M-1": 150} for index in range(1, 7)},
                    "machines": {"M-1": 150},
                },
            ),
            patch(
                "core.views.line_monitoring._timestamp_convention",
                return_value="local",
            ),
            patch(
                "core.views.line_monitoring._trace_collection_name",
                return_value="trace",
            ),
            patch(
                "core.views.line_monitoring._get_production_data",
                return_value=docs,
            ),
            patch(
                "core.views.line_monitoring._category_machine_metrics",
                return_value={
                    "M-1": {
                        "actual": 15,
                        "part_count": 12,
                        "cycle_seconds": 150,
                        "runtime_seconds": None,
                        "source": "fanuc",
                    }
                },
            ),
            patch(
                "core.views.hourlyreport._get_hourly_data",
                return_value=(
                    [
                        {"hour": f"2026-08-20 {hour:02d}:00", "M-1": count}
                        for hour, count in zip(range(8, 15), [6, 4, 0, 0, 5, 2, 0])
                    ],
                    [],
                    ["M-1"],
                ),
            ),
            patch(
                "core.views.hourlyreport._machine_plan_metadata",
                return_value={"M-1": {"part_number": "P-1"}},
            ),
            patch("core.views.line_monitoring.datetime", FrozenDateTime),
        ):
            payload = _build_production_dashboard_payload(
                None, "041", "Line 1", "2026-08-20", "1"
            )

        self.assertEqual(payload["hourly_units"][:6], [6, 4, 0, 0, 5, 2])
        self.assertEqual(payload["hourly_operators"][:5], [2, 1, 0, 0, 0])
        self.assertEqual(payload["hourly_units"][6], 0)
        self.assertEqual(payload["hourly_operators"][6], 1)
        self.assertTrue(payload["hourly_data_available"])
        self.assertTrue(payload["hourly_operator_data_available"])
        self.assertEqual(payload["hourly_current_index"], 6)
        self.assertEqual(payload["hourly_labels"][-1], "14-15")
        self.assertEqual(len(payload["hourly_labels"]), 7)
        self.assertEqual(payload["trace_total_production"], 17)
        self.assertEqual(
            [
                (
                    option["value"],
                    option["label"],
                    option["start_day_offset"],
                    option["end_day_offset"],
                )
                for option in payload["shift_options"]
            ],
            [
                ("1", "Shift 1 (08:00 - 16:30)", 0, 0),
                ("2", "Shift 2 (16:30 - 01:00)", 0, 1),
                ("3", "Shift 3 (01:00 - 08:00)", 1, 1),
            ],
        )
        self.assertEqual(payload["full_shift_start_time"], "08:00")
        self.assertEqual(payload["full_shift_end_time"], "08:00")
        self.assertEqual(payload["full_shift_start_day_offset"], 0)
        self.assertEqual(payload["full_shift_end_day_offset"], 1)
        self.assertEqual(payload["machine_cards"][0]["cycle_time"], "2.50")
        self.assertEqual(payload["machine_cards"][0]["cycle_time_seconds"], 150)
        self.assertEqual(
            payload["machine_cards"][0]["achievement_scale"],
            min(payload["machine_cards"][0]["achievement"], 100) / 100,
        )
        self.assertEqual(
            payload["machine_cards"][0]["achievement_width"],
            100 * payload["machine_cards"][0]["achievement_scale"],
        )
        self.assertEqual(payload["machine_cards"][0]["achievement_width"], 7.8)
        self.assertEqual(payload["machine_cards"][0]["today_production"], 15)
        self.assertEqual(payload["machine_cards"][0]["part_count"], 12)
        self.assertEqual(payload["machine_cards"][0]["achievement"], 7.8)
        self.assertEqual(len(payload["production_summary"]), 1)
        self.assertEqual(sum(row["count"] for row in payload["production_summary"]), 17)
        self.assertEqual(payload["production_summary"][0]["label"], "P-1")
        self.assertEqual(
            len({item["color"] for item in payload["production_summary"]}), 1
        )


class ProductionDashboardShellTests(SimpleTestCase):
    def test_dashboard_cache_backend_is_redis(self):
        from django.conf import settings

        self.assertEqual(
            settings.CACHES["default"]["BACKEND"],
            "django.core.cache.backends.redis.RedisCache",
        )

    def test_machine_plan_uses_selected_part_cycle_time_and_shift_target(self):
        from core.views.line_monitoring import _build_machine_plan_payload

        machines = [
            {
                "machine_name": "M-1",
                "enabled": True,
                "status": "Active",
            }
        ]
        cycle_maps = {
            "parts": {"P-1": {"M-1": 60}},
            "part_plan_seconds": {"P-1": {"M-1": 90}},
            "machines": {"M-1": 30},
            "machine_plan_seconds": {"M-1": 45},
        }

        with (
            patch(
                "core.views.line_monitoring._machines_for_line",
                return_value=machines,
            ),
            patch(
                "core.views.line_monitoring._configured_working_shifts",
                return_value=CONFIGURED_SHIFTS,
            ),
            patch(
                "core.views.line_monitoring._shift_working_seconds",
                return_value=3600,
            ),
            patch(
                "core.views.line_monitoring._build_oee_cycle_maps",
                return_value=cycle_maps,
            ),
        ):
            payload, cycle_data = _build_machine_plan_payload(
                None, "041", "RAD", "2026-10-30", "1", "P-1"
            )

        self.assertEqual(payload["machine_cards"][0]["cycle_time_seconds"], 60)
        self.assertEqual(payload["machine_cards"][0]["target"], 40)
        self.assertEqual(payload["machine_cards"][0]["status"], "Idle")
        self.assertEqual(cycle_data[0], cycle_maps)

    def test_kpi_request_does_not_build_full_dashboard(self):
        from core.views import line_monitoring

        class LineCollection:
            def find_one(self, _query):
                return {"line_name": "RAD"}

        class DashboardDb:
            def __getitem__(self, _name):
                return LineCollection()

        cycle_data = ({}, {})
        kpis = {
            "line_name": "RAD",
            "production_date": "2026-10-30",
            "period_label": "30 Oct 2026",
            "shift_filter": "all",
            "work_order_filter": "",
            "part_filter": "",
            "total_machines": 2,
            "running": 1,
            "idle": 1,
            "stopped": 0,
            "active_operator_count": 1,
            "total_production": 10,
            "total_target": 20,
            "achievement": 50,
            "ring_offset": 50,
            "has_production": True,
            "window_start": "30 Oct 2026 08:00",
            "window_end": "31 Oct 2026 08:00",
            "available_work_orders": [],
            "available_parts": [],
        }
        request = RequestFactory().get(
            "/line-monitoring/production-dashboard/api/kpis/",
            {"line": "RAD", "date": "2026-10-30", "shift": "all"},
        )
        request.session = {"user_id": "test-user", "plant_code": "041"}

        with (
            patch(
                "core.views.line_monitoring.get_db_connection_machine",
                return_value=DashboardDb(),
            ),
            patch(
                "core.views.line_monitoring.cache.get",
                return_value=cycle_data,
            ),
            patch(
                "core.views.line_monitoring._build_dashboard_kpis_payload",
                return_value={**kpis, "_cycle_data": cycle_data},
            ) as build_kpis,
            patch(
                "core.views.line_monitoring._build_production_dashboard_payload"
            ) as build_full,
        ):
            response = line_monitoring.line_monitoring_dashboard_kpis_api(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["data"], kpis)
        build_kpis.assert_called_once()
        build_full.assert_not_called()

    def test_kpi_builder_returns_kpis_without_summary_sections(self):
        from core.views.line_monitoring import _build_dashboard_kpis_payload

        machines = [
            {
                "machine_name": "M-1",
                "category": "other",
                "enabled": True,
                "status": "Active",
            }
        ]
        cycle_data = (
            {
                "machines": {"M-1": 60},
                "parts": {},
                "part_numbers": {},
                "part_numbers_by_name": {},
            },
            {},
        )
        trace_docs = [
            {
                "_canonical_machine": "M-1",
                "work_order": "WO-1",
                "part_name": "P-1",
                "part_number": "P-1",
                "work_order_count": 4,
                "operator_id": "OP-1",
            }
        ]

        with (
            patch(
                "core.views.line_monitoring._configured_working_shifts",
                return_value=CONFIGURED_SHIFTS,
            ),
            patch(
                "core.views.line_monitoring._machines_for_line",
                return_value=machines,
            ),
            patch(
                "core.views.line_monitoring._shift_working_seconds",
                return_value=3600,
            ),
            patch(
                "core.views.line_monitoring._shift_window_bounds",
                return_value=(datetime(2026, 10, 30, 8), datetime(2026, 10, 31, 8)),
            ),
            patch(
                "core.views.line_monitoring._timestamp_convention",
                return_value="local",
            ),
            patch(
                "core.views.line_monitoring._trace_collection_name",
                return_value="trace",
            ),
            patch(
                "core.views.line_monitoring._get_production_data",
                return_value=trace_docs,
            ),
            patch(
                "core.views.line_monitoring._category_machine_metrics",
                return_value={},
            ),
        ):
            payload = _build_dashboard_kpis_payload(
                None,
                "041",
                "RAD",
                "2026-10-30",
                "1",
                "",
                "",
                cycle_data=cycle_data,
            )

        self.assertEqual(payload["total_production"], 4)
        self.assertEqual(payload["total_target"], 60)
        self.assertEqual(payload["running"], 1)
        self.assertEqual(payload["active_operator_count"], 1)
        self.assertEqual(payload["available_parts"], ["P-1"])
        self.assertNotIn("hourly_units", payload)
        self.assertNotIn("production_summary", payload)

    def test_machine_plan_section_skips_full_dashboard_builder(self):
        from core.views import line_monitoring

        class LineCollection:
            def find_one(self, _query):
                return {"line_name": "RAD"}

        class DashboardDb:
            def __getitem__(self, _name):
                return LineCollection()

        request = RequestFactory().get(
            "/line-monitoring/production-dashboard/api/",
            {
                "section": "machine-plan",
                "line": "RAD",
                "date": "2026-10-30",
                "shift": "all",
            },
        )
        request.session = {"user_id": "test-user", "plant_code": "041"}
        plan = {"machine_cards": []}

        with (
            patch(
                "core.views.line_monitoring.get_db_connection_machine",
                return_value=DashboardDb(),
            ),
            patch(
                "core.views.line_monitoring._build_machine_plan_payload",
                return_value=(plan, ({}, {})),
            ),
            patch("core.views.line_monitoring.cache.get", return_value=None),
            patch("core.views.line_monitoring.cache.set") as cache_set,
            patch(
                "core.views.line_monitoring._build_production_dashboard_payload"
            ) as build_payload,
        ):
            response = line_monitoring.line_monitoring_dashboard_api(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            json.loads(response.content),
            {"success": True, "data": plan},
        )
        cache_set.assert_called_once()
        self.assertEqual(cache_set.call_args.kwargs["timeout"], 900)
        build_payload.assert_not_called()

    def test_dashboard_section_urls_resolve_to_dedicated_views(self):
        from django.urls import resolve, reverse

        section_views = {
            "line_monitoring_dashboard_kpis_api": "kpis",
            "line_monitoring_dashboard_machine_plan_api": "machine-plan",
            "line_monitoring_dashboard_machine_actuals_api": "machine-actuals",
            "line_monitoring_dashboard_machine_downtime_api": "machine-downtime",
            "line_monitoring_dashboard_machine_runtime_api": "machine-runtime",
            "line_monitoring_dashboard_hourly_api": "hourly",
            "line_monitoring_dashboard_production_summary_api": "production-summary",
            "line_monitoring_dashboard_work_order_summary_api": "work-order-summary",
            "line_monitoring_dashboard_machine_wise_api": "machine-wise",
        }
        for view_name, section in section_views.items():
            with self.subTest(section=section):
                match = resolve(reverse(view_name))
                self.assertEqual(match.view_name, view_name)

    def test_machine_downtime_and_runtime_have_separate_payloads(self):
        from core.views.line_monitoring import (
            _dashboard_machine_downtime_payload,
            _dashboard_machine_runtime_payload,
        )

        payload = {
            "machine_cards": [
                {
                    "machine_name": "M-1",
                    "runtime": "1.0 h",
                    "idle_time_display": "00 h 31 m 00 s",
                    "unplanned_downtime_minutes": 12,
                },
                {
                    "machine_name": "M-2",
                    "unplanned_downtime_minutes": None,
                },
            ]
        }

        self.assertEqual(
            _dashboard_machine_downtime_payload(payload),
            {
                "machine_cards": [
                    {
                        "machine_name": "M-1",
                        "unplanned_downtime_minutes": 12,
                        "unplanned_downtime_display": "00 h 12 m 00 s",
                    },
                    {
                        "machine_name": "M-2",
                        "unplanned_downtime_minutes": None,
                        "unplanned_downtime_display": "—",
                    },
                ]
            },
        )
        self.assertEqual(
            _dashboard_machine_runtime_payload(payload),
            {
                "machine_cards": [
                    {
                        "machine_name": "M-1",
                        "runtime": "1.0 h",
                        "idle_time_display": "00 h 31 m 00 s",
                    },
                    {
                        "machine_name": "M-2",
                        "runtime": None,
                        "idle_time_display": "—",
                    },
                ]
            },
        )

    def test_dashboard_sections_reuse_cached_full_payload(self):
        from core.views import line_monitoring

        class LineCollection:
            def find_one(self, _query):
                return {"line_name": "RAD"}

        class DashboardDb:
            def __getitem__(self, _name):
                return LineCollection()

        cached_payload = {
            "hourly_labels": ["08:00"],
            "hourly_units": [10],
            "hourly_current_index": 0,
            "hourly_data_available": True,
            "machine_cards": [{"machine_name": "M-1", "status": "Idle"}],
        }

        def request_for(section):
            request = RequestFactory().get(
                f"/line-monitoring/production-dashboard/api/{section}/",
                {"line": "RAD", "date": "2026-10-30", "shift": "all"},
            )
            request.session = {"user_id": "test-user", "plant_code": "041"}
            return request

        with (
            patch(
                "core.views.line_monitoring.get_db_connection_machine",
                return_value=DashboardDb(),
            ),
            patch(
                "core.views.line_monitoring.cache.get",
                return_value=cached_payload,
            ),
            patch("core.views.line_monitoring.cache.set") as cache_set,
            patch(
                "core.views.line_monitoring._build_production_dashboard_payload",
            ) as build_payload,
        ):
            hourly_response = line_monitoring.line_monitoring_dashboard_hourly_api(
                request_for("hourly")
            )
            machine_list_response = line_monitoring.line_monitoring_dashboard_api(
                request_for("machine-list"), section="machine-list"
            )

        self.assertEqual(hourly_response.status_code, 200)
        self.assertEqual(
            json.loads(hourly_response.content)["data"],
            {
                "hourly_labels": ["08:00"],
                "hourly_units": [10],
                "hourly_current_index": 0,
                "hourly_data_available": True,
            },
        )
        self.assertEqual(machine_list_response.status_code, 200)
        self.assertEqual(
            json.loads(machine_list_response.content)["data"],
            {"machine_cards": [{"machine_name": "M-1", "status": "Idle"}]},
        )
        build_payload.assert_not_called()
        cache_set.assert_not_called()

    def test_machine_list_builds_snapshot_when_cache_is_empty(self):
        from core.views import line_monitoring

        class LineCollection:
            def find_one(self, _query):
                return {"line_name": "RAD"}

        class DashboardDb:
            def __getitem__(self, _name):
                return LineCollection()

        request = RequestFactory().get(
            "/line-monitoring/production-dashboard/api/machine-list/",
            {"line": "RAD", "date": "2026-10-30", "shift": "all"},
        )
        request.session = {"user_id": "test-user", "plant_code": "041"}
        dashboard_payload = {
            "machine_cards": [{"machine_name": "M-1", "status": "Idle"}]
        }

        with (
            patch(
                "core.views.line_monitoring.get_db_connection_machine",
                return_value=DashboardDb(),
            ),
            patch(
                "core.views.line_monitoring.cache.get",
                side_effect=[None, None],
            ),
            patch("core.views.line_monitoring.cache.set") as cache_set,
            patch(
                "core.views.line_monitoring._build_production_dashboard_payload",
                return_value=dashboard_payload,
            ) as build_payload,
        ):
            response = line_monitoring.line_monitoring_dashboard_api(
                request, section="machine-list"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            json.loads(response.content)["data"],
            {
                "machine_cards": [
                    {
                        "machine_name": "M-1",
                        "status": "Idle",
                        "idle_time_display": "—",
                        "unplanned_downtime_display": "—",
                    }
                ]
            },
        )
        build_payload.assert_called_once()
        cache_set.assert_called_once()
        self.assertEqual(cache_set.call_args.args[1], dashboard_payload)
        self.assertEqual(cache_set.call_args.kwargs["timeout"], 30)

    def test_dashboard_api_logs_unexpected_failures_and_returns_json(self):
        from core.views import line_monitoring

        class LineCollection:
            def find_one(self, _query):
                return {"line_name": "RAD"}

        class DashboardDb:
            def __getitem__(self, _name):
                return LineCollection()

        request = RequestFactory().get(
            "/line-monitoring/production-dashboard/api/",
            {"line": "RAD", "date": "2026-10-30", "shift": "all"},
        )
        request.session = {"user_id": "test-user", "plant_code": "041"}

        with (
            patch(
                "core.views.line_monitoring.get_db_connection_machine",
                return_value=DashboardDb(),
            ),
            patch(
                "core.views.line_monitoring._build_production_dashboard_payload",
                side_effect=RuntimeError("test dashboard failure"),
            ),
            self.assertLogs("core.views.line_monitoring", level="ERROR") as captured,
        ):
            response = line_monitoring.line_monitoring_dashboard_api(request)

        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            json.loads(response.content),
            {
                "success": False,
                "error": (
                    "Production dashboard data could not be loaded. "
                    "Check the application logs."
                ),
            },
        )
        self.assertIn("test dashboard failure", "\n".join(captured.output))

    def test_dashboard_page_renders_before_building_production_payload(self):
        from core.views import line_monitoring

        class LineCollection:
            def find_one(self, _query):
                return {"line_name": "RAD"}

        class DashboardDb:
            def __getitem__(self, _name):
                return LineCollection()

        request = RequestFactory().get(
            "/line-monitoring/production-dashboard/",
            {"line": "RAD", "date": "2026-10-30", "shift": "all"},
        )
        request.session = {"user_id": "test-user", "plant_code": "041"}
        response = object()

        with (
            patch(
                "core.views.line_monitoring.get_db_connection_machine",
                return_value=DashboardDb(),
            ),
            patch(
                "core.views.line_monitoring._configured_working_shifts",
                return_value=CONFIGURED_SHIFTS,
            ),
            patch(
                "core.views.line_monitoring._build_production_dashboard_payload",
                side_effect=AssertionError("dashboard data must load after the page"),
            ) as build_payload,
            patch("core.views.line_monitoring.render", return_value=response) as render,
        ):
            result = line_monitoring.line_monitoring_dashboard(request)

        self.assertIs(result, response)
        build_payload.assert_not_called()
        context = render.call_args.args[2]
        self.assertEqual(context["machine_cards"], [])
        self.assertEqual(context["total_machines"], "—")
        self.assertEqual(context["shift_options"][0]["value"], "1")
