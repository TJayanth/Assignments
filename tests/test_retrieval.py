import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from build_index import build, procedure_passages, split_text  # noqa: E402
from triage.config import SETTINGS  # noqa: E402
from triage.retrieval import DEFAULT_INDEX, DocumentIndex  # noqa: E402

SECTIONS = {"E-04", "E-07", "E-12", "planned_outage", "restoration_check", "hazard_response"}


def fake_embed(texts):
    return [[1.0, 0.0] for _ in texts]


def ollama_is_running():
    try:
        urllib.request.urlopen(SETTINGS["ollama_url"] + "/api/version", timeout=2).close()
        return True
    except OSError:
        return False


class SplitTest(unittest.TestCase):
    def test_passages_are_bounded_overlap_and_keep_whole_words(self):
        words = [f"word{i}" for i in range(500)]
        parts = split_text(" ".join(words), size=200, overlap=40)
        self.assertTrue(all(len(p) <= 200 for p in parts))
        self.assertEqual({w for p in parts for w in p.split()}, set(words))
        for before, after in zip(parts, parts[1:]):
            self.assertIn(after.split()[0], before.split())

    def test_each_procedure_section_is_one_passage(self):
        self.assertEqual({p["section"] for p in procedure_passages()}, SECTIONS)


class ProcedureIndexTest(unittest.TestCase):
    """Behaviour that does not depend on the embedding model."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.path = Path(cls.tmp.name) / "chroma"
        build(list(procedure_passages()), cls.path, fake_embed)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def search(self, query, embedder=fake_embed):
        return DocumentIndex(self.path, embedder).retrieve_documents(query)

    def test_a_code_returns_only_its_own_section(self):
        for query in ("E-04", "what does e07 mean", "meter shows E 12"):
            passages = self.search(query)["passages"]
            self.assertEqual(len(passages), 1, query)
            self.assertRegex(passages[0]["cite"], r"^doc:E-\d\d$")

    def test_an_undocumented_code_is_no_match(self):
        for query in ("E-19", "what does E-23 mean after restoration"):
            result = self.search(query)
            self.assertEqual((result["ok"], result["passages"]), (True, []), query)
            self.assertIn("Do not cite", result["message"])

    def test_missing_index_is_unavailable_and_not_created(self):
        path = Path(self.tmp.name) / "none"
        result = DocumentIndex(path, fake_embed).retrieve_documents("planned outage")
        self.assertEqual(result["error"], "unavailable")
        self.assertFalse(path.exists())

    def test_embedding_failure_is_unavailable(self):
        def down(texts):
            raise OSError("connection refused")

        self.assertEqual(self.search("planned outage", down)["error"], "unavailable")


@unittest.skipUnless(DEFAULT_INDEX.is_dir() and ollama_is_running(),
                     "needs Ollama and the index from scripts/build_index.py")
class SearchTest(unittest.TestCase):
    """Regression checks on the real index. These questions were used to choose the settings."""

    def cites(self, query):
        result = DocumentIndex().retrieve_documents(query)
        self.assertTrue(result["ok"], result)
        return [p["cite"] for p in result["passages"]]

    def test_expected_public_pages_are_returned(self):
        doe, cea = "doc:doe_ami_2016:p", "doc:cea_safety_2023:p"
        expected = {
            "meter sends a last gasp alert when power is lost": {doe + "25"},
            "how do utilities verify power restoration and find nested outages":
                {doe + p for p in ("25", "26", "66")},
            "supplier must give notice before discontinuing supply for maintenance": {cea + "15"},
        }
        for query, pages in expected.items():
            self.assertTrue(pages & set(self.cites(query)), query)

    def test_procedures_are_found_by_topic(self):
        expected = {"fallen power line sparking, what should be done": "doc:hazard_response",
                    "planned maintenance outage affecting a customer": "doc:planned_outage",
                    "record says restored but the meter is still off": "doc:restoration_check"}
        for query, cite in expected.items():
            self.assertIn(cite, self.cites(query), query)

    def test_unrelated_questions_match_nothing(self):
        for query in ("chocolate cake recipe", "wifi router blinking red light",
                      "how to apply for a passport", "solar panel subsidy application"):
            self.assertEqual(self.cites(query), [], query)


if __name__ == "__main__":
    unittest.main()
