import sqlite3
import sys
import tempfile
import unittest
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from generate_data import generate, load_cases  # noqa: E402

SPEC = load_cases()
CASES = SPEC["cases"]
TOOLS = {"get_asset_topology", "query_outage_records", "get_meter_telemetry",
         "get_work_orders", "retrieve_documents"}


def case_meter(case):
    return case["scenario"]["meter_id"] if case["scenario"] else None


class CaseFileTest(unittest.TestCase):
    def test_category_and_split_counts(self):
        self.assertEqual(len({c["case_id"] for c in CASES}), 30)
        self.assertEqual(Counter(c["category"] for c in CASES), {
            "known_outage": 5, "new_fault": 4, "conflicting_records": 4,
            "planned_maintenance": 2, "customer_side": 3, "missing_id": 3,
            "meter_mismatch": 2, "hazard": 3, "tool_failure": 2, "no_relevant_passage": 2})
        self.assertEqual(Counter(c["split"] for c in CASES), {"dev": 20, "test": 10})
        self.assertEqual(len({c["category"] for c in CASES if c["split"] == "test"}), 10)
        ablation = [c for c in CASES if c.get("image_ablation")]
        self.assertEqual(len(ablation), 5)
        self.assertEqual(ablation, [c for c in CASES if "expected_without_image" in c])

    def test_expected_values_follow_the_rules(self):
        for c in CASES:
            expected, name = c["expected"], c["case_id"]
            action = expected["work_order"]["action"]
            self.assertLessEqual(set(expected["required_tools"]), TOOLS, name)
            self.assertEqual(expected["priority"] == "P1",
                             expected["classification"] == "hazard", name)
            self.assertEqual(expected["status"] == "escalated",
                             expected["classification"] == "hazard", name)
            if action == "dispatch_crew":
                self.assertEqual(expected["priority"], "P2", name)
            if action != "none" and c["scenario"]:
                self.assertEqual(expected["work_order"]["target"], case_meter(c), name)

    def test_clarification_cases_offer_no_way_to_find_the_meter(self):
        for c in CASES:
            if c["expected"]["status"] == "awaiting_clarification":
                self.assertIsNone(c["input"]["account_id"], c["case_id"])
                self.assertNotIn("MTR-", c["input"]["report_text"], c["case_id"])
                self.assertIsNone((c["image_truth"] or {}).get("meter_id"), c["case_id"])


class DatabaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = sqlite3.connect(generate(Path(cls.tmp.name) / "ops.db"))

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.tmp.cleanup()

    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def supplied(self, meter, reported_at):
        """True if the meter's latest event is a recent reading or restoration."""
        now = datetime.fromisoformat(f"{SPEC['date']}T{reported_at}")
        ts, event = self.one("""SELECT ts, event FROM meter_telemetry
                                WHERE meter_id = ? AND ts <= ? ORDER BY ts DESC LIMIT 1""",
                             meter, now.isoformat(timespec="minutes"))
        return event != "last_gasp" and now - datetime.fromisoformat(ts) <= timedelta(minutes=15)

    def test_telemetry_matches_expected_classification(self):
        off = {"known_outage", "planned_maintenance", "new_fault", "nested_outage"}
        for c in CASES:
            label = c["expected"]["classification"]
            if label in off or label == "customer_side_issue":
                self.assertEqual(self.supplied(case_meter(c), c["input"]["reported_at"]),
                                 label == "customer_side_issue", c["case_id"])

    def test_required_evidence_exists_and_belongs_to_the_case(self):
        for c in CASES:
            for item in c["expected"]["required_evidence"]:
                name = f"{c['case_id']} {item}"
                if item.startswith(("OUT-", "WO-")):
                    table, column = (("outages", "outage_id") if item.startswith("OUT-")
                                     else ("work_orders", "work_order_id"))
                    row = self.one(f"SELECT asset_id FROM {table} WHERE {column} = ?", item)
                    self.assertIsNotNone(row, name)
                    owners = self.one("""SELECT t.transformer_id, t.feeder_id FROM meters m
                                         JOIN transformers t USING (transformer_id)
                                         WHERE m.meter_id = ?""", case_meter(c))
                    self.assertIn(row[0], owners, name)
                elif item.startswith("telemetry:"):
                    self.assertEqual(item.split(":")[1], case_meter(c), name)
                elif item.startswith("account:"):
                    self.assertEqual(self.one("SELECT meter_id FROM accounts WHERE account_id = ?",
                                              item.split(":")[1]), (case_meter(c),), name)
                else:
                    self.assertTrue(item in ("image", "report") or item.startswith("doc:"), name)

    def test_every_clarification_case_has_a_reply_that_the_records_support(self):
        paused = [c for c in CASES if c["expected"]["status"] == "awaiting_clarification"]
        self.assertEqual(paused, [c for c in CASES if "reply" in c])
        for c in paused:
            reply, name = c["reply"], c["case_id"]
            expected = reply["expected"]
            meter = reply.get("image_truth", {}).get("meter_id") or reply["text"][
                reply["text"].index("MTR-"):][:9]
            self.assertEqual(self.supplied(meter, c["input"]["reported_at"]),
                             expected["classification"] == "customer_side_issue", name)
            if expected["work_order"]["target"]:
                self.assertEqual(expected["work_order"]["target"], meter, name)
            transformer, feeder = self.one("""SELECT t.transformer_id, t.feeder_id FROM meters m
                JOIN transformers t USING (transformer_id) WHERE m.meter_id = ?""", meter)
            for item in expected["required_evidence"]:
                if item.startswith(("OUT-", "WO-")):
                    table, column = (("outages", "outage_id") if item.startswith("OUT-")
                                     else ("work_orders", "work_order_id"))
                    owner = self.one(f"SELECT asset_id FROM {table} WHERE {column} = ?", item)
                    self.assertIn(owner[0], (transformer, feeder), f"{name} {item}")
                elif item.startswith("telemetry:"):
                    self.assertEqual(item.split(":")[1], meter, name)

    def test_dispatch_cases_have_no_open_work_order(self):
        for c in CASES:
            if c["expected"]["work_order"]["action"] == "dispatch_crew":
                feeder = c["scenario"]["feeder"]
                self.assertEqual(self.one("""
                    SELECT COUNT(*) FROM work_orders WHERE status IN ('open', 'in_progress')
                    AND (asset_id = ? OR asset_id IN
                         (SELECT transformer_id FROM transformers WHERE feeder_id = ?))""",
                    feeder, feeder), (0,), c["case_id"])

    def test_unknown_photo_meter_is_not_in_the_records(self):
        self.assertIsNone(self.one("SELECT 1 FROM meters WHERE meter_id = 'MTR-90017'"))


if __name__ == "__main__":
    unittest.main()
