"""The Ollama server and model names, from config.toml. Everything else is fixed in code."""
import tomllib
from pathlib import Path

PATH = Path(__file__).resolve().parents[2] / "config.toml"
DEFAULTS = {"ollama_url": "http://localhost:11434", "agent_model": "qwen3:4b",
            "image_model": "qwen3-vl:4b", "embed_model": "nomic-embed-text"}


def load(path=PATH):
    """The defaults, replaced by what the file sets. A misspelt name or an empty value is an error."""
    path = Path(path)
    given = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    for name, value in given.items():
        if name not in DEFAULTS:
            raise ValueError(f"{path}: unknown setting {name!r}")
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{path}: {name} must be non-empty text")
    settings = {**DEFAULTS, **given}
    settings["ollama_url"] = settings["ollama_url"].rstrip("/")
    return settings


SETTINGS = load()
