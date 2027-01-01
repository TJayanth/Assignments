"""The agent loop's limits and rules, with a scripted model in place of Ollama.

The brief checks are switched off here; test_verify.py covers them.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from generate_data import generate  # noqa: E402
from run_agent import FailingRecords  # noqa: E402
from triage import agent, llm, verify  # noqa: E402
from triage.case import Case  # noqa: E402
from triage.intake import intake  # noqa: E402
from triage.tools import Records  # noqa: E402

WHEN = "2026-11-12T17:15"
BRIEF = {"explanation": "x", "status": "awaiting_review", "classification": "new_fault",
         "priority": "P2", "action": "none", "target": None, "evidence": [], "gaps": [],
         "question": None}
METER = {"meter_id": "MTR-33917"}
DISPATCH = {"action": "dispatch_crew", "priority": "P2", "reason": "off", **METER}
CUT_OFF = "cut off"


class Model:
    """Plays back tool calls turn by turn, then the brief."""

    def __init__(self, *turns, brief=None, **changes):
        self.turns = list(turns)
        self.brief = json.dumps({**BRIEF, **changes}) if brief is None else brief
        self.seen = []

    def __call__(self, messages, tools=None, schema=None, timeout=None):
        self.seen.append(list(messages))
        if schema:
            return {"message": {"content": self.brief}}
        calls = self.turns.pop(0) if self.turns else []
        if calls == CUT_OFF:
            return {"message": {"content": "Okay, let's"}, "done_reason": "length"}
        return {"message": {"content": "", "tool_calls": [
            {"function": {"name": name, "arguments": arguments}} for name, arguments in calls]}}


def down(records, tool, times):
    return FailingRecords(records, [{"tool": tool, "mode": "timeout", "times": times}])


class AgentTest(unittest.TestCase):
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
        self.folder = Path(temp.name) / "case"
        unchecked = mock.patch.object(verify, "check", return_value=[])
        unchecked.start()
        self.addCleanup(unchecked.stop)

    def start(self, text="Meter MTR-33917 is off", **extra):
        return Case.create(self.folder, "C07", intake(text, WHEN, **extra))

    def run_agent(self, case, model, records=None):
        return agent.run(case, records or self.records, None, model)

    def controls(self):
        lines = (self.folder / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        events = [json.loads(line) for line in lines]
        return [e["control"] for e in events if e["event"] == "control_triggered"]

    def test_work_order_comes_from_the_accepted_proposal(self):
        case = self.start()
        model = Model([("get_asset_topology", METER)], [("propose_work_order", DISPATCH)],
                      action="meter_check", target="MTR-00000")
        outcome = self.run_agent(case, model)
        self.assertEqual((outcome["action"], outcome["target"]), ("dispatch_crew", "MTR-33917"))
        self.assertEqual(case.state["status"], "awaiting_review")
        self.assertIn("transformer_id", model.seen[1][-1]["content"])

    def test_a_drafted_work_order_without_a_proposal_is_dropped(self):
        outcome = self.run_agent(self.start(), Model(action="dispatch_crew", target="MTR-33917"))
        self.assertEqual((outcome["action"], outcome["target"]), ("none", None))

    def test_a_one_off_failure_is_retried(self):
        case = self.start()
        records = down(self.records, "get_meter_telemetry", 1)
        self.run_agent(case, Model([("get_meter_telemetry", METER)]), records)
        self.assertEqual(self.controls(), ["retry"])
        self.assertEqual(case.state["gaps"], [])
        self.assertTrue(case.state["tool_calls"][-1]["result"]["ok"])

    def test_a_source_that_stays_down_becomes_a_gap(self):
        case = self.start()
        records = down(self.records, "get_meter_telemetry", 99)
        outcome = self.run_agent(case, Model([("get_meter_telemetry", METER)]), records)
        self.assertEqual(self.controls(), ["retry", "retry", "retry_limit"])
        self.assertEqual(len(case.state["tool_calls"]), 1 + agent.MAX_RETRIES)
        self.assertIn("get_meter_telemetry", outcome["gaps"][0])

    def test_a_repeated_call_is_not_run_and_still_counts(self):
        case = self.start()
        model = Model(*[[("get_asset_topology", METER)]] * 20)
        outcome = self.run_agent(case, model)
        self.assertEqual(len(case.state["tool_calls"]), 1)
        self.assertEqual(self.controls(),
                         ["repeat_call"] * (agent.MAX_TOOL_CALLS - 1) + ["tool_call_limit"])
        self.assertEqual((outcome["status"], outcome["classification"]), ("escalated", None))
        self.assertEqual(case.state["status"], "escalated")

    def test_a_tool_outside_the_list_is_not_run(self):
        case = self.start()
        self.run_agent(case, Model([("delete_records", {})]))
        call = case.state["tool_calls"][0]
        self.assertEqual((call["executed"], call["result"]["error"]), (False, "unknown_tool"))

    def test_an_oversized_prompt_is_not_sent(self):
        case = self.start()
        model = Model()
        with mock.patch.object(agent, "PROMPT_BUDGET", 10):
            self.run_agent(case, model)
        self.assertEqual((model.seen, self.controls()), ([], ["context_limit"]))

    def test_the_time_limit_escalates(self):
        with mock.patch.object(agent, "CASE_SECONDS", 0):
            outcome = self.run_agent(self.start(), Model())
        self.assertEqual((outcome["status"], self.controls()), ("escalated", ["time_limit"]))

    def test_a_failing_model_is_retried_once_then_escalates(self):
        model = mock.Mock(side_effect=llm.ModelError("no reply"))
        outcome = self.run_agent(self.start(), model)
        self.assertEqual((model.call_count, outcome["status"]), (2, "escalated"))
        self.assertEqual(self.controls(), ["model_failure"])

    def test_an_unusable_brief_escalates(self):
        for brief in ("not json", json.dumps({**BRIEF, "status": "closed"})):
            with self.subTest(brief=brief):
                self.folder = self.folder.with_name(f"case{len(brief)}")
                outcome = self.run_agent(self.start(), Model(brief=brief))
                self.assertEqual(outcome["status"], "escalated")
                self.assertEqual(self.controls(), ["no_draft"])

    def test_the_model_cannot_downgrade_a_hazard(self):
        case = self.start("Sparks from the pole, meter MTR-33917")
        outcome = self.run_agent(case, Model(priority="P3", classification="new_fault"))
        self.assertEqual(
            [outcome[k] for k in ("status", "classification", "priority", "action", "target")],
            ["escalated", "hazard", "P1", "emergency_dispatch", "MTR-33917"])
        self.assertEqual(case.state["proposal"]["action"], "emergency_dispatch")
        self.assertEqual(case.state["status"], "escalated")

    def test_hazard_work_order_uses_the_accounts_meter(self):
        account = self.records._query("SELECT account_id, meter_id FROM accounts LIMIT 1")[0]
        case = self.start("Smoke near MTR-33917", account_id=account["account_id"])
        outcome = self.run_agent(case, Model())
        self.assertEqual(outcome["target"], account["meter_id"])

    def test_a_question_pauses_the_case_and_the_reply_resumes_it(self):
        case = self.start("No electricity since this afternoon.")
        self.run_agent(case, Model(status="awaiting_clarification", question="Meter ID?"))
        self.assertEqual(case.state["status"], "awaiting_clarification")

        resumed = Case.load(self.folder)
        resumed.reply(intake("It is meter MTR-33917.", WHEN))
        model = Model([("get_asset_topology", METER)])
        self.run_agent(resumed, model)
        self.assertEqual(resumed.state["status"], "awaiting_review")
        self.assertIn("Customer reply: It is meter MTR-33917.", model.seen[0][1]["content"])

    def test_a_cut_off_reply_is_not_taken_as_finished(self):
        case = self.start()
        self.run_agent(case, Model(CUT_OFF, [("get_asset_topology", METER)]))
        self.assertEqual(self.controls(), ["output_cut_off"])
        self.assertEqual(len(case.state["tool_calls"]), 1)
        self.assertEqual(case.state["status"], "awaiting_review")

    def test_two_cut_off_replies_in_a_row_go_to_the_brief_with_a_gap(self):
        outcome = self.run_agent(self.start(), Model(CUT_OFF, CUT_OFF))
        self.assertEqual(outcome["status"], "awaiting_review")
        self.assertEqual(outcome["gaps"], [agent.CUT_SHORT])
        self.assertEqual(self.controls(), ["output_cut_off", "output_limit"])

    def test_a_gap_from_one_run_is_not_carried_into_the_next(self):
        case = self.start()
        self.run_agent(case, Model(CUT_OFF, CUT_OFF, status="awaiting_clarification"))
        case.reply(intake("It is meter MTR-33917.", WHEN))
        self.assertEqual(self.run_agent(case, Model())["gaps"], [])

    def test_a_long_result_is_shortened_for_the_model_only(self):
        passages = [{"cite": f"DOC-{n}", "text": "word " * 200} for n in range(5)]
        sent = agent.shorten({"ok": True, "passages": passages})
        self.assertLessEqual(len(sent), agent.MAX_RESULT_CHARS)
        self.assertEqual(json.loads(sent)["omitted"], 3)


if __name__ == "__main__":
    unittest.main()
