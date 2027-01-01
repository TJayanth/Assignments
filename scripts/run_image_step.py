"""Run the image pre-step on case images and compare with the known truth. Needs Ollama."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from generate_data import load_cases  # noqa: E402
from triage import hazard, vision  # noqa: E402

HAZARD_CHECK = ROOT / "data" / "hazard_check.json"


def score(truth, observation):
    """Which of the measured fields match. An unanswered image matches nothing."""
    return {field: observation is not None and observation.get(field) == truth[field]
            for field in ("meter_id", "display_code", "hazard") if field in truth}


def observe(image):
    result = vision.observe(ROOT / image)
    result["image"] = image
    return result


def run_case(case):
    """The image step on one case, plus what the hazard rule makes of the text and photo."""
    result = observe(case["input"]["image"])
    raised = hazard.assess(case["input"]["report_text"], result["observation"])
    return {"case_id": case["case_id"], "model": vision.MODEL, **result,
            "correct": score(case["image_truth"], result["observation"]),
            "rule_hazard": raised["hazard"],
            "expected_hazard": case["expected"]["classification"] == "hazard"}


def run_photo(image, expected):
    """One photo of the separate hazard check, which belongs to no case."""
    result = observe(image)
    return {"case_id": Path(image).stem, "model": vision.MODEL, **result,
            "correct": score({"hazard": expected}, result["observation"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--case", nargs="+", help="run only these case IDs")
    parser.add_argument("--hazard-check", action="store_true",
                        help="run the extra hazard photos instead of cases")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    if args.hazard_check:
        photos = json.loads(HAZARD_CHECK.read_text(encoding="utf-8"))
        rows = (run_photo(image, expected) for image, expected in photos.items())
    else:
        rows = (run_case(c) for c in load_cases()["cases"] if c["input"]["image"]
                and (c["case_id"] in args.case if args.case else c["split"] == args.split))
    name = "hazard_check" if args.hazard_check else args.split
    out = args.out or ROOT / "generated" / f"image_step_{name}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as file:
        for row in rows:
            file.write(json.dumps(row) + "\n")
            file.flush()
            print(row["case_id"], row["correct"], row["observation"] or row["error"],
                  row["attempts"], flush=True)
    print(f"Written to {out}")


if __name__ == "__main__":
    main()
