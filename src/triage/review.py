"""The review flow: open a case, investigate it and act on the brief. No UI here.

Decisions 91 to 95 say what each reviewer action does. Every work order is simulated.
"""
import json
import shutil
from datetime import datetime
from pathlib import Path

from PIL import Image

from triage import agent, llm, vision
from triage.case import Case
from triage.intake import check_image, check_report, intake
from triage.memory import DECISIONS
from triage.tools import Records

REVIEWABLE = ("awaiting_review", "escalated")


def allowed(case):
    """The decisions a reviewer can take on the case as it stands."""
    brief = case.state["draft"]
    if case.state["status"] not in REVIEWABLE or brief is None:
        return ()
    # A stopped investigation has no classification and was never checked, so it is not approved.
    return tuple(d for d in DECISIONS if d != "approve" or brief["classification"])


def events(folder):
    """The case's trace, oldest first."""
    lines = (Path(folder) / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def evidence(case):
    """What the brief cites, each with its trace line and what that line held."""
    brief = case.state["draft"]
    links = brief["evidence_links"] if brief else {}
    return [{"id": item, "trace_line": seq, **_held(case.state, item, seq)}
            for item, seq in links.items()]


def _held(state, item, seq):
    for given in state["inputs"]:
        if item == "report" and given["trace_seq"] == seq:
            return {"source": "report", "detail": {"text": given["report_text"]}}
        if item == "image" and given.get("observation_seq") == seq:
            return {"source": "photo reading", "detail": given["observation"]}
    call = next(c for c in state["tool_calls"] if c["trace_seq"] == seq)
    result = call["result"]
    for rows, key in (("outages", "outage_id"), ("work_orders", "work_order_id"),
                      ("passages", "cite")):
        for row in result.get(rows, []):
            if row[key] == item:
                return {"source": call["tool"], "detail": row}
    return {"source": call["tool"], "detail": {k: v for k, v in result.items() if k != "ok"}}


class Desk:
    """Everything a reviewer's screen can do, on cases kept under one folder."""

    def __init__(self, db_path, folder, memory, documents, generate=llm.generate,
                 observe=vision.observe):
        self.db_path, self.folder = Path(db_path), Path(folder)
        self.memory, self.documents = memory, documents
        self.generate, self.observe = generate, observe

    def records(self, case):
        return Records(self.db_path, case.state["reported_at"])

    def open(self, report_text, reported_at, account_id=None, image=None):
        """A new case from a report. Raises IntakeError before anything is written."""
        case_id = f"R{datetime.now():%Y%m%d-%H%M%S-%f}"
        folder = self.folder / case_id
        received = self._receive(folder, 1, report_text, reported_at, account_id, image)
        return Case.create(folder, case_id, received)

    def reply(self, case, report_text, image=None):
        """The customer's answer to the brief's question."""
        if case.state["status"] != "awaiting_clarification":
            raise ValueError(f"no reply is awaited: the case is {case.state['status']}")
        number = len(case.state["inputs"]) + 1
        case.reply(self._receive(case.folder, number, report_text, case.state["reported_at"],
                                 None, image))

    def _receive(self, folder, number, report_text, reported_at, account_id, image):
        check_report(report_text, account_id, reported_at)
        if image:
            check_image(image)
            # The case keeps its own copy: an upload is temporary, and its name may be personal.
            folder.mkdir(parents=True, exist_ok=True)
            with Image.open(image) as opened:
                suffix = opened.format.lower()
            image = shutil.copyfile(image, folder / f"photo_{number}.{suffix}")
        return intake(report_text, reported_at, account_id, image, self.observe)

    def investigate(self, case):
        return agent.run(case, self.records(case), self.documents, self.generate, self.memory)

    def decide(self, case, decision, comment=""):
        """Record a reviewer's decision and apply it. After request_changes, call investigate."""
        if decision not in allowed(case):
            raise ValueError(f"{decision} is not possible on this case ({case.state['status']})")
        asset = agent.asset_of(case.state, self.records(case))
        self.memory.record(case, asset, decision, comment)
        proposal = case.state["proposal"]
        if decision == "approve":
            if proposal:
                case.control("simulated_execution", proposal=proposal)
                case.state["proposal"] = {**proposal, "status": "executed_simulated"}
            case.set_status("closed", "approved by the reviewer")
        elif decision == "reject":
            if proposal:
                case.state["proposal"] = None
                case.control("proposal_withdrawn", proposal=proposal)
            case.set_status("closed", "rejected by the reviewer")
        elif decision == "request_changes":
            case.set_status("investigating", "changes requested")
        elif case.state["status"] != "escalated":
            case.set_status("escalated", "escalated by the reviewer")
