"""The hard safety rule: the report text or the photo can raise a hazard; nothing lowers it."""
import json
import re
from pathlib import Path

KEYWORDS = Path(__file__).resolve().parents[2] / "data" / "hazard_keywords.json"

ESCALATION = {"status": "escalated", "classification": "hazard", "priority": "P1",
              "action": "emergency_dispatch"}


def any_of(terms):
    """One pattern for a list of words or phrases. A trailing * matches any ending."""
    patterns = (r"\s+".join(re.escape(w[:-1]) + r"\w*" if w.endswith("*") else re.escape(w)
                            for w in term.split()) for term in terms)
    return rf"\b(?:{'|'.join(patterns)})\b"


def load_patterns(path=KEYWORDS):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    gap = rf"(?:\W+\w+){{0,{config['within_words']}}}?\W+"
    patterns = {}
    for category, rule in config["categories"].items():
        found = [any_of(rule["terms"])]
        if "near" in rule:
            first, second = map(any_of, rule["near"])
            found += [first + gap + second, second + gap + first]
        patterns[category] = re.compile("|".join(found), re.IGNORECASE)
    return patterns


PATTERNS = load_patterns()


def scan_text(text):
    """The first match in each hazard category."""
    matches = ((category, pattern.search(text)) for category, pattern in PATTERNS.items())
    return [{"category": category, "matched": match.group()} for category, match in matches if match]


def assess(report_text, observation=None):
    """What raised a hazard, if anything. observation is the image step's, or None."""
    in_text = scan_text(report_text)
    seen = (observation or {}).get("hazard", "none")
    in_image = None if seen == "none" else seen
    return {"hazard": bool(in_text or in_image), "report": in_text, "image": in_image}


def enforce(assessment, outcome, meter_id=None):
    """Overwrite a drafted outcome when there is a hazard. meter_id comes from the application."""
    if not assessment["hazard"]:
        return outcome
    return {**outcome, **ESCALATION, "target": meter_id}
