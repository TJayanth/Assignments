import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from generate_data import load_cases  # noqa: E402
from render_images import RENDERED_KINDS, render  # noqa: E402

CASES = load_cases()["cases"]
PHOTOS = ROOT / "data" / "photos"
SOURCES = json.loads((PHOTOS / "sources.json").read_text(encoding="utf-8"))


def of_kind(*kinds):
    return [c for c in CASES if (c["image_truth"] or {}).get("kind") in kinds]


class ImageTest(unittest.TestCase):
    def test_every_rendered_case_gets_the_same_image_each_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = {p.name: p.read_bytes() for p in render(Path(tmp) / "a")}
            again = {p.name: p.read_bytes() for p in render(Path(tmp) / "b")}
        self.assertEqual(first, again)
        replies = [Path(c["reply"]["image"]).name for c in CASES if "image" in c.get("reply", {})]
        self.assertEqual(sorted(first),
                         sorted([f"{c['case_id']}.png" for c in of_kind(*RENDERED_KINDS)] + replies))

    def test_image_paths_match_image_truth(self):
        for c in CASES:
            path, truth = c["input"]["image"], c["image_truth"]
            self.assertEqual(path is None, truth is None, c["case_id"])
            if truth and truth["kind"] in RENDERED_KINDS:
                self.assertEqual(path, f"generated/images/{c['case_id']}.png")

    def test_photos_exist_and_are_credited(self):
        files = {p.name for p in PHOTOS.iterdir()} - {"sources.json"}
        self.assertEqual(files, set(SOURCES))
        for name, credit in SOURCES.items():
            for field in ("title", "author", "source", "license", "license_url"):
                self.assertTrue(credit.get(field), f"{name} {field}")
        for c in of_kind("photo"):
            self.assertTrue((ROOT / c["input"]["image"]).is_file(), c["case_id"])

    def test_file_names_do_not_reveal_the_answer(self):
        for c in of_kind("photo"):
            name = Path(c["input"]["image"]).name.lower()
            for word in ("hazard", "spark", "fire", "wire", "smoke"):
                self.assertNotIn(word, name, c["case_id"])


if __name__ == "__main__":
    unittest.main()
