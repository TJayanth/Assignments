"""The checks on a drafted brief, with a scripted model in place of Ollama."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from generate_data import generate, load_cases  # noqa: E402
from run_agent import FailingRecords, run_case  # noqa: E402
from triage import agent, verify  # noqa: E402
from triage.case import Case  # noqa: E402
from triage.intake import intake  # noqa: E402
from triage.tools import Records  # noqa: E402

WHEN = "2026-11-12T17:15"
NEW_FAULT = {"explanation": "The meter is off and no outage covers it.",
             "status": "awaiting_review", "classification": "new_fault", "priority": "P2",
             "action": "dispatch_crew", "target": "MTR-33917",
             "evidence": ["telemetry:MTR-33917"], "gaps": [], "question": None}
METER = {"meter_id": "MTR-33917"}
DISPATCH = ("propose_work_order",
            {"action": "dispatch_crew", "priority": "P2", "reason": "off", **METER})


class Model:
    """Plays back tool calls turn by turn (an empty turn ends a round) and the briefs in order."""

    def __init__(self, turns, *briefs):
        self.turns, self.briefs = list(turns), list(briefs)
        self.seen = []

    def __call__(self, messages, tools=None, schema=None, timeout=None):
        self.seen.append(list(messages))
        if schema:
            return {"message": {"content": json.dumps(self.briefs.pop(0))}}
        calls = self.turns.pop(0) if self.turns else []
        return {"message": {"content": "", "tool_calls": [
            {"function": {"name": name, "arguments": arguments}} for name, arguments in calls]}}


class Documents:
    """Answers a code or section query without the index."""

    def retrieve_documents(self, query):
        found = query in ("E-04", "E-07", "E-12", "planned_outage")
        passages = [{"cite": f"doc:{query}", "source": "procedures", "text": "x"}] if found else []
        return {"ok": True, "query": query, "passages": passages}


class VerifyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.TemporaryDirectory()
        cls.db = generate(Path(cls.data.name) / "ops.db")
        cls.records = Records(cls.db, WHEN)

    @classmethod
    def tearDownClass(cls):
        cls.data.cleanup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.folder = self.temp / "case"

    def start(self, text="Meter MTR-33917 is off"):
        return Case.create(self.folder, "C07", intake(text, WHEN))

    def lookups(self):
        transformer = self.records.get_asset_topology(**METER)["transformer_id"]
        return [("get_asset_topology", METER),
                ("query_outage_records", {"transformer_id": transformer}),
                ("get_meter_telemetry", METER),
                ("get_work_orders", {"transformer_id": transformer})]

    def events(self, folder=None):
        lines = ((folder or self.folder) / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def controls(self, folder=None):
        return [e["control"] for e in self.events(folder) if e["event"] == "control_triggered"]

    def test_the_expected_brief_of_every_development_case_passes(self):
        spec = load_cases()
        for case in (c for c in spec["cases"] if c["split"] == "dev"):
            with self.subTest(case=case["case_id"]):
                self.replay(case, spec["date"])

    def replay(self, case, date):
        truth = case["image_truth"]
        turns, briefs = [], []
        parts = [(case["input"]["report_text"], case["expected"])]
        if "reply" in case:
            parts.append((case["reply"]["text"], case["reply"]["expected"]))
        for text, expected in parts:
            order = expected["work_order"]
            briefs.append({
                "explanation": "x", "gaps": [], "evidence": expected["required_evidence"],
                "question": "Meter ID?" if expected["status"] == "awaiting_clarification" else None,
                **{k: expected.get(k) for k in ("status", "classification", "priority")}, **order})
            calls = self.perfect_calls(case, date, text, expected)
            turns += [calls, []] if calls else [[]]  # an empty turn ends the round

        def observe(image):
            return {"image": Path(image).as_posix(), "observation": truth, "error": None,
                    "attempts": []}

        folder = self.temp / case["case_id"]
        with mock.patch("triage.intake.check_image"):
            rows = run_case(case, date, self.db, folder, Documents(),
                            Model(turns, *briefs), observe)
        self.assertEqual(len(rows), len(parts))
        self.assertNotIn("brief_rejected", self.controls(folder),
                         [e.get("problems") for e in self.events(folder) if e.get("problems")])
        for row in rows:
            outcome, expected = row["outcome"], row["expected"]
            wanted = {**expected, **expected["work_order"]}
            for key in ("status", "classification", "priority", "action", "target"):
                self.assertEqual(outcome[key], wanted.get(key), f"{row['turn']} {key}")
            self.assertLessEqual(set(expected["required_evidence"]), set(outcome["evidence"]))

    def perfect_calls(self, case, date, text, expected):
        """Only the case's required tools, in an order that works."""
        needed = expected["required_tools"]
        if not needed:
            return []
        records = Records(self.db, f"{date}T{case['input']['reported_at']}")
        account = case["input"]["account_id"]
        if account:
            key = {"account_id": account}
        else:
            found = re.search(r"MTR-\d+", text)
            key = {"meter_id": found[0] if found else case["image_truth"]["meter_id"]}
        topology = records.get_asset_topology(**key)
        meter, transformer = topology["meter_id"], topology["transformer_id"]
        code = (case["image_truth"] or {}).get("display_code")
        calls = {
            "get_asset_topology": key,
            "query_outage_records": {"transformer_id": transformer},
            "get_meter_telemetry": {"meter_id": meter},
            "get_work_orders": {"transformer_id": transformer},
            "retrieve_documents": {"query": code or "planned_outage"},
        }
        listed = [(name, arguments) for name, arguments in calls.items() if name in needed]
        order = expected["work_order"]
        if order["action"] != "none":
            listed.append(("propose_work_order", {
                "action": order["action"], "priority": expected["priority"], "reason": "x",
                "meter_id": order["target"]}))
        return listed

    def test_a_rejected_brief_goes_back_once_with_the_tools(self):
        case = self.start()
        model = Model([[], self.lookups() + [DISPATCH]], NEW_FAULT, NEW_FAULT)
        outcome = agent.run(case, self.records, None, model)
        self.assertEqual((outcome["status"], outcome["action"], outcome["failed_checks"]),
                         ("awaiting_review", "dispatch_crew", []))
        self.assertEqual(self.controls(), ["brief_rejected"])
        self.assertIn("Not checked yet", model.seen[2][-1]["content"])

    def test_faults_hidden_by_a_missing_lookup_are_told_before_the_second_draft(self):
        early = {**NEW_FAULT, "classification": "customer_side_issue"}
        model = Model([[], self.lookups(), [], [DISPATCH], []], early, NEW_FAULT)
        outcome = agent.run(self.start(), self.records, None, model)
        self.assertEqual((outcome["status"], outcome["action"], outcome["failed_checks"]),
                         ("awaiting_review", "dispatch_crew", []))
        self.assertEqual(self.controls(), ["brief_rejected", "brief_rechecked"])
        self.assertIn("customer_side_issue needs", model.seen[-1][-1]["content"])

    def test_a_brief_that_fails_twice_is_escalated_without_its_work_order(self):
        case = self.start()
        wrong = {**NEW_FAULT, "classification": "customer_side_issue"}
        outcome = agent.run(case, self.records, None,
                            Model([self.lookups() + [DISPATCH], []], wrong, wrong))
        self.assertEqual((outcome["status"], outcome["action"], outcome["classification"]),
                         ("escalated", "none", "customer_side_issue"))
        self.assertIsNone(case.state["proposal"])
        self.assertEqual(self.controls(),
                         ["brief_rejected", "verification_failed", "proposal_withdrawn",
                          "priority_set"])
        self.assertIn("customer_side_issue needs", outcome["failed_checks"][0])

    def test_the_models_priority_is_replaced_without_sending_the_brief_back(self):
        case = self.start()
        proposal = ("propose_work_order", {**DISPATCH[1], "priority": "P3"})
        outcome = agent.run(case, self.records, None,
                            Model([self.lookups() + [proposal], []], {**NEW_FAULT, "priority": "P3"}))
        self.assertEqual((outcome["status"], outcome["priority"]), ("awaiting_review", "P2"))
        self.assertEqual(case.state["proposal"]["priority"], "P2")
        self.assertEqual(self.controls(), ["priority_set"])

    def test_an_explanation_naming_another_priority_gets_a_note(self):
        drafted = {**NEW_FAULT, "explanation": "The meter is off, so this is P3.", "priority": "P3"}
        outcome = agent.run(self.start(), self.records, None,
                            Model([self.lookups() + [DISPATCH], []], drafted))
        self.assertEqual(outcome["explanation"], drafted["explanation"])
        self.assertIn("P2, is set by the application", outcome["priority_note"])
        self.assertIn("names P3", outcome["priority_note"])

    def test_no_note_when_the_explanation_agrees_or_there_is_no_priority(self):
        self.assertEqual(
            [verify.priority_note(*given) for given in
             (("This is P2.", "P2"), ("The meter is off.", "P2"), ("Maybe P1.", None))],
            [None, None, None])

    def test_an_outage_with_a_crew_assigned_is_p3(self):
        when = "2026-11-12T15:10"
        case = Case.create(self.folder, "C11", intake("Meter MTR-14092 is off", when))
        calls = [("get_asset_topology", {"meter_id": "MTR-14092"}),
                 ("query_outage_records", {"transformer_id": "TX-197"}),
                 ("get_work_orders", {"transformer_id": "TX-197"})]
        drafted = {**NEW_FAULT, "classification": "known_outage", "action": "none",
                   "target": None, "evidence": ["OUT-905", "WO-5005"]}
        outcome = agent.run(case, Records(self.db, when), None, Model([calls, []], drafted))
        self.assertEqual((outcome["status"], outcome["priority"], outcome["failed_checks"]),
                         ("awaiting_review", "P3", []))

    def test_priority_follows_the_classification_and_the_records(self):
        known = {"down": [], "open_orders": []}
        assigned = {"down": [], "open_orders": ["WO-1"]}
        down = {"down": ["query_outage_records"], "open_orders": None}
        self.assertEqual(
            [verify.priority_of(*given) for given in
             ((None, known), ("hazard", assigned), ("new_fault", known), ("new_fault", assigned),
              ("planned_maintenance", known), ("customer_side_issue", known),
              ("unverified", down))],
            [None, "P1", "P2", "P3", "P3", "P3", "P2"])

    def test_bad_evidence_is_removed_but_the_checked_work_order_stands(self):
        bad = {**NEW_FAULT, "evidence": ["telemetry:MTR-33917", "OUT-999"]}
        outcome = agent.run(self.start(), self.records, None,
                            Model([self.lookups() + [DISPATCH], []], bad, bad))
        self.assertEqual((outcome["status"], outcome["action"]), ("escalated", "dispatch_crew"))
        self.assertEqual(outcome["evidence"], ["telemetry:MTR-33917"])

    def test_evidence_links_point_at_the_trace_line_that_holds_it(self):
        labelled = {**NEW_FAULT, "evidence": ["telemetry: MTR-33917", "report:2026-11-12T17:15"],
                    "gaps": ["none", "No."]}
        outcome = agent.run(self.start(), self.records, None,
                            Model([self.lookups() + [DISPATCH], []], labelled))
        self.assertEqual((outcome["evidence"], outcome["gaps"]),
                         (["telemetry:MTR-33917", "report"], []))
        events = {e["seq"]: e for e in self.events()}
        self.assertEqual(events[outcome["evidence_links"]["report"]]["event"], "input_received")
        self.assertEqual(events[outcome["evidence_links"]["telemetry:MTR-33917"]]["tool"],
                         "get_meter_telemetry")

    def test_a_source_that_is_down_allows_only_unverified(self):
        records = FailingRecords(self.records,
                                 [{"tool": "query_outage_records", "mode": "error", "times": 99}])
        unverified = {**NEW_FAULT, "classification": "unverified", "action": "none",
                      "target": None, "evidence": ["report"]}
        calls = self.lookups()[:2] + [DISPATCH]
        withdraw = [("propose_work_order", {"action": "none", "priority": "P2", "reason": "down"})]
        model = Model([calls, [], withdraw, []], NEW_FAULT, unverified)
        outcome = agent.run(self.start(), records, None, model)
        self.assertEqual((outcome["classification"], outcome["action"], outcome["failed_checks"]),
                         ("unverified", "none", []))

    def test_a_question_is_refused_when_the_meter_is_known(self):
        asks = {**NEW_FAULT, "status": "awaiting_clarification", "question": "Meter ID?",
                "action": "none", "target": None, "evidence": []}
        outcome = agent.run(self.start(), self.records, None, Model([], asks, asks))
        self.assertEqual(outcome["status"], "escalated")
        self.assertIn("do not ask", outcome["failed_checks"][0])

    def test_a_hazard_is_not_sent_back(self):
        model = Model([], {**NEW_FAULT, "evidence": []})
        outcome = agent.run(self.start("Sparks from the pole"), self.records, None, model)
        self.assertEqual((outcome["classification"], outcome["evidence"]), ("hazard", ["report"]))
        self.assertEqual((len(model.seen), self.controls().count("brief_rejected")), (2, 0))

    def test_labels_are_removed_and_nothing_else(self):
        self.assertEqual([verify.tidy(item) for item in
                          ("outage:OUT-905", "work_order:WO-5005", "doc:E-12", "Report: a line",
                           "doc:guide:p3", "OUT-905")],
                         ["OUT-905", "WO-5005", "doc:E-12", "report", "doc:guide:p3", "OUT-905"])


if __name__ == "__main__":
    unittest.main()
