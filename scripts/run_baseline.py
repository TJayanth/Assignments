"""Run the baseline on the evaluation cases. Needs Ollama, ops.db and the images."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from generate_data import DEFAULT_DB, load_cases  # noqa: E402
from triage import baseline  # noqa: E402
from triage.tools import Records  # noqa: E402
from triage.validation import ANY_ID  # noqa: E402


def meter_for(case):
    """The meter whose records the baseline is given, when there is no account ID.

    A photo's meter ID comes from the case's known truth, which spares the baseline from having
    to read it before the records are chosen.
    """
    if case["input"]["account_id"]:
        return None
    for found in ANY_ID.findall(case["input"]["report_text"]):
        if found.upper().startswith("MTR-"):
            return found.upper()
    return (case["image_truth"] or {}).get("meter_id")


def persistent_failures(case):
    """Sources that stay down. A one-off timeout would succeed on retry, so it is not applied."""
    failures = (case["scenario"] or {}).get("tool_failures", [])
    return {f["tool"] for f in failures if f["times"] > 1}


def run_case(case, date, db_path, chat=None):
    given = case["input"]
    reported_at = f"{date}T{given['reported_at']}"
    records = baseline.gather_records(Records(db_path, reported_at), meter_for(case),
                                      given["account_id"], persistent_failures(case))
    image = ROOT / given["image"] if given["image"] else None
    messages = baseline.build_messages(given["report_text"], given["account_id"], reported_at,
                                       records, image)
    result = baseline.run(messages, **({"chat": chat} if chat else {}))
    return {"case_id": case["case_id"], "model": baseline.MODEL, **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--case", nargs="+", help="run only these case IDs")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    spec = load_cases()
    cases = [c for c in spec["cases"]
             if (c["case_id"] in args.case if args.case else c["split"] == args.split)]
    out = args.out or ROOT / "generated" / f"baseline_{args.split}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as file:
        for case in cases:
            row = run_case(case, spec["date"], args.db)
            file.write(json.dumps(row) + "\n")
            file.flush()
            answer = row["answer"] or {}
            summary = [answer.get(k) for k in ("status", "classification", "priority",
                                               "action", "target")]
            print(row["case_id"], summary if row["answer"] else row["error"],
                  f"{row['seconds']:.0f}s", f"{row['prompt_tokens']}+{row['output_tokens']}",
                  flush=True)
    print(f"Written to {out}")


if __name__ == "__main__":
    main()
