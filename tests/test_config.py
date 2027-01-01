import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from triage import config  # noqa: E402


class ConfigTest(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            path.write_text(text, encoding="utf-8")
            return config.load(path)

    def test_the_shipped_file_holds_the_evaluated_values(self):
        shipped = tomllib.loads(config.PATH.read_text(encoding="utf-8"))
        self.assertEqual(shipped, config.DEFAULTS)

    def test_the_file_replaces_only_what_it_sets(self):
        settings = self.load('ollama_url = "http://10.0.0.5:11434/"\n')
        self.assertEqual(settings["ollama_url"], "http://10.0.0.5:11434")
        self.assertEqual(settings["agent_model"], config.DEFAULTS["agent_model"])

    def test_without_a_file_the_defaults_apply(self):
        self.assertEqual(config.load(Path("no_such_config.toml")), config.DEFAULTS)

    def test_a_misspelt_name_or_a_bad_value_is_refused(self):
        for text in ('agent_modle = "x"\n', "agent_model = 4\n", 'embed_model = " "\n'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.load(text)


if __name__ == "__main__":
    unittest.main()
