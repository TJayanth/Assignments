import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from generate_data import generate, load_cases  # noqa: E402
from run_baseline import meter_for, persistent_failures, run_case  # noqa: E402
from triage import baseline, llm  # noqa: E402

SPEC = load_cases()
CASES = {c["case_id"]: c for c in SPEC["cases"]}


def reply(content, done_reason="stop"):
    return {"message": {"content": content}, "done_reason": done_reason,
            "total_duration": 2_000_000_000, "prompt_eval_count": 100, "eval_count": 20}


def scripted(*replies):
    """A stand-in for the model that records what it was sent."""
    queue, sent = list(replies), []

    def chat(model, messages, **settings):
        sent.append(messages)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return chat, sent


class CaseInputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = generate(Path(cls.tmp.name) / "ops.db")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def sent_for(self, case_id):
        case = dict(CASES[case_id])
        case["input"] = {**case["input"], "image": None}  # rendered images may not exist
        chat, sent = scripted(reply("{}"))
        run_case(case, SPEC["date"], self.db, chat)
        return sent[0][1]["content"]

    def test_which_meter_the_records_are_for(self):
        self.assertEqual(meter_for(CASES["C13"]), "MTR-45120")  # from the report
        self.assertEqual(meter_for(CASES["C01"]), "MTR-48213")  # from the photo
        self.assertIsNone(meter_for(CASES["C08"]))  # unreadable photo
        self.assertIsNone(meter_for(CASES["C25"]))  # the account decides

    def test_the_account_meter_outranks_the_photo(self):
        content = self.sent_for("C25")
        self.assertIn("MTR-47802", content)
        self.assertNotIn("MTR-90017", content)

    def test_no_meter_means_no_records(self):
        self.assertIn("Records: none", self.sent_for("C02"))

    def test_only_a_persistent_failure_reaches_the_baseline(self):
        self.assertEqual(persistent_failures(CASES["C27"]), set())
        content = self.sent_for("C28")
        records = json.loads(content.split("Records: ")[1])
        self.assertEqual(records["query_outage_records"]["error"], "unavailable")
        self.assertTrue(records["get_meter_telemetry"]["ok"])


class MessageTest(unittest.TestCase):
    def test_rules_procedures_and_photo_are_sent(self):
        system, user = baseline.build_messages("No power", None, "2026-11-12T18:40", {},
                                               ROOT / "data" / "photos" / "photo_01.jpg")
        for text in ("# Triage rules", "[E-04]", "[planned_outage]", "[hazard_response]"):
            self.assertIn(text, system["content"])
        self.assertEqual(len(user["images"]), 1)

    def test_no_photo_sends_no_image(self):
        user = baseline.build_messages("No power", None, "2026-11-12T18:40", {})[1]
        self.assertNotIn("images", user)


class RunTest(unittest.TestCase):
    def test_a_good_reply_takes_one_call(self):
        result = baseline.run([], scripted(reply('{"status": "escalated"}'))[0])
        self.assertEqual((result["answer"], result["error"], result["calls"]),
                         ({"status": "escalated"}, None, 1))

    def test_an_empty_reply_is_retried_once(self):
        result = baseline.run([], scripted(reply(""), reply("{}"))[0])
        self.assertEqual((result["answer"], result["calls"], result["seconds"]), ({}, 2, 4.0))

    def test_running_out_of_budget_is_not_retried(self):
        result = baseline.run([], scripted(reply("", "length"))[0])
        self.assertEqual((result["answer"], result["calls"]), (None, 1))

    def test_failure_is_recorded_not_raised(self):
        chat = scripted(llm.ModelError("HTTP 400: too long"), reply("[1]", "length"))[0]
        result = baseline.run([], chat)
        self.assertIsNone(result["answer"])
        self.assertIn("unusable reply (length)", result["error"])
        self.assertEqual(result["calls"], 2)


if __name__ == "__main__":
    unittest.main()
