"""Reviewer memory, with a scripted model in place of Ollama."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from generate_data import generate  # noqa: E402
from test_verify import DISPATCH, METER, NEW_FAULT, Model  # noqa: E402
from triage import agent  # noqa: E402
from triage.case import Case  # noqa: E402
from triage.intake import intake  # noqa: E402
from triage.memory import Memory  # noqa: E402
from triage.tools import Records  # noqa: E402

WHEN = "2026-11-12T17:15"


class MemoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.TemporaryDirectory()
        cls.records = Records(generate(Path(cls.data.name) / "ops.db"), WHEN)

    @classmethod
    def tearDownClass(cls):
        cls.data.cleanup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.memory = Memory(self.temp / "memory.db")

    def lookups(self):
        transformer = self.records.get_asset_topology(**METER)["transformer_id"]
        return [("get_asset_topology", METER),
                ("query_outage_records", {"transformer_id": transformer}),
                ("get_meter_telemetry", METER),
                ("get_work_orders", {"transformer_id": transformer})]

    def reviewed_case(self, case_id="C07", text="Meter MTR-33917 is off"):
        case = Case.create(self.temp / case_id, case_id, intake(text, WHEN))
        self.run_agent(case, Model([self.lookups() + [DISPATCH], []], NEW_FAULT))
        return case

    def run_agent(self, case, model):
        return agent.run(case, self.records, None, model, self.memory)

    def record(self, case, decision, comment=""):
        asset = agent.asset_of(case.state, self.records)
        self.memory.record(case, asset, decision, comment)

    def test_a_requested_change_reaches_the_next_draft(self):
        case = self.reviewed_case()
        self.record(case, "request_changes", "Check WO-5010 again.")
        case.set_status("investigating", "changes requested")
        model = Model([self.lookups() + [DISPATCH], []], NEW_FAULT)
        outcome = self.run_agent(case, model)
        opening, request = model.seen[0][1]["content"], model.seen[-1][-1]["content"]
        self.assertIn("Your earlier brief", opening)
        self.assertIn("Check WO-5010 again.", opening)
        self.assertIn("Check WO-5010 again.", request)
        # The same lookups again are within the new limit, not the case's old count.
        self.assertEqual((outcome["status"], outcome["action"]),
                         ("awaiting_review", "dispatch_crew"))

    def test_an_earlier_runs_work_order_does_not_stand(self):
        case = self.reviewed_case()
        self.record(case, "request_changes", "Look again.")
        case.set_status("investigating", "changes requested")
        self.run_agent(case, Model([], NEW_FAULT, NEW_FAULT))
        self.assertIsNone(case.state["proposal"])

    def test_an_approved_case_is_background_for_the_same_meter_only(self):
        self.record(self.reviewed_case(), "approve", "Fuse replaced.")
        same, other = (Case.create(self.temp / name, name, intake(text, WHEN)) for name, text in
                       (("A", "Meter MTR-33917 is off"), ("B", "Meter MTR-14092 is off")))
        for case, expected in ((same, True), (other, False)):
            model = Model([], {**NEW_FAULT, "status": "awaiting_clarification"},
                          {**NEW_FAULT, "status": "awaiting_clarification"})
            self.run_agent(case, model)
            opening = model.seen[0][1]["content"]
            self.assertEqual("Fuse replaced." in opening, expected)
            self.assertEqual("approved: new_fault, P2" in opening, expected)

    def test_an_unapproved_draft_is_not_history(self):
        self.record(self.reviewed_case(), "request_changes", "Wrong.")
        asset = agent.asset_of({"account_id": None, "inputs": [
            {"observation": None, "report_text": "MTR-33917"}]}, self.records)
        self.assertEqual(self.memory.history(asset, "another"), [])

    def test_comments_are_masked_and_the_decision_is_traced(self):
        case = self.reviewed_case()
        self.record(case, "escalate", "Call the customer on 98765 43210.")
        row = Memory(self.temp / "memory.db").history(("MTR-33917", None), "another")[0]
        self.assertNotIn("98765", row["comment"])
        trace = (self.temp / "C07" / "trace.jsonl").read_text(encoding="utf-8")
        self.assertIn('"review_decision"', trace.splitlines()[-1])
        self.assertNotIn("98765", trace)

    def test_a_review_needs_a_brief_and_a_change_needs_a_comment(self):
        fresh = Case.create(self.temp / "new", "new", intake("Meter MTR-33917 is off", WHEN))
        for case, decision in ((fresh, "approve"), (self.reviewed_case(), "request_changes"),
                               (self.reviewed_case("C08"), "delete")):
            with self.subTest(decision=decision), self.assertRaises(ValueError):
                self.record(case, decision)

    def test_without_memory_the_prompt_is_unchanged(self):
        self.record(self.reviewed_case(), "approve", "Fuse replaced.")
        case = Case.create(self.temp / "A", "A", intake("Meter MTR-33917 is off", WHEN))
        self.assertEqual(agent.opening_messages(case)[1]["content"].count("reviewer"), 0)


if __name__ == "__main__":
    unittest.main()
