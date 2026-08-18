"""Tests for FANUC vs non-FANUC OEE report source split."""

from django.test import SimpleTestCase

from core.oee_report_source import (_machine_query_clause, _norm_category,
                                    apply_fanuc_machine_filter,
                                    dedupe_daily_rows,
                                    fetch_live_daily_records,
                                    machines_by_oee_source)


class _FakeCollection:
    def __init__(self, docs):
        self._docs = docs

    def find(self, query=None, projection=None):
        return list(self._docs)


class _FakeDB:
    def __init__(self, docs):
        self._coll = _FakeCollection(docs)

    def __getitem__(self, name):
        return self._coll


MACHINES = [
    {"machine_name": "KM-BN-01", "machine_id": "KM-BN-01", "category": "fanuc"},
    {"machine_name": "KM-WL-01", "machine_id": "WL01", "category": "mbd"},
    {"machine_name": "KM-FC-01", "serial_number": "FC-99", "category": "fanuc_focas"},
    {"machine_name": "KM-XX-01", "category": ""},
]


class OeeReportSourceTests(SimpleTestCase):
    """Category lookup and source-selection helpers."""

    def test_norm_category_handles_fanuc_variants(self):
        self.assertEqual(_norm_category("FANUC"), "fanuc")
        self.assertEqual(_norm_category("Fanuc FOCAS"), "fanuc_focas")

    def test_split_uses_category_not_hardcoded_ids(self):
        db = _FakeDB(MACHINES)
        fanuc, live = machines_by_oee_source(db)
        self.assertEqual(fanuc, ["KM-BN-01"])
        self.assertEqual(live, ["KM-FC-01", "KM-WL-01", "KM-XX-01"])

    def test_selected_fanuc_does_not_query_live(self):
        db = _FakeDB(MACHINES)
        fanuc, live = machines_by_oee_source(db, "KM-BN-01")
        self.assertEqual(fanuc, ["KM-BN-01"])
        self.assertEqual(live, [])
        self.assertEqual(fetch_live_daily_records(db, live, "2026-08-17", "2026-08-17", None), [])

    def test_selected_non_fanuc_does_not_query_daily_oee(self):
        db = _FakeDB(MACHINES)
        fanuc, live = machines_by_oee_source(db, "KM-WL-01")
        self.assertEqual(fanuc, [])
        self.assertEqual(live, ["KM-WL-01"])
        query = {}
        self.assertFalse(apply_fanuc_machine_filter(query, fanuc, "KM-WL-01"))
        self.assertNotIn("machine", query)

    def test_selected_by_machine_id_maps_to_canonical_name(self):
        db = _FakeDB(MACHINES)
        fanuc, live = machines_by_oee_source(db, "WL01")
        self.assertEqual(fanuc, [])
        self.assertEqual(live, ["KM-WL-01"])

    def test_unknown_selected_machine_does_not_fallback_to_mbd(self):
        db = _FakeDB(MACHINES)
        fanuc, live = machines_by_oee_source(db, "NO-SUCH-MACHINE")
        self.assertEqual(fanuc, [])
        self.assertEqual(live, [])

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
