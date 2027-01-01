import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from generate_data import generate, load_cases  # noqa: E402
from triage.tools import Records  # noqa: E402

SPEC = load_cases()
CASES = {c["case_id"]: c for c in SPEC["cases"]}
WITH_RECORDS = [c for c in CASES.values() if c["scenario"]]


class ToolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = generate(Path(cls.tmp.name) / "ops.db")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def records(self, case):
        return Records(self.db, f"{SPEC['date']}T{case['input']['reported_at']}")

    def lookups(self, case):
        """All four results for the meter the case is about."""
        records = self.records(case)
        topology = records.get_asset_topology(meter_id=case["scenario"]["meter_id"])
        transformer = topology["transformer_id"]
        return (topology, records.query_outage_records(transformer),
                records.get_meter_telemetry(case["scenario"]["meter_id"]),
                records.get_work_orders(transformer))

    def test_lookups_return_each_case_records(self):
        for case in WITH_RECORDS:
            with self.subTest(case["case_id"]):
                scenario = case["scenario"]
                topology, outages, _, orders = self.lookups(case)
                self.assertEqual(topology["feeder_id"], scenario["feeder"])
                self.assertEqual({o["outage_id"] for o in outages["outages"]},
                                 {o["id"] for o in scenario.get("outages", [])})
                self.assertEqual({w["work_order_id"] for w in orders["work_orders"]},
                                 {w["id"] for w in scenario.get("work_orders", [])})
                self.assertEqual(set(orders["open_work_order_ids"]),
                                 {w["id"] for w in scenario.get("work_orders", [])
                                  if w["status"] in ("open", "in_progress")})

    def test_supplied_agrees_with_expected_classification(self):
        off = {"known_outage", "nested_outage", "new_fault"}
        for case in WITH_RECORDS:
            classification = case["expected"]["classification"]
            if classification not in off | {"customer_side_issue"}:
                continue
            with self.subTest(case["case_id"]):
                telemetry = self.lookups(case)[2]
                self.assertEqual(telemetry["supplied"], classification == "customer_side_issue")

    def test_account_lookup_gives_the_account_meter(self):
        for case_id in ("C25", "C26"):
            case = CASES[case_id]
            result = self.records(case).get_asset_topology(account_id=case["input"]["account_id"])
            self.assertEqual(result["meter_id"], case["scenario"]["meter_id"])
            self.assertNotEqual(result["meter_id"], case["image_truth"]["meter_id"])
            self.assertEqual(result["account_id"], case["input"]["account_id"])

    def test_nothing_recorded_after_the_report_time_is_returned(self):
        for case in WITH_RECORDS:
            with self.subTest(case["case_id"]):
                now = self.records(case).reported_at
                _, outages, telemetry, orders = self.lookups(case)
                times = [e["ts"] for e in telemetry["recent_events"] + telemetry["power_events"]]
                times += [o["started_at"] for o in outages["outages"] if o["status"] != "scheduled"]
                times += [o["restored_at"] for o in outages["outages"] if "restored_at" in o]
                times += [w["created_at"] for w in orders["work_orders"]]
                self.assertEqual([t for t in times if t > now], [])

    def test_results_stay_small(self):
        for case in WITH_RECORDS:
            for result in self.lookups(case):
                self.assertLess(len(json.dumps(result)), 1500, case["case_id"])

    def test_no_records_is_not_a_failure(self):
        _, outages, _, orders = self.lookups(CASES["C26"])
        self.assertEqual((outages["ok"], outages["outages"]), (True, []))
        self.assertEqual((orders["ok"], orders["work_orders"]), (True, []))

    def test_unknown_ids_are_not_found(self):
        records = self.records(CASES["C01"])
        results = [records.get_asset_topology(meter_id="MTR-00000"),
                   records.get_asset_topology(account_id="ACC-00000"),
                   records.query_outage_records("TX-999"),
                   records.query_outage_records("F-17"),
                   records.get_meter_telemetry("MTR-00000"),
                   records.get_work_orders("TX-999")]
        for result in results:
            self.assertEqual((result["ok"], result["error"]), (False, "not_found"))

    def test_topology_needs_exactly_one_id(self):
        records = self.records(CASES["C01"])
        for args in ({}, {"meter_id": "MTR-48213", "account_id": "ACC-40218"}):
            self.assertEqual(records.get_asset_topology(**args)["error"], "invalid_arguments")

    def test_missing_database_is_unavailable_and_not_created(self):
        path = Path(self.tmp.name) / "missing.db"
        records = Records(path, f"{SPEC['date']}T18:00")
        for result in (records.get_asset_topology(meter_id="MTR-48213"),
                       records.query_outage_records("TX-221"),
                       records.get_meter_telemetry("MTR-48213"),
                       records.get_work_orders("TX-221")):
            self.assertEqual(result["error"], "unavailable")
        self.assertFalse(path.exists())

    def test_text_that_looks_like_sql_is_only_a_value(self):
        records = self.records(CASES["C01"])
        result = records.get_meter_telemetry("' OR '1'='1")
        self.assertEqual(result["error"], "not_found")


if __name__ == "__main__":
    unittest.main()
