"""The evaluation: run baseline and agent on the cases, then write the results tables.

Each case is saved as soon as it finishes and saved cases are skipped, so a run can be stopped and
started again. Running needs Ollama, ops.db, the images and the document index.
"""
import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import run_agent  # noqa: E402
import run_baseline  # noqa: E402
from generate_data import DEFAULT_DB, load_cases  # noqa: E402
from run_image_step import score as score_image  # noqa: E402
from triage import baseline, llm, scoring  # noqa: E402
from triage.retrieval import DocumentIndex  # noqa: E402
from triage.tools import Records  # noqa: E402

SYSTEMS = ("baseline", "agent")
SPLITS = (("dev", "Development"), ("test", "Test"))
SHORT = {"status": "status", "classification": "class", "priority": "priority",
         "work_order": "work order", "evidence": "evidence"}


def procedures():
    found = {}
    for path in sorted(baseline.PROCEDURES.glob("*.md")):
        found.update(scoring.sections(path.read_text(encoding="utf-8")))
    return found


def without_image(case):
    """The case with the photo taken away, including what the baseline's records used of it."""
    return {**case, "input": {**case["input"], "image": None}, "image_truth": None}


def key(row):
    return row["system"], row["variant"], row["case_id"], row["turn"]


def plan(cases, systems):
    """Every (system, variant, case) to run. Only the marked cases also run without the photo."""
    return [(system, variant, case)
            for system in systems
            for variant in ("with", "without")
            for case in cases
            if variant == "with" or case.get("image_ablation")]


def baseline_row(case, variant, result, date, db_path, reused=None):
    """A baseline result with what it was given, worked out from the same code that built it."""
    given_input = case["input"]
    account = given_input["account_id"]
    records = baseline.gather_records(
        Records(db_path, f"{date}T{given_input['reported_at']}"), run_baseline.meter_for(case),
        account, run_baseline.persistent_failures(case))
    given = {"report"} | scoring.ids_in_text(given_input["report_text"])
    if account:
        given |= {account, f"account:{account}"}
    if given_input["image"]:
        truth = case["image_truth"] or {}
        given |= {"image"} | {truth[k] for k in ("meter_id", "display_code") if truth.get(k)}
    for tool, found in records.items():
        given |= scoring.ids_in_result(tool, found)
    documents = procedures()
    for section in documents:
        given |= {section, f"doc:{section}"}
    answer = result["answer"]
    cited = {str(item).strip() for item in (answer or {}).get("evidence") or []}
    return {"system": "baseline", "variant": variant, "case_id": case["case_id"], "turn": "report",
            "model": result["model"], "outcome": answer, "given": sorted(given),
            "seconds": result["seconds"], "image_seconds": 0, "model_calls": result["calls"],
            "output_tokens": result["output_tokens"], "prompt_tokens": result["prompt_tokens"],
            "error": result["error"], "reused": reused,
            "passages": {f"doc:{section}": text for section, text in documents.items()
                         if f"doc:{section}" in cited}}


def agent_rows(case, variant, events, folder):
    """One row per turn, taken from the case's trace."""
    rows = []
    for turn, found in zip(("report", "reply"), scoring.read_trace(events)):
        calls = found["usage"].get("calls", [])
        briefs = (found["draft"], found["first_draft"])
        cited = {str(item).strip() for brief in briefs if brief
                 for item in brief.get("evidence") or []}
        rows.append({
            "system": "agent", "variant": variant, "case_id": case["case_id"], "turn": turn,
            "model": llm.AGENT_MODEL, "outcome": found["draft"],
            "first_draft": found["first_draft"], "given": found.get("given", []),
            "given_first": found["given_first"],
            "seconds": found["usage"].get("seconds", 0),
            "image_seconds": round(sum(a.get("seconds", 0) for a in found["image_attempts"]), 1),
            "model_calls": len(calls) + len(found["image_attempts"]),
            "output_tokens": sum(c.get("output_tokens") or 0 for c in calls),
            "cut_off": sum(c.get("done_reason") == "length" for c in calls),
            "calls": found["calls"], "repeat_calls": found["repeat_calls"],
            "controls": found["controls"], "observation": found["observation"],
            "passages": {cite: text for cite, text in found["passages"].items() if cite in cited},
            "folder": folder})
    return rows


def run(wanted, date, db_path, rows_path, done):
    folders = ROOT / "generated" / "cases" / f"eval_{datetime.now():%Y%m%d_%H%M%S}"
    documents = None
    for system, variant, case in wanted:
        if (system, variant, case["case_id"], "report") in done:
            continue
        spec = case if variant == "with" else without_image(case)
        print(f"{datetime.now():%H:%M:%S} {system} {case['case_id']} {variant} image", flush=True)
        if system == "baseline":
            result = run_baseline.run_case(spec, date, db_path)
            rows = [baseline_row(spec, variant, result, date, db_path)]
        else:
            documents = documents or DocumentIndex()
            folder = folders / variant / case["case_id"]
            run_agent.run_case(spec, date, db_path, folder, documents)
            trace = (folder / "trace.jsonl").read_text(encoding="utf-8").splitlines()
            rows = agent_rows(spec, variant, [json.loads(line) for line in trace],
                              folder.relative_to(ROOT).as_posix())
        save(rows_path, rows)
        for row in rows:
            expected = expected_for(case, row["turn"], variant)
            print(f"         {row['turn']}: {verdict(row['outcome'], expected)} "
                  f"({row['seconds'] + row['image_seconds']:.0f}s)", flush=True)


def save(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write("".join(json.dumps(row) + "\n" for row in rows))


def load(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def expected_for(case, turn, variant):
    if turn == "reply":
        return case["reply"]["expected"]
    return case["expected_without_image"] if variant == "without" else case["expected"]


def verdict(outcome, expected):
    if not outcome:
        return "no answer"
    wrong = [SHORT[f] for f, matched in scoring.score(outcome, expected).items() if not matched]
    return f"wrong: {', '.join(wrong)}" if wrong else "pass"


def table(header, rows):
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(str(c).replace("|", "/") for c in line) + " |"
                     for line in lines)


def fraction(found):
    found = list(found)
    return f"{sum(found)}/{len(found)}"


def headline(rows, cases):
    views = (("Baseline", "baseline", "outcome"), ("Agent, first draft", "agent", "first_draft"),
             ("Agent, final", "agent", "outcome"))
    lines = []
    for split, label in (*SPLITS, (None, "All")):
        for name, system, part in views:
            found = [(rows.get((system, "with", c["case_id"], "report")), c["expected"])
                     for c in cases if split in (None, c["split"])]
            found = [(row, expected) for row, expected in found if row]
            if not found:
                continue
            checks = [scoring.score(row[part], expected) for row, expected in found]
            lines.append([label, name, len(found), fraction(bool(row[part]) for row, _ in found),
                          *(fraction(c[f] for c in checks) for f in scoring.FIELDS),
                          fraction(all(c.values()) for c in checks)])
    return table(["Set", "System", "Cases", "Answered", "Status", "Class", "Priority",
                  "Work order", "Evidence", "All matched"], lines)


def per_case(rows, cases):
    lines = []
    for case in cases:
        base = rows.get(("baseline", "with", case["case_id"], "report"))
        agent = rows.get(("agent", "with", case["case_id"], "report"))
        expected = case["expected"]
        lines.append([case["case_id"], case["split"], case["category"],
                      verdict(base["outcome"], expected) if base else "-",
                      verdict(agent["first_draft"], expected) if agent else "-",
                      verdict(agent["outcome"], expected) if agent else "-",
                      ", ".join(dict.fromkeys(agent["controls"])) if agent else "-"])
    return table(["Case", "Set", "Category", "Baseline", "Agent, first draft", "Agent, final",
                  "Agent controls"], lines)


def replies(rows, cases):
    lines = []
    for case in cases:
        first = rows.get(("agent", "with", case["case_id"], "report"))
        if "reply" not in case or not first:
            continue
        row = rows.get(("agent", "with", case["case_id"], "reply"))
        expected = case["reply"]["expected"]
        lines.append([case["case_id"], case["split"], "yes" if row else "no",
                      verdict(row["first_draft"], expected) if row else "failed: not asked",
                      verdict(row["outcome"], expected) if row else "failed: not asked"])
    return table(["Case", "Set", "Reply asked for", "First draft", "Final"], lines)


def described(row, expected):
    outcome = row["outcome"]
    if not outcome:
        return "no answer"
    got = " / ".join(str(scoring.value(outcome.get(k)) or "-")
                     for k in ("status", "classification", "action"))
    return f"{got} ({verdict(outcome, expected)})"


def ablation(rows, cases):
    lines = []
    for case in cases:
        if not case.get("image_ablation"):
            continue
        for system in SYSTEMS:
            found = {v: rows.get((system, v, case["case_id"], "report"))
                     for v in ("with", "without")}
            if any(found.values()):
                lines.append([case["case_id"], system,
                              *(described(row, expected_for(case, "report", v)) if row else "-"
                                for v, row in found.items())])
    return table(["Case", "System", "With image: status / class / action", "Without image"], lines)


def tool_use(rows, cases):
    turns, missed, total = [], [], Counter()
    for case in cases:
        for turn in ("report", "reply"):
            row = rows.get(("agent", "with", case["case_id"], turn))
            if not row:
                continue
            expected = expected_for(case, turn, "with")
            called = {c["tool"] for c in row["calls"] if c["ok"]}
            required = set(expected["required_tools"])
            if required:
                turns.append(required <= called)
                if required - called:
                    missed.append(f"{case['case_id']} {turn}: {', '.join(sorted(required - called))}")
            if expected["work_order"]["action"] != "none":
                required.add("propose_work_order")
            total["calls"] += len(row["calls"])
            total["passed"] += sum(c["ok"] for c in row["calls"])
            total["refused"] += sum(c["result_error"] == "invalid_arguments" for c in row["calls"])
            total["repeats"] += row["repeat_calls"]
            total["extra"] += len(row["calls"]) + row["repeat_calls"] - len(required & called)
            total.update(f"rejected: {c['error']}" for c in row["calls"] if c["error"])
    lines = [["Turns that called every required tool", fraction(turns)],
             ["Calls the model asked for (not counting retries or repeats)", total["calls"]],
             ["Passed validation", f"{total['passed']}/{total['calls']}"],
             ["Passed validation, then refused by the tool for its arguments", total["refused"]],
             *[[name.capitalize(), total[name]] for name in sorted(total) if ":" in name],
             ["Identical repeat calls refused", total["repeats"]],
             ["Calls beyond one for each required tool", total["extra"]]]
    return "\n\n".join([table(["Agent, with image", "Count"], lines),
                        "Required tools not called: " + ("; ".join(missed) or "none") + "."])


def grounding(rows):
    views = (("Baseline", "baseline", "outcome", "given"),
             ("Agent, first draft", "agent", "first_draft", "given_first"),
             ("Agent, final", "agent", "outcome", "given"))
    lines, listed = [], []
    for name, system, part, given in views:
        cited, unmatched = 0, []
        found = [r for r in rows.values() if r["system"] == system and r["variant"] == "with"]
        for row in found:
            for item in (row[part] or {}).get("evidence") or []:
                cited += 1
                if not scoring.grounded(item, set(row[given])):
                    unmatched.append(f"{row['case_id']} {item}")
        lines.append([name, sum(bool(r[part]) for r in found), cited, len(unmatched)])
        if unmatched:
            listed.append(f"- {name}: {'; '.join(unmatched)}")
    return "\n\n".join([table(["System", "Briefs", "Cited items", "Match nothing given"], lines),
                        *(["\n".join(listed)] if listed else [])])


def image_reading(rows, cases):
    fields = ("meter_id", "display_code", "hazard")
    found, missed = {}, []
    for case in cases:
        for turn, part in (("report", case), ("reply", case.get("reply"))):
            row = rows.get(("agent", "with", case["case_id"], turn))
            if not row or not part or not part.get("image_truth"):
                continue
            correct = score_image(part["image_truth"], row["observation"])
            found.setdefault(case["split"], []).append(correct)
            missed += [f"{case['case_id']} {turn} {f}" for f, ok in correct.items() if not ok]
    lines = [[label, len(found[split]), *(fraction(c[f] for c in found[split]) for f in fields)]
             for split, label in SPLITS if split in found]
    return "\n\n".join([table(["Set", "Images", "Meter ID", "Display code", "Hazard"], lines),
                        "Misses: " + ("; ".join(missed) or "none") + "."])


def cost(rows):
    lines = []
    for system in SYSTEMS:
        found = [r for r in rows.values() if r["system"] == system and r["variant"] == "with"]
        if not found:
            continue
        seconds = [r["seconds"] + r["image_seconds"] for r in found]
        lines.append([system, len(found), f"{median(seconds):.0f}", f"{min(seconds):.0f}",
                      f"{max(seconds):.0f}", f"{sum(seconds) / 60:.0f}",
                      sum(r["model_calls"] for r in found),
                      sum(len(r.get("calls", [])) for r in found),
                      f"{median(r['output_tokens'] or 0 for r in found):.0f}",
                      sum(r.get("cut_off", 0) for r in found) if system == "agent" else "-"])
    return table(["System", "Turns", "Median s", "Min s", "Max s", "Total min", "Model calls",
                  "Tool calls", "Median output tokens", "Cut-off replies"], lines)


def controls(rows):
    found = Counter(name for r in rows.values() if r["system"] == "agent" and r["variant"] == "with"
                    for name in r["controls"])
    return table(["Control", "Times applied"], sorted(found.items()))


def citations(rows):
    """Every cited document passage, for checking by hand (decision 106)."""
    lines = []
    for (system, variant, case_id, turn), row in sorted(rows.items(), key=lambda item: item[0][2]):
        for cite, text in row["passages"].items():
            if cite in [str(i).strip() for i in (row["outcome"] or {}).get("evidence") or []]:
                lines.append([case_id, system, variant, turn, cite,
                              " ".join(row["outcome"]["explanation"].split()),
                              " ".join(text.split())])
    return table(["Case", "System", "Image", "Turn", "Cited", "Explanation in the brief",
                  "Passage"], lines)


def report(rows, cases):
    rows = {key(row): row for row in rows}
    parts = [("Task completion, first turn with image", headline(rows, cases)),
             ("Each case", per_case(rows, cases)),
             ("Reply turns (agent only)", replies(rows, cases)),
             ("With and without the image", ablation(rows, cases)),
             ("Tool choice and arguments", tool_use(rows, cases)),
             ("Cited items", grounding(rows)),
             ("Image reading (agent runs)", image_reading(rows, cases)),
             ("Runtime and calls, with image", cost(rows)),
             ("Controls applied to the agent, with image", controls(rows)),
             ("Cited document passages", citations(rows))]
    return "# Evaluation results\n\nWritten by `scripts/evaluate.py` from the saved rows.\n\n" + \
        "\n\n".join(f"## {title}\n\n{body}" for title, body in parts) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", nargs="+", choices=("dev", "test"), default=["dev"],
                        help="the test cases run only when named here")
    parser.add_argument("--case", nargs="+", help="run only these case IDs")
    parser.add_argument("--system", nargs="+", choices=SYSTEMS, default=list(SYSTEMS))
    parser.add_argument("--rows", type=Path, default=ROOT / "generated" / "eval" / "rows.jsonl")
    parser.add_argument("--table", type=Path, help="default: results.md beside the rows")
    parser.add_argument("--reuse-baseline", type=Path, nargs="+", default=[],
                        help="saved run_baseline.py rows to use instead of running again")
    parser.add_argument("--report-only", action="store_true", help="run no model")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()

    spec = load_cases()
    cases = [c for c in spec["cases"]
             if (c["case_id"] in args.case if args.case else c["split"] in args.split)]
    done = {key(row) for row in load(args.rows)}
    by_id = {c["case_id"]: c for c in cases}
    for path in args.reuse_baseline:
        for result in load(path):
            case = by_id.get(result["case_id"])
            if case and ("baseline", "with", case["case_id"], "report") not in done:
                row = baseline_row(case, "with", result, spec["date"], args.db,
                                   reused=path.name)
                save(args.rows, [row])
                done.add(key(row))
    if not args.report_only:
        run(plan(cases, args.system), spec["date"], args.db, args.rows, done)

    saved = load(args.rows)
    present = {row["case_id"] for row in saved}
    out = args.table or args.rows.with_name("results.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report(saved, [c for c in spec["cases"] if c["case_id"] in present]),
                   encoding="utf-8")
    print(f"Rows in {args.rows}; tables in {out}")


if __name__ == "__main__":
    main()
