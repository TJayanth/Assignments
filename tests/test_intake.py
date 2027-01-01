import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from generate_data import load_cases  # noqa: E402
from triage import hazard  # noqa: E402
from triage.intake import IntakeError, intake, mask  # noqa: E402

DEV = [c for c in load_cases()["cases"] if c["split"] == "dev"]
WHEN = "2026-11-12T18:40"

# Made-up wording, one or more per entry of the hazard list (decision 26).
DANGERS = (
    "A cable is lying on the ground outside",
    "The overhead line snapped in the wind",
    "There is a low hanging wire near the gate",
    "I can see sparks from the box",
    "Something is arcing on the pole",
    "Smoke is coming from the meter cupboard",
    "The transformer is on fire",
    "Water is all around the transformer",
    "The substation is flooded",
    "There is a smell of burning",
    "The fuse box is buzzing loudly",
    "My neighbour got an electric shock",
    "No sparks, but please check",  # negations still escalate: tuned toward false alarms
)


class HazardTest(unittest.TestCase):
    def test_each_kind_of_danger_is_found(self):
        for text in DANGERS:
            self.assertTrue(hazard.scan_text(text), text)

    def test_development_reports_raise_only_the_expected_text_hazard(self):
        flagged = [c["case_id"] for c in DEV if hazard.scan_text(c["input"]["report_text"])]
        self.assertEqual(flagged, ["C09"])

    def test_text_or_photo_alone_is_enough(self):
        self.assertTrue(hazard.assess("sparks", {"hazard": "none"})["hazard"])
        self.assertTrue(hazard.assess("no power", {"hazard": "sparking"})["hazard"])
        self.assertFalse(hazard.assess("no power", None)["hazard"])

    def test_a_hazard_overrides_the_draft_and_nothing_else_changes_it(self):
        draft = {"status": "awaiting_review", "classification": "new_fault", "priority": "P3",
                 "action": "none", "target": "MTR-00001", "explanation": "All fine."}
        forced = hazard.enforce(hazard.assess("a fire"), draft, "MTR-27436")
        self.assertEqual(forced, {**draft, **hazard.ESCALATION, "target": "MTR-27436"})
        self.assertEqual(hazard.enforce(hazard.assess("no power"), draft), draft)


class MaskingTest(unittest.TestCase):
    def test_phone_email_and_names_are_masked(self):
        for given, expected in (
            ("Call me on 98400 12345.", "Call me on [phone]."),
            ("Ring +91-98400-12345 please", "Ring [phone] please"),
            ("My number is (044) 2257 8280", "My number is [phone]"),
            ("Mail asha.rao@example.com today", "Mail [email] today"),
            ("My name is ravi and power is off", "My name is [name] and power is off"),
            ("This is Meena Kumari, no power", "This is [name], no power"),
            ("Ask for Mrs. Fernandes at the gate", "Ask for Mrs. [name] at the gate"),
            ("No supply.\nThanks, Arjun Das", "No supply.\nThanks, [name]"),
        ):
            self.assertEqual(mask(given)[0], expected)

    def test_ids_times_dates_and_readings_are_kept(self):
        for text in ("Meter MTR-48213 and account ACC-40218 are off",
                     "No power since 18:10 on 2026-11-12, reading 004532.5 on 12-11-2026",
                     "I am without power, this is the third time"):
            self.assertEqual(mask(text), (text, 0))

    def test_development_reports_are_unchanged(self):
        for case in DEV:
            text = case["input"]["report_text"]
            self.assertEqual(mask(text), (text, 0), case["case_id"])


class IntakeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.image = self.folder / "meter.png"
        Image.new("RGB", (40, 30)).save(self.image)

    def observe(self, **fields):
        observation = {"meter_id": None, "description": "A meter.", "hazard": "none", **fields}
        return lambda image: {"image": Path(image).as_posix(), "observation": observation,
                              "error": None, "attempts": []}

    def test_masked_case_keeps_the_image_link_and_learns_its_ids(self):
        case = intake("This is Sparky, call 98400 12345", WHEN, "acc-40218", self.image,
                      self.observe(meter_id="MTR-48213"))
        self.assertEqual(case["report_text"], "This is [name], call [phone]")
        self.assertEqual(case["masked_items"], 2)
        self.assertEqual(case["image"], self.image.as_posix())
        self.assertTrue(case["hazard"]["hazard"], "the scan reads the text before masking")

    def test_unread_photo_leaves_the_text_hazard_in_force(self):
        failed = lambda image: {"image": Path(image).as_posix(), "observation": None,
                                "error": "no reply", "attempts": []}
        case = intake("The pole is on fire", WHEN, image=self.image, observe=failed)
        self.assertEqual(case["image_error"], "no reply")
        self.assertTrue(case["hazard"]["hazard"])

    def test_bad_inputs_are_refused_before_the_model_runs(self):
        text_file = self.folder / "notes.png"
        text_file.write_text("not an image", encoding="utf-8")
        gif = self.folder / "moving.gif"
        Image.new("RGB", (4, 4)).save(gif)
        called = []
        for arguments in (("  ", WHEN), ("x" * 2001, WHEN), ("no power", "yesterday"),
                          ("no power", WHEN, "ACC-1"), ("no power", WHEN, None, text_file),
                          ("no power", WHEN, None, gif),
                          ("no power", WHEN, None, self.folder / "missing.png")):
            with self.assertRaises(IntakeError, msg=str(arguments)[:80]):
                intake(*arguments, observe=called.append)
        self.assertEqual(called, [])


if __name__ == "__main__":
    unittest.main()
