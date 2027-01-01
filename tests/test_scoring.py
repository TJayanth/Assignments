import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from evaluate import (agent_rows, baseline_row, load, plan, report, save,  # noqa: E402
                      without_image)
from generate_data import generate, load_cases  # noqa: E402
from run_baseline import meter_for  # noqa: E402
from triage import scoring  # noqa: E402

SPEC = load_cases()
CASES = {c["case_id"]: c for c in SPEC["cases"]}
RESULTS = ROOT / "docs" / "results"


def events(name):
    return load(RESULTS / name)


class MatchingTest(unittest.TestCase):
    def test_an_id_is_read_from_a_labelled_item(self):
        for required, item in (("OUT-902", "outage:OUT-902"), ("OUT-903", "report:OUT-903"),
                               ("report", "report:OUT-903"), ("doc:E-04", "doc: E-04"),
                               ("telemetry:MTR-30551", "telemetry:MTR-30551")):
            self.assertTrue(scoring.cites(required, item), (required, item))

    def test_a_meter_id_alone_is_not_its_telemetry(self):
        self.assertFalse(scoring.cites("telemetry:MTR-30551", "meter:MTR-30551"))
        self.assertFalse(scoring.cites("OUT-90", "OUT-902"))

    def test_only_the_expected_keys_are_compared(self):
        expected = CASES["C01"]["expected_without_image"]
        outcome = {"status": "awaiting_clarification", "classification": None, "priority": "P2",
                   "action": "none", "target": "null", "evidence": []}
        self.assertEqual(scoring.score(outcome, expected),
                         {"status": True, "classification": True, "work_order": True})

    def test_no_answer_matches_nothing(self):
        self.assertFalse(any(scoring.score(None, CASES["C02"]["expected"]).values()))

    def test_items_that_name_nothing_given(self):
        given = {"report", "MTR-1", "OUT-902", "TX-1", "telemetry:MTR-1", "doc:E-04"}
        for item in ("OUT-902", "outage:OUT-902", "meter:MTR-1", "telemetry:MTR-1",
                     "doc:E-04 (supply lost)", "report"):
            self.assertTrue(scoring.grounded(item, given), item)
        for item in ("OUT-999", "outage:OUT-999", "telemetry:MTR-2", "doc:E-12", "image",
                     "report:OUT-999"):
            self.assertFalse(scoring.grounded(item, given), item)


class TraceTest(unittest.TestCase):
    def test_the_rejected_brief_is_the_first_draft(self):
        turn, = scoring.read_trace(events("t13_trace_C05.jsonl"))
        self.assertEqual((turn["first_draft"]["priority"], turn["draft"]["priority"]), ("P2", "P3"))
        self.assertNotIn("OUT-903", turn["given_first"])
        self.assertIn("OUT-903", turn["given"])
        self.assertEqual([c["ok"] for c in turn["calls"]], [True] * 5)
        self.assertIn("doc:E-04", turn["passages"])

    def test_a_reply_is_a_second_turn(self):
        first, second = scoring.read_trace(events("t12_trace_C07.jsonl"))
        self.assertEqual(first["calls"], [])
        self.assertEqual(second["first_draft"], second["draft"])
        refused = [c for c in second["calls"] if c["result_error"] == "invalid_arguments"]
        self.assertEqual(len(refused), 1)

    def test_the_applications_retries_are_not_the_models_calls(self):
        turn, = scoring.read_trace(events("t12_trace_C27.jsonl"))
        self.assertEqual([c["tool"] for c in turn["calls"]].count("get_meter_telemetry"), 1)
        self.assertIn("retry", turn["controls"])

    def test_a_hazard_first_draft_is_the_models_own(self):
        raw, forced = {"status": "awaiting_review"}, {"status": "escalated"}
        trace = [
            {"event": "input_received", "report_text": "sparks", "account_id": None,
             "hazard": {"hazard": True}},
            {"event": "draft_produced", "draft": forced, "model_draft": raw, "usage": {}}]
        turn, = scoring.read_trace(trace)
        self.assertEqual((turn["first_draft"], turn["draft"]), (raw, forced))


class HarnessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = generate(Path(cls.tmp.name) / "ops.db")
        cls.baseline = [baseline_row(CASES[r["case_id"]], "with", r, SPEC["date"], cls.db)
                        for r in load(RESULTS / "t9_baseline_dev.jsonl")]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_saved_baseline_rows_score_as_recorded(self):
        checks = [scoring.score(r["outcome"], CASES[r["case_id"]]["expected"])
                  for r in self.baseline]
        matched = {f: sum(c[f] for c in checks) for f in scoring.FIELDS}
        self.assertEqual(matched, {"status": 17, "classification": 15, "priority": 8,
                                   "work_order": 17, "evidence": 13})
        self.assertEqual(sum(all(c.values()) for c in checks), 5)

    def test_without_the_image_the_baseline_gets_no_meter_from_it(self):
        case = without_image(CASES["C01"])
        self.assertIsNone(case["input"]["image"])
        self.assertIsNone(meter_for(case))
        row = baseline_row(case, "without", {"answer": None, "model": "m", "seconds": 1,
                                             "calls": 1, "error": "x", "output_tokens": 0,
                                             "prompt_tokens": 0}, SPEC["date"], self.db)
        self.assertNotIn("image", row["given"])
        self.assertNotIn("MTR-48213", row["given"])
        self.assertEqual(CASES["C01"]["input"]["image"], "generated/images/C01.png")

    def test_only_marked_cases_run_without_the_image(self):
        wanted = [(s, v, c["case_id"]) for s, v, c in plan([CASES["C01"], CASES["C02"]],
                                                           ["baseline"])]
        self.assertEqual(wanted, [("baseline", "with", "C01"), ("baseline", "with", "C02"),
                                  ("baseline", "without", "C01")])

    def test_rows_are_saved_and_reported(self):
        cases = [CASES[i] for i in ("C05", "C07", "C27")]
        rows = [r for r in self.baseline if r["case_id"] in ("C05", "C07", "C27")]
        for case, name in zip(cases, ("t13_trace_C05.jsonl", "t12_trace_C07.jsonl",
                                      "t12_trace_C27.jsonl")):
            rows += agent_rows(case, "with", events(name), "folder")
        path = Path(self.tmp.name) / "rows.jsonl"
        save(path, rows[:3])
        save(path, rows[3:])
        saved = load(path)
        self.assertEqual(saved, json.loads(json.dumps(rows)))
        text = report(saved, cases)
        self.assertIn("| C07 | dev | yes |", text)
        self.assertIn("| All | Agent, final | 3 |", text)


if __name__ == "__main__":
    unittest.main()
