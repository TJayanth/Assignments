import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from generate_data import generate, load_cases  # noqa: E402
from triage.actions import Proposals  # noqa: E402
from triage.tools import Records  # noqa: E402
from triage.validation import Validator  # noqa: E402

SPEC = load_cases()
CASES = {c["case_id"]: c for c in SPEC["cases"]}


class ProposalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = generate(Path(cls.tmp.name) / "ops.db")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def start(self, case_id, db=None):
        """A case as the agent sees it after reading the report, image and account."""
        case = CASES[case_id]
        records = Records(db or self.db, f"{SPEC['date']}T{case['input']['reported_at']}")
        validator = Validator(case["input"]["report_text"], case["input"]["account_id"])
        validator.add_ids((case["image_truth"] or {}).get("meter_id") or "")
        if case["input"]["account_id"]:
            validator.call(records, "get_asset_topology",
                           {"account_id": case["input"]["account_id"]})
        return validator, Proposals(records)

    def propose(self, validator, proposals, action, priority, meter_id=None, reason="test"):
        return validator.call(proposals, "propose_work_order", {
            "action": action, "priority": priority, "reason": reason, "meter_id": meter_id})

    def test_every_expected_work_order_is_accepted(self):
        for case_id, case in CASES.items():
            expected = case["expected"]
            if expected["priority"] is None:
                continue
            with self.subTest(case_id):
                order = expected["work_order"]
                result = self.propose(*self.start(case_id), order["action"],
                                      expected["priority"], order["target"])
                self.assertTrue(result["ok"], result)
                self.assertEqual((result["status"], result["simulated"]),
                                 ("awaiting_approval", True))
                self.assertEqual((result["action"], result.get("meter_id")),
                                 (order["action"], order["target"]))

    def test_no_second_crew_while_a_work_order_is_open(self):
        validator, proposals = self.start("C05")
        result = self.propose(validator, proposals, "dispatch_crew", "P2", "MTR-52784")
        self.assertEqual(result["error"], "not_allowed")
        self.assertIn("WO-5003", result["message"])
        self.assertIsNone(proposals.latest)

    def test_emergency_dispatch_does_not_depend_on_records(self):
        missing = Path(self.tmp.name) / "missing.db"
        for db, case_id in ((None, "C05"), (missing, "C10")):
            meter = CASES[case_id]["image_truth"]["meter_id"]
            result = self.propose(*self.start(case_id, db), "emergency_dispatch", "P1", meter)
            self.assertTrue(result["ok"], result)

    def test_dispatch_and_meter_check_need_readable_records(self):
        validator, proposals = self.start("C01", Path(self.tmp.name) / "missing.db")
        for action in ("dispatch_crew", "meter_check"):
            result = self.propose(validator, proposals, action, "P2", "MTR-48213")
            self.assertEqual(result["error"], "unavailable")
        self.assertIsNone(proposals.latest)

    def test_target_must_fit_the_action(self):
        validator, proposals = self.start("C01")
        for action, meter in (("none", "MTR-48213"), ("dispatch_crew", None),
                              ("meter_check", None)):
            result = self.propose(validator, proposals, action, "P2", meter)
            self.assertEqual(result["error"], "invalid_arguments", action)

    def test_bad_values_are_rejected_before_the_tool_runs(self):
        validator, proposals = self.start("C01")
        for action, priority, reason in (("restart_feeder", "P2", "x"), ("none", "P4", "x"),
                                         ("none", "P3", ""), ("none", "P3", "x" * 301)):
            result = self.propose(validator, proposals, action, priority, reason=reason)
            self.assertEqual(result["error"], "invalid_arguments", result)
        result = self.propose(validator, proposals, "dispatch_crew", "P2", "MTR-12345")
        self.assertEqual(result["error"], "id_not_seen")
        self.assertIsNone(proposals.latest)

    def test_an_id_written_in_the_reason_does_not_become_usable(self):
        validator, proposals = self.start("C01")
        self.propose(validator, proposals, "none", "P3", reason="Similar to MTR-12345")
        self.assertNotIn("MTR-12345", validator.known_ids)

    def test_a_rejected_call_keeps_the_earlier_proposal(self):
        validator, proposals = self.start("C01")
        self.propose(validator, proposals, "dispatch_crew", "P2", "MTR-48213")
        self.propose(validator, proposals, "none", "P3", "MTR-48213")
        self.assertEqual(proposals.latest["action"], "dispatch_crew")


if __name__ == "__main__":
    unittest.main()
