"""The review flow and what the screen shows, with a scripted model in place of Ollama."""
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from generate_data import generate  # noqa: E402
from test_verify import DISPATCH, METER, NEW_FAULT, Model  # noqa: E402
from triage import review, ui  # noqa: E402
from triage.intake import IntakeError  # noqa: E402
from triage.memory import Memory  # noqa: E402
from triage.review import Desk  # noqa: E402
from triage.tools import Records  # noqa: E402

WHEN = "2026-11-12T17:15"
REPORT = "Meter MTR-33917 is off"
ASK = {**NEW_FAULT, "status": "awaiting_clarification", "evidence": [], "action": "none",
       "question": "What is the meter ID?"}


class ReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = tempfile.TemporaryDirectory()
        cls.db = generate(Path(cls.data.name) / "ops.db")

    @classmethod
    def tearDownClass(cls):
        cls.data.cleanup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.memory = Memory(self.temp / "memory.db")
        self.desk = Desk(self.db, self.temp / "cases", self.memory, None, observe=self.observe)

    def observe(self, image):
        return {"image": Path(image).as_posix(), "error": None, "attempts": [],
                "observation": {"meter_id": "MTR-33917", "display_code": None, "hazard": "none"}}

    def lookups(self):
        transformer = Records(self.db, WHEN).get_asset_topology(**METER)["transformer_id"]
        return [("get_asset_topology", METER),
                ("query_outage_records", {"transformer_id": transformer}),
                ("get_meter_telemetry", METER),
                ("get_work_orders", {"transformer_id": transformer})]

    def script(self, *briefs, rounds=1):
        self.desk.generate = Model([self.lookups() + [DISPATCH], []] * rounds, *briefs)

    def briefed(self, text=REPORT, **extra):
        self.script(NEW_FAULT)
        case = self.desk.open(text, WHEN, **extra)
        self.desk.investigate(case)
        return case

    def controls(self, case, name):
        return [e for e in review.events(case.folder) if e.get("control") == name]

    def history(self):
        return self.memory.history(("MTR-33917", None), "another")

    def test_approve_executes_the_shown_payload_once_and_closes(self):
        case = self.briefed()
        shown = dict(case.state["proposal"])
        self.assertEqual(review.allowed(case),
                         ("approve", "request_changes", "reject", "escalate"))
        self.assertEqual(self.controls(case, "simulated_execution"), [])
        self.desk.decide(case, "approve")
        self.assertEqual([e["proposal"] for e in self.controls(case, "simulated_execution")],
                         [shown])
        self.assertEqual((case.state["status"], case.state["proposal"]["status"]),
                         ("closed", "executed_simulated"))
        with self.assertRaises(ValueError):
            self.desk.decide(case, "approve")
        self.assertEqual(len(self.controls(case, "simulated_execution")), 1)

    def test_reject_withdraws_the_work_order_and_is_not_carried_forward(self):
        case = self.briefed()
        with self.assertRaisesRegex(ValueError, "reason"):
            self.desk.decide(case, "reject", "  ")
        self.assertEqual(case.state["status"], "awaiting_review")
        self.desk.decide(case, "reject", "Not our supply area.")
        self.assertEqual((case.state["status"], case.state["proposal"]), ("closed", None))
        self.assertEqual(len(self.controls(case, "proposal_withdrawn")), 1)
        self.assertEqual(self.controls(case, "simulated_execution"), [])
        self.assertEqual(self.history(), [])

    def test_request_changes_runs_again_with_the_comment(self):
        case = self.briefed()
        self.desk.decide(case, "request_changes", "Check the work orders again.")
        self.assertEqual(case.state["status"], "investigating")
        self.script(NEW_FAULT)
        self.desk.investigate(case)
        self.assertIn("Check the work orders again.", self.desk.generate.seen[0][1]["content"])
        self.assertEqual(case.state["status"], "awaiting_review")

    def test_escalate_records_and_an_escalated_case_stays_so(self):
        case = self.briefed()
        for comment in ("Supervisor to check.", "Still open."):
            self.desk.decide(case, "escalate", comment)
        self.assertEqual(case.state["status"], "escalated")
        changes = [e["new"] for e in review.events(case.folder) if e["event"] == "status_change"]
        self.assertEqual(changes.count("escalated"), 1)
        self.assertEqual(len(self.history()), 2)

    def test_a_hazard_dispatch_waits_for_approval(self):
        case = self.briefed("Sparks at meter MTR-33917")
        self.assertEqual(case.state["status"], "escalated")
        self.assertEqual(self.controls(case, "simulated_execution"), [])
        self.desk.decide(case, "approve")
        self.assertEqual(self.controls(case, "simulated_execution")[0]["proposal"]["action"],
                         "emergency_dispatch")

    def test_a_stopped_investigation_cannot_be_approved(self):
        self.desk.generate = Model([], {}, {})  # no usable brief
        case = self.desk.open(REPORT, WHEN)
        self.desk.investigate(case)
        self.assertEqual(review.allowed(case), ("request_changes", "reject", "escalate"))
        with self.assertRaises(ValueError):
            self.desk.decide(case, "approve")
        self.assertIn("cannot be approved", ui.outcome(case))

    def test_a_question_to_the_customer_takes_a_reply_not_a_review(self):
        self.desk.generate = Model([], ASK, ASK)
        case = self.desk.open("My power is off", WHEN)
        self.desk.investigate(case)
        self.assertEqual(review.allowed(case), ())
        self.script(NEW_FAULT)
        self.desk.reply(case, "It is MTR-33917")
        self.desk.investigate(case)
        self.assertEqual(case.state["status"], "awaiting_review")

    def test_the_case_keeps_its_own_copy_of_the_photo(self):
        upload = self.temp / "my name is on this file.png"
        Image.new("RGB", (20, 20)).save(upload)
        case = self.desk.open(REPORT, WHEN, image=upload)
        upload.unlink()
        self.assertEqual(Path(case.state["inputs"][0]["image"]), case.folder / "photo_1.png")
        self.assertIsNotNone(ui.photo(case))

    def test_a_bad_input_writes_nothing(self):
        text = self.temp / "note.png"
        text.write_text("not an image")
        for arguments in (("", WHEN), (REPORT, "today"), (REPORT, WHEN, None, text)):
            with self.subTest(arguments=arguments), self.assertRaises(IntakeError):
                self.desk.open(*arguments)
        self.assertFalse((self.temp / "cases").exists())

    def test_every_cited_item_shows_what_it_holds(self):
        case = self.briefed()
        rows = review.evidence(case)
        self.assertEqual([row["id"] for row in rows], case.state["draft"]["evidence"])
        self.assertEqual(rows[0]["source"], "get_meter_telemetry")
        self.assertFalse(rows[0]["detail"]["supplied"])
        traced = review.events(case.folder)[rows[0]["trace_line"] - 1]
        self.assertEqual(traced["tool"], "get_meter_telemetry")

    def test_a_question_written_as_the_word_null_is_not_shown(self):
        case = self.briefed()
        for word, shown in (("null", False), ("None.", False), ("What is the meter ID?", True)):
            case.state["draft"]["question"] = word
            with self.subTest(word=word):
                self.assertEqual("Question for the customer" in ui.brief_text(case), shown)

    def test_customer_text_cannot_add_markup_to_the_screen(self):
        self.script(NEW_FAULT)
        case = self.desk.open("MTR-33917 off ![x](http://a.example/p) <img src=y> "
                              "www.a.example a@b.example", WHEN)
        text = ui.brief_text(case)
        for markup in ("<img", "![x](", "://", "www.", "a@b"):
            self.assertNotIn(markup, text)


if __name__ == "__main__":
    unittest.main()
