import json
import re
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from fetch_documents import SOURCES, fetch, sha256  # noqa: E402
from generate_data import load_cases  # noqa: E402

CASES = load_cases()["cases"]
PROCEDURES = {p.name: p.read_text(encoding="utf-8")
              for p in (ROOT / "data" / "documents" / "procedures").glob("*.md")}
SECTIONS = Counter(s for text in PROCEDURES.values()
                   for s in re.findall(r"^## \[([^\]]+)\]", text, re.M))


class ProcedureTest(unittest.TestCase):
    def test_every_cited_section_exists_once(self):
        cited = {item[4:] for c in CASES for item in c["expected"]["required_evidence"]
                 if item.startswith("doc:")}
        self.assertLessEqual(cited, set(SECTIONS))
        self.assertEqual([s for s, n in SECTIONS.items() if n > 1], [])

    def test_undocumented_codes_stay_undocumented(self):
        for name, text in PROCEDURES.items():
            for code in ("E-19", "E-23"):
                self.assertNotIn(code, text, name)

    def test_procedures_are_labelled_synthetic(self):
        for name, text in PROCEDURES.items():
            self.assertIn("Synthetic procedure", text, name)


class SourceTest(unittest.TestCase):
    def test_manifest_is_complete(self):
        for source in json.loads(SOURCES.read_text(encoding="utf-8")):
            for field in ("id", "title", "publisher", "year", "url", "sha256", "pages"):
                self.assertTrue(source.get(field), f"{source.get('id')} {field}")
            self.assertRegex(source["sha256"], "^[0-9a-f]{64}$")
            self.assertTrue(source["url"].startswith("https://"))

    def test_fetch_keeps_only_a_file_with_the_recorded_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            original = Path(tmp) / "original.pdf"
            original.write_bytes(b"document")
            source = {"id": "doc", "url": original.as_uri(), "sha256": sha256(b"document")}
            out = Path(tmp) / "out"
            self.assertEqual(fetch(source, out).read_bytes(), b"document")

            with self.assertRaises(ValueError):
                fetch({**source, "id": "changed", "sha256": sha256(b"other")}, out)
            self.assertFalse((out / "changed.pdf").exists())


if __name__ == "__main__":
    unittest.main()
