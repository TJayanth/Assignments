import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from generate_data import generate  # noqa: E402
from triage.actions import Proposals  # noqa: E402
from triage.case import Case  # noqa: E402
from triage.intake import intake  # noqa: E402
from triage.tools import Records  # noqa: E402

WHEN = "2026-11-12T17:15"


class CaseTest(unittest.TestCase):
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

    def start(self, text="No electricity since this afternoon.", **extra):
        return Case.create(self.folder, "C07", intake(text, WHEN, **extra))

    def trace(self):
        lines = (self.folder / "trace.jsonl").read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def events(self):
        return [line["event"] for line in self.trace()]

    def test_no_personal_data_reaches_the_saved_files(self):
        self.start("My name is Ravi, call 98400 12345. No power.")
        saved = "".join(p.read_text(encoding="utf-8") for p in self.folder.iterdir())
        self.assertNotIn("Ravi", saved)
        self.assertNotIn("98400", saved)
        self.assertEqual(self.trace()[0]["masked_items"], 2)

    def test_hazard_and_unread_photo_are_recorded(self):
        image = self.folder.parent / "pole.png"
        Image.new("RGB", (20, 20)).save(image)
        failed = lambda path: {"image": Path(path).as_posix(), "observation": None,
                               "error": "no reply", "attempts": [{"seed": 42}]}
        case = self.start("The pole is on fire", image=image, observe=failed)
        self.assertEqual(self.events(),
                         ["input_received", "vlm_observation", "control_triggered"])
        self.assertEqual(self.trace()[1]["attempts"], [{"seed": 42}])
        self.assertIn("no reply", case.state["gaps"][0])
        self.assertTrue(case.state["hazard"]["hazard"])

    def test_status_follows_the_flow_and_each_change_has_a_reason(self):
        case = self.start()
        for wrong in ("closed", "awaiting_review", "done"):
            with self.assertRaises(ValueError):
                case.set_status(wrong, "")
        self.assertEqual(case.state["status"], "intake")
        case.set_status("investigating", "intake complete")
        case.set_status("awaiting_review", "draft ready")
        case.set_status("closed", "approved")
        with self.assertRaises(ValueError):
            case.set_status("investigating", "")
        self.assertEqual([line["reason"] for line in self.trace()[1:]],
                         ["intake complete", "draft ready", "approved"])

    def test_requested_and_executed_calls_are_recorded_separately(self):
        case = self.start("Meter MTR-33917 is off")
        checker = case.validator()
        case.call_tool(checker, self.records, "get_asset_topology", {"meter_id": "MTR-11111"})
        case.call_tool(checker, self.records, "get_asset_topology", {"meter_id": "MTR-33917"})
        self.assertEqual(self.events()[1:], [
            "model_requested_tool", "validation_result",
            "model_requested_tool", "validation_result", "tool_executed"])
        rejected, accepted = case.state["tool_calls"]
        self.assertEqual((rejected["executed"], rejected["result"]["error"]),
                         (False, "id_not_seen"))
        self.assertEqual(self.trace()[accepted["trace_seq"] - 1]["event"], "tool_executed")
        self.assertEqual(self.trace()[rejected["trace_seq"] - 1]["event"], "validation_result")

    def test_accepted_proposal_is_saved(self):
        case = self.start("Meter MTR-33917 is off")
        proposals = Proposals(self.records)
        arguments = {"action": "dispatch_crew", "priority": "P2", "reason": "off",
                     "meter_id": "MTR-33917"}
        case.call_tool(case.validator(), proposals, "propose_work_order", arguments)
        saved = Case.load(self.folder).state["proposal"]
        self.assertEqual((saved["action"], saved["status"]),
                         ("dispatch_crew", "awaiting_approval"))

    def test_paused_case_resumes_from_disk_with_the_ids_it_has_seen(self):
        case = self.start()
        case.set_status("investigating", "intake complete")
        case.set_status("awaiting_clarification", "asked for the meter ID")

        resumed = Case.load(self.folder)
        self.assertEqual(resumed.validator().known_ids, set())
        resumed.reply(intake("It is meter MTR-33917.", WHEN))
        checker = resumed.validator()
        found = resumed.call_tool(checker, self.records, "get_asset_topology",
                                  {"meter_id": "MTR-33917"})
        self.assertEqual(resumed.state["status"], "investigating")
        self.assertIn(found["transformer_id"], Case.load(self.folder).validator().known_ids)
        self.assertEqual([line["seq"] for line in self.trace()],
                         list(range(1, len(self.trace()) + 1)))

    def test_a_reply_can_raise_the_hazard_flag(self):
        case = self.start()
        case.set_status("investigating", "intake complete")
        case.set_status("awaiting_clarification", "asked for the meter ID")
        case.reply(intake("No idea, but the pole is sparking now", WHEN))
        self.assertTrue(case.state["hazard"]["hazard"])
        self.assertIn("control_triggered", self.events())

    def test_reply_is_refused_unless_one_is_awaited(self):
        case = self.start()
        with self.assertRaises(ValueError):
            case.reply(intake("MTR-33917", WHEN))
        self.assertEqual(len(case.state["inputs"]), 1)

    def test_an_existing_trace_is_never_appended_to_by_a_new_case(self):
        self.start()
        with self.assertRaises(FileExistsError):
            self.start()


if __name__ == "__main__":
    unittest.main()
