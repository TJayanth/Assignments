"""The state of one case (state.json) and its append-only trace (trace.jsonl)."""
import json
from datetime import datetime
from pathlib import Path

from triage.validation import RECORD_LOOKUPS, Validator

EVENTS = ("input_received", "vlm_observation", "model_requested_tool", "validation_result",
          "tool_executed", "control_triggered", "status_change", "draft_produced",
          "review_decision")
NEXT_STATUS = {
    "intake": ("investigating",),
    "investigating": ("awaiting_clarification", "awaiting_review", "escalated"),
    "awaiting_clarification": ("investigating",),
    "awaiting_review": ("investigating", "escalated", "closed"),
    "escalated": ("investigating", "closed"),
    "closed": (),
}


class Case:
    def __init__(self, folder, state):
        self.folder = Path(folder)
        self.state = state

    @classmethod
    def create(cls, folder, case_id, received):
        """Start a case from the result of intake.intake."""
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        if (folder / "trace.jsonl").exists():
            raise FileExistsError(f"{folder} already holds a case")
        case = cls(folder, {
            "case_id": case_id, "status": "intake", "account_id": received["account_id"],
            "reported_at": received["reported_at"], "inputs": [],
            "hazard": {"hazard": False, "report": [], "image": None},
            "tool_calls": [], "conflicts": [], "gaps": [], "proposal": None, "draft": None,
            "events": 0})
        case._receive(received)
        return case

    @classmethod
    def load(cls, folder):
        state = json.loads((Path(folder) / "state.json").read_text(encoding="utf-8"))
        return cls(folder, state)

    def save(self):
        text = json.dumps(self.state, indent=2, ensure_ascii=False)
        (self.folder / "state.json").write_text(text, encoding="utf-8")

    def log(self, event, **data):
        """Append one event, save the state, and return the event's number in the trace."""
        if event not in EVENTS:
            raise ValueError(f"unknown trace event {event}")
        self.state["events"] += 1
        line = {"seq": self.state["events"],
                "time": datetime.now().isoformat(timespec="milliseconds"),
                "case_id": self.state["case_id"], "event": event, **data}
        with open(self.folder / "trace.jsonl", "a", encoding="utf-8") as trace:
            trace.write(json.dumps(line, ensure_ascii=False) + "\n")
        self.save()
        return line["seq"]

    def _receive(self, received):
        """Record the report or a customer reply."""
        given = {k: received[k] for k in ("report_text", "masked_items", "image",
                                          "observation", "image_error")}
        self.state["inputs"].append(given)
        self.state["account_id"] = received["account_id"] or self.state["account_id"]
        old, new = self.state["hazard"], received["hazard"]
        self.state["hazard"] = {"hazard": old["hazard"] or new["hazard"],
                                "report": old["report"] + new["report"],
                                "image": new["image"] or old["image"]}
        given["trace_seq"] = self.log(
            "input_received", report_text=given["report_text"],
            account_id=received["account_id"], reported_at=self.state["reported_at"],
            image=given["image"], masked_items=given["masked_items"], hazard=new)
        if given["image"]:
            if given["image_error"]:
                self.state["gaps"].append(f"The photo {given['image']} could not be read: "
                                          f"{given['image_error']}")
            given["observation_seq"] = self.log(
                "vlm_observation", image=given["image"], observation=given["observation"],
                error=given["image_error"], attempts=received["image_attempts"])
        if new["hazard"]:
            self.control("hazard_rule", report=new["report"], image=new["image"])
        self.save()

    def reply(self, received):
        """Resume a paused case with the customer's answer, passed through intake.intake."""
        if self.state["status"] != "awaiting_clarification":
            raise ValueError(f"no reply is awaited: the case is {self.state['status']}")
        self.state["draft"] = self.state["proposal"] = None
        self._receive(received)
        self.set_status("investigating", "customer replied")

    def set_status(self, status, reason):
        old = self.state["status"]
        if status not in NEXT_STATUS[old]:
            raise ValueError(f"a case cannot go from {old} to {status}")
        self.state["status"] = status
        self.log("status_change", old=old, new=status, reason=reason)

    def control(self, name, **detail):
        """Record a limit or rule that the application applied."""
        self.log("control_triggered", control=name, **detail)

    def validator(self):
        """The argument checker, knowing every ID the case has seen so far."""
        checker = Validator(account_id=self.state["account_id"])
        for given in self.state["inputs"]:
            checker.add_ids(given["report_text"])
            checker.add_ids(str(given["observation"] or ""))
        for call in self.state["tool_calls"]:
            if call["executed"] and call["tool"] in RECORD_LOOKUPS:
                checker.add_result(call["result"])
        return checker

    def call_tool(self, checker, target, name, arguments):
        """Check and run one tool call the model asked for, recording each step."""
        self.log("model_requested_tool", tool=name, arguments=arguments)
        checked, error = checker.check(name, arguments)
        seq = self.log("validation_result", tool=name, ok=error is None, error=error)
        result = error
        if not error:
            result = checker.run(target, name, checked)
            if name == "propose_work_order" and result["ok"]:
                self.state["proposal"] = result
            seq = self.log("tool_executed", tool=name, arguments=checked, result=result)
        self.state["tool_calls"].append({"tool": name, "arguments": arguments,
                                         "executed": error is None, "result": result,
                                         "trace_seq": seq})
        self.save()
        return result

    def record_draft(self, draft, **details):
        self.state["draft"] = draft
        self.log("draft_produced", draft=draft, **details)
