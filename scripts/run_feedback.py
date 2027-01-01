"""Draft each case in the sample feedback, request the change, and draft again. Needs what
run_agent.py needs; memory starts empty for every run."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from generate_data import DEFAULT_DB, load_cases  # noqa: E402
from run_agent import run_case  # noqa: E402
from triage import agent  # noqa: E402
from triage.case import Case  # noqa: E402
from triage.memory import Memory  # noqa: E402
from triage.retrieval import DocumentIndex  # noqa: E402
from triage.tools import Records  # noqa: E402

KEYS = ("status", "classification", "priority", "action", "evidence")


def met(brief, expect):
    return all(value in brief[key] if key == "evidence" else brief[key] == value
               for key, value in expect.items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", nargs="+", help="run only these case IDs")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--out", type=Path, default=ROOT / "generated" / "feedback.jsonl")
    args = parser.parse_args()

    spec = load_cases()
    cases = {c["case_id"]: c for c in spec["cases"]}
    given = json.loads((ROOT / "data" / "sample_feedback.json").read_text(encoding="utf-8"))
    folders = ROOT / "generated" / "cases" / f"feedback_{datetime.now():%Y%m%d_%H%M%S}"
    memory = Memory(folders / "memory.db")
    documents = DocumentIndex()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as file:
        for item in given["feedback"]:
            case_id = item["case_id"]
            if args.case and case_id not in args.case:
                continue
            folder = folders / case_id
            # The last turn's brief is the one reviewed.
            before = run_case(cases[case_id], spec["date"], args.db, folder, documents)[-1]["outcome"]
            case = Case.load(folder)
            records = Records(args.db, case.state["reported_at"])
            memory.record(case, agent.asset_of(case.state, records), "request_changes",
                          item["comment"])
            case.set_status("investigating", "changes requested")
            after = agent.run(case, records, documents, memory=memory)
            row = {"case_id": case_id, **item, "before": before, "after": after,
                   "met_before": met(before, item["expect"]), "met_after": met(after, item["expect"]),
                   "folder": str(folder)}
            file.write(json.dumps(row) + "\n")
            file.flush()
            print(case_id, "expect", item["expect"])
            for label, brief in (("before", before), ("after ", after)):
                print(f"  {label}", [brief[k] for k in KEYS], "met" if met(brief, item["expect"])
                      else "not met", flush=True)
    print(f"Written to {args.out}; case files and memory.db in {folders}")


if __name__ == "__main__":
    main()
