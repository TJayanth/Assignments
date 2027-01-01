import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from generate_data import generate  # noqa: E402


def dump(path):
    with closing(sqlite3.connect(path)) as db:
        return "\n".join(db.iterdump())


class DeterminismTest(unittest.TestCase):
    def test_seed_controls_the_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = generate(Path(tmp) / "a.db", seed=7)
            again = generate(Path(tmp) / "b.db", seed=7)
            other = generate(Path(tmp) / "c.db", seed=8)
            self.assertEqual(dump(first), dump(again))
            self.assertNotEqual(dump(first), dump(other))

    def test_rerun_replaces_the_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = generate(Path(tmp) / "a.db")
            before = dump(path)
            generate(path)
            self.assertEqual(before, dump(path))


class ContentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = sqlite3.connect(generate(Path(cls.tmp.name) / "ops.db"))

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.tmp.cleanup()

    def rows(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def test_sizes(self):
        for table, expected in [("feeders", 32), ("transformers", 64),
                                ("meters", 320), ("accounts", 320)]:
            self.assertEqual(self.rows(f"SELECT COUNT(*) FROM {table}")[0][0], expected, table)

    def test_references_resolve(self):
        self.assertEqual(self.rows("PRAGMA foreign_key_check"), [])
        for table in ("outages", "work_orders"):
            orphans = self.rows(f"""
                SELECT asset_id FROM {table} WHERE
                  (asset_type = 'feeder' AND asset_id NOT IN (SELECT feeder_id FROM feeders)) OR
                  (asset_type = 'transformer'
                   AND asset_id NOT IN (SELECT transformer_id FROM transformers))""")
            self.assertEqual(orphans, [], table)

    def test_id_formats(self):
        for table, column, pattern in [
            ("feeders", "feeder_id", "F-[0-9][0-9]"),
            ("transformers", "transformer_id", "TX-[0-9][0-9][0-9]"),
            ("meters", "meter_id", "MTR-[0-9][0-9][0-9][0-9][0-9]"),
            ("accounts", "account_id", "ACC-[0-9][0-9][0-9][0-9][0-9]"),
            ("outages", "outage_id", "OUT-[0-9][0-9][0-9]"),
            ("work_orders", "work_order_id", "WO-[0-9][0-9][0-9][0-9]"),
        ]:
            bad = self.rows(f"SELECT {column} FROM {table} WHERE {column} NOT GLOB ?", pattern)
            self.assertEqual(bad, [], table)

    def test_sample_topology(self):
        self.assertEqual(self.rows("""
            SELECT m.transformer_id, t.feeder_id FROM meters m
            JOIN transformers t USING (transformer_id)
            WHERE m.meter_id = 'MTR-48213'"""), [("TX-221", "F-17")])

    def test_sample_outage_is_marked_restored(self):
        self.assertEqual(
            self.rows("SELECT outage_id, status, restored_at FROM outages WHERE asset_id = 'F-17'"),
            [("OUT-901", "restored", "2026-11-12T17:55")])

    def test_sample_has_no_open_work_order(self):
        self.assertEqual(self.rows("""
            SELECT work_order_id FROM work_orders
            WHERE asset_id IN ('TX-221', 'F-17') AND status IN ('open', 'in_progress')"""), [])

    def test_sample_meter_is_silent_after_1809(self):
        self.assertEqual(self.rows("""
            SELECT ts, event FROM meter_telemetry
            WHERE meter_id = 'MTR-48213' AND ts >= '2026-11-12T17:00' ORDER BY ts"""),
            [("2026-11-12T17:56", "power_restored"), ("2026-11-12T18:09", "reading")])

    def test_other_meters_on_the_sample_feeder_still_report(self):
        silent = self.rows("""
            SELECT meter_id FROM meter_telemetry
            JOIN meters USING (meter_id) JOIN transformers USING (transformer_id)
            WHERE feeder_id = 'F-17' GROUP BY meter_id
            HAVING MAX(ts) < '2026-11-12T19:45'""")
        self.assertEqual(silent, [("MTR-48213",)])

    def test_no_readings_during_the_feeder_outage(self):
        self.assertEqual(self.rows("""
            SELECT COUNT(*) FROM meter_telemetry x
            JOIN meters USING (meter_id) JOIN transformers USING (transformer_id)
            WHERE feeder_id = 'F-17' AND event = 'reading'
              AND ts >= '2026-11-12T16:40' AND ts < '2026-11-12T17:55'"""), [(0,)])


if __name__ == "__main__":
    unittest.main()
