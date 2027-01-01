"""Run the agent on evaluation cases. Needs Ollama, ops.db, the images and the document index."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from generate_data import DEFAULT_DB, load_cases  # noqa: E402
from triage import agent, llm  # noqa: E402
from triage.case import Case  # noqa: E402
from triage.intake import intake  # noqa: E402
from triage.retrieval import DocumentIndex  # noqa: E402
from triage.tools import Records, failure  # noqa: E402

MESSAGES = {"timeout": "the source timed out", "error": "the source returned an error"}


class FailingRecords:
    """Records with the failures a case's scenario asks for (decision 43)."""

    def __init__(self, records, failures):
        self.records = records
        self.left = {f["tool"]: f["times"] for f in failures}
        self.messages = {f["tool"]: MESSAGES[f["mode"]] for f in failures}

    def __getattr__(self, name):
        def call(*args, **kwargs):
            if self.left.get(name):
                self.left[name] -= 1
                return failure("unavailable", self.messages[name])
            return getattr(self.records, name)(*args, **kwargs)
        return call


def run_case(spec, date, db_path, folder, documents, generate=llm.generate, observe=None):
    """One row per turn: the report, then the customer's reply if the agent asked for one."""
    given = spec["input"]
    reported_at = f"{date}T{given['reported_at']}"
    records = FailingRecords(Records(db_path, reported_at),
                             (spec["scenario"] or {}).get("tool_failures", []))
    options = {"observe": observe} if observe else {}

    def receive(part):
        image = ROOT / part["image"] if part.get("image") else None
        return intake(part.get("report_text", part.get("text")), reported_at,
                      given["account_id"], image, **options)

    case = Case.create(folder, spec["case_id"], receive(given))
    turns = [("report", spec["expected"])]
    if "reply" in spec:
        turns.append(("reply", spec["reply"]["expected"]))
    rows = []
    for turn, expected in turns:
        if turn == "reply":
            if case.state["status"] != "awaiting_clarification":
                break
            case.reply(receive(spec["reply"]))
        outcome = agent.run(case, records, documents, generate)
        rows.append({
            "case_id": spec["case_id"], "turn": turn, "model": llm.AGENT_MODEL,
            "outcome": outcome, "expected": expected,
            "tool_calls": [{"tool": c["tool"], "arguments": c["arguments"], "ok": c["result"]["ok"],
                            "error": c["result"].get("error")} for c in case.state["tool_calls"]],
            "folder": str(folder)})
    return rows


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
    out = args.out or ROOT / "generated" / f"agent_{args.split}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    folders = ROOT / "generated" / "cases" / f"run_{datetime.now():%Y%m%d_%H%M%S}"
    documents = DocumentIndex()
    keys = ("status", "classification", "priority", "action", "target")
    with out.open("w", encoding="utf-8") as file:
        for case in cases:
            for row in run_case(case, spec["date"], args.db, folders / case["case_id"], documents):
                file.write(json.dumps(row) + "\n")
                file.flush()
                outcome, expected = row["outcome"], row["expected"]
                wanted = {**expected, **expected["work_order"]}
                print(row["case_id"], row["turn"])
                print("  got     ", [outcome[k] for k in keys], outcome["evidence"])
                print("  expected", [wanted[k] for k in keys], expected["required_evidence"])
                print("  tools   ", [c["tool"] + ("" if c["ok"] else f"({c['error']})")
                                     for c in row["tool_calls"]], flush=True)
                if outcome["gaps"]:
                    print("  gaps    ", outcome["gaps"])
    print(f"Written to {out}; case files in {folders}")


if __name__ == "__main__":
    main()
