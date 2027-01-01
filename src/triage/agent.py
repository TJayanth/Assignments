"""The agent: a plain tool loop over one case, with its limits enforced here."""
import json
import math
import time
from collections import Counter

from triage import hazard, llm, validation, verify
from triage.actions import Proposals
from triage.baseline import ANSWER_SCHEMA, RULES, STATUSES

MAX_TOOL_CALLS = 8
MAX_RETRIES = 2  # extra attempts at a source that reports itself unavailable
CASE_SECONDS = 600
MAX_RESULT_CHARS = 2500
# Room left in the window for the reply. qwen3:4b drops the start of a longer prompt without saying.
PROMPT_BUDGET = llm.AGENT_OPTIONS["num_ctx"] - llm.AGENT_OPTIONS["num_predict"]

DRAFT_SCHEMA = {
    **ANSWER_SCHEMA,
    "properties": {**ANSWER_SCHEMA["properties"],
                   "gaps": {"type": "array", "items": {"type": "string"}},
                   "question": {"type": ["string", "null"]}},
    "required": [*ANSWER_SCHEMA["required"], "gaps", "question"],
}

INSTRUCTIONS = """You investigate outage and fault reports for a power distribution control room. \
A person reviews your brief.

How to work:
- Check the records with the tools before deciding. get_asset_topology gives the transformer that \
the outage and work order lookups need.
- Use retrieve_documents for what a display code means or what a procedure requires.
- Use only IDs that appear in the report, the photo reading or a tool result. Never guess an ID. \
If there is no meter ID and no account ID, call no lookup: ask the customer for the meter ID.
- If an account ID is given, use the account's meter, even if the photo shows another.
- Whether a crew is already assigned is known only from get_work_orders.
- If the rules call for a work order, call propose_work_order once. Do not call it for action none.
- A source that stays unavailable is a gap. It does not mean there is no record.
- When you have enough, stop calling tools.
"""

CARRY_ON = ("Your reply was cut off. Call the next tool now without explaining, or reply DONE if you "
            "have enough.")
CUT_SHORT = "The investigation may be incomplete: the model ran out of output room twice."

DRAFT_REQUEST = """Write the brief now as one JSON object.
- status: "escalated" for a hazard; "awaiting_clarification" if you must ask the customer for \
something first; otherwise "awaiting_review".
- classification and priority: from the rules, or null while awaiting clarification.
- action and target: the proposed work order. target is a meter ID, or null.
- evidence: what the answer rests on. Each item is only an ID with no label: an outage ID, a work \
order ID, "telemetry:<meter ID>", "account:<account ID>", "doc:<procedure section ID>", "image" or \
"report".
- gaps: what you could not check. question: what to ask the customer, or null.
- explanation: two or three sentences."""
SEND_BACK = """The brief failed these checks:
{}
Make any lookup or work order call that is missing, then stop. You will be asked for the brief \
again."""
STILL_WRONG = """
The last brief failed these checks. Correct them:
{}"""


class Stop(Exception):
    """A limit or failure that ends the investigation and hands the case to a person."""

    def __init__(self, control, reason):
        super().__init__(reason)
        self.control, self.reason = control, reason


def compact(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def estimate_tokens(text):
    """Deliberately high: the model reads each digit as its own token."""
    digits = sum(c.isdigit() for c in text)
    return digits + math.ceil((len(text) - digits) / 3)


def shorten(result):
    """A tool result as the model sees it. The trace keeps the whole of it."""
    text = compact(result)
    shortened = dict(result)
    for key in ("passages", "outages", "work_orders"):
        items = list(shortened.get(key) or [])
        while len(text) > MAX_RESULT_CHARS and len(items) > 1:
            items.pop()  # the least relevant or oldest
            shortened[key] = items
            shortened["omitted"] = len(result[key]) - len(items)
            text = compact(shortened)
    return text[:MAX_RESULT_CHARS]


def listed(problems):
    return "\n".join(f"- {p['message']}" for p in problems)


def meter_of(state, records):
    """The meter the application holds: the account's, else the photo's, else the report's."""
    if state["account_id"]:
        found = records.get_asset_topology(account_id=state["account_id"])
        if found["ok"]:
            return found["meter_id"]
    for given in reversed(state["inputs"]):
        seen = (given["observation"] or {}).get("meter_id")
        if seen:
            return seen
        for match in validation.ANY_ID.findall(given["report_text"]):
            if match.upper().startswith("MTR-"):
                return match.upper()
    return None


def asset_of(state, records):
    """(meter_id, transformer_id), either of which may be None. Memory is kept by these."""
    meter_id = meter_of(state, records)
    found = records.get_asset_topology(meter_id=meter_id) if meter_id else None
    return meter_id, found["transformer_id"] if found and found["ok"] else None


def recall(case, records, memory):
    """What memory holds for this run: lines for the model, and the review IDs used."""
    lines = []
    asked = memory.changes_asked(case.state["case_id"])
    if asked:
        brief = case.state["draft"]
        if brief:
            before = {key: brief[key] for key in ("classification", "priority", "action",
                                                  "evidence")}
            lines.append(f"Your earlier brief: {compact(before)}")
        lines.append("The reviewer asked for these changes. Check the records again and make them "
                     "unless the records show otherwise:")
        lines += [f"- {row['comment']}" for row in asked]
    past = memory.history(asset_of(case.state, records), case.state["case_id"])
    if past:
        lines.append("Earlier reviewer decisions on this meter or transformer. Background only: "
                     "the current records decide, and these are not evidence:")
        for row in past:
            found = (f"approved: {row['classification']}, {row['priority']}, work order "
                     f"{row['action']}" if row["decision"] == "approve" else "escalated")
            note = f" Reviewer: {row['comment']}" if row["comment"] else ""
            lines.append(f"- {row['reported_at']} {row['meter_id']} {found}.{note}")
    return lines, asked, [row["review_id"] for row in asked + past]


def opening_messages(case, remembered=()):
    state = case.state
    lines = [f"Reported at: {state['reported_at']}",
             f"Account ID: {state['account_id'] or 'not given'}"]
    for number, given in enumerate(state["inputs"]):
        lines.append(f"{'Customer reply' if number else 'Report'}: {given['report_text']}")
        if given["observation"]:
            lines.append(f"Photo reading: {compact(given['observation'])}")
        elif given["image"]:
            lines.append("Photo: attached, but it could not be read")
    lines += remembered
    system = INSTRUCTIONS + "\n" + RULES.read_text(encoding="utf-8")
    return [{"role": "system", "content": system}, {"role": "user", "content": "\n".join(lines)}]


class Investigation:
    """One run over a case. A resumed case gets a new run."""

    def __init__(self, case, records, documents, generate, memory=None):
        self.case, self.records, self.documents = case, records, documents
        self.generate = generate
        self.proposals = Proposals(records)
        self.checker = case.validator()
        self.deadline = time.monotonic() + CASE_SECONDS
        self.requested = set()
        # Calls asked for since the last review, counting earlier runs but not retries.
        since = case.state.get("reviewed_calls", 0)
        self.asked = len({compact([c["tool"], c["arguments"]])
                          for c in case.state["tool_calls"][since:]})
        self.retries = Counter()
        self.gaps = []  # this run's only; the case's own gaps (an unreadable photo) carry over
        remembered, self.changes, used = (recall(case, records, memory) if memory
                                          else ([], [], []))
        if used:
            case.control("memory_used", review_ids=used)
        for row in self.changes:
            self.checker.add_ids(row["comment"])  # a reviewer's IDs are not invented ones
        self.messages = opening_messages(case, remembered)
        self.calls = []  # one entry per model call: size and time

    def ask(self, **options):
        """One model call, size-checked and timed. A failed call is retried once."""
        sent = compact(self.messages) + compact(options.get("tools") or [])
        estimate = estimate_tokens(sent)
        if estimate > PROMPT_BUDGET:
            raise Stop("context_limit", f"the prompt would be about {estimate} tokens, over the "
                       f"{PROMPT_BUDGET} that fit")
        for attempt in (1, 2):
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise Stop("time_limit", f"the case ran over {CASE_SECONDS} seconds")
            started = time.monotonic()
            try:
                response = self.generate(self.messages, timeout=remaining, **options)
            except llm.ModelError as error:
                self.calls.append({"error": str(error)[:200]})
                if attempt == 2:
                    raise Stop("model_failure", "the model call failed twice") from error
                continue
            self.calls.append({"estimated_tokens": estimate,
                               "prompt_tokens": response.get("prompt_eval_count"),
                               "output_tokens": response.get("eval_count"),
                               "seconds": round(time.monotonic() - started, 1),
                               "load_seconds": round(response.get("load_duration", 0) / 1e9, 1),
                               "done_reason": response.get("done_reason")})
            return response

    def run_tool(self, name, arguments):
        if self.asked >= MAX_TOOL_CALLS:
            raise Stop("tool_call_limit", f"more than {MAX_TOOL_CALLS} tool calls were asked for")
        self.asked += 1
        key = compact([name, arguments])
        if key in self.requested:
            self.case.control("repeat_call", tool=name, arguments=arguments)
            return {"ok": False, "error": "repeat_call",
                    "message": "You already made this call. Use its earlier result."}
        self.requested.add(key)
        target = {"retrieve_documents": self.documents,
                  "propose_work_order": self.proposals}.get(name, self.records)
        result = self.case.call_tool(self.checker, target, name, arguments)
        while (not result["ok"] and result["error"] == "unavailable"
               and self.retries[name] < MAX_RETRIES):
            self.retries[name] += 1
            self.case.control("retry", tool=name, attempt=self.retries[name])
            result = self.case.call_tool(self.checker, target, name, arguments)
        if not result["ok"] and result["error"] == "unavailable":
            self.case.control("retry_limit", tool=name)
            gap = f"{name} stayed unavailable after {MAX_RETRIES} retries."
            if gap not in self.gaps:
                self.gaps.append(gap)
        return result

    def investigate(self):
        """Let the model call tools until it asks for none."""
        cut_off = False
        while True:
            response = self.ask(tools=validation.schemas())
            requested = response["message"].get("tool_calls")
            if not requested:
                # A reply that ran out of room has not said it is finished.
                if response.get("done_reason") != "length":
                    return
                if cut_off:
                    # Ask for the brief anyway: the reviewer is told what was cut short.
                    self.case.control("output_limit")
                    if CUT_SHORT not in self.gaps:
                        self.gaps.append(CUT_SHORT)
                    return
                cut_off = True
                self.case.control("output_cut_off")
                self.messages.append({"role": "user", "content": CARRY_ON})
                continue
            cut_off = False
            # The model's running commentary is left out, to keep the prompt small.
            self.messages.append({"role": "assistant", "content": "", "tool_calls": requested})
            for call in requested:
                function = call.get("function", {})
                name, arguments = function.get("name"), function.get("arguments")
                result = self.run_tool(name, arguments)
                self.messages.append({"role": "tool", "tool_name": str(name),
                                      "content": shorten(result)})

    def draft(self, failed=()):
        request = DRAFT_REQUEST
        if self.changes:
            request += "\nThe reviewer asked for these changes:\n" + "\n".join(
                f"- {row['comment']}" for row in self.changes)
        if failed:
            request += STILL_WRONG.format(listed(failed))
        self.messages.append({"role": "user", "content": request})
        for _ in range(2):
            content = self.ask(schema=DRAFT_SCHEMA)["message"].get("content", "")
            try:
                answer = json.loads(content)
            except ValueError:
                continue
            if (isinstance(answer, dict) and all(k in answer for k in DRAFT_SCHEMA["required"])
                    and answer["status"] in STATUSES and isinstance(answer["gaps"], list)
                    and isinstance(answer["evidence"], list)):
                self.messages.append({"role": "assistant", "content": content})
                return answer
        raise Stop("no_draft", "the model did not return a usable brief")

    def usage(self):
        return {"model_calls": len(self.calls),
                "tool_calls": len(self.case.state["tool_calls"]),
                "seconds": round(sum(c.get("seconds", 0) for c in self.calls), 1),
                "calls": self.calls}

    def compose(self, answer):
        """The brief as the application holds it, whatever the draft says about the work order."""
        # Only a proposal the application accepted is a work order.
        proposal = self.proposals.latest or {}
        brief = {**answer, "action": proposal.get("action", "none"),
                 "target": proposal.get("meter_id"),
                 "gaps": self.case.state["gaps"] + self.gaps + verify.real_gaps(answer["gaps"]),
                 "evidence": list(dict.fromkeys(map(verify.tidy, answer["evidence"])))}
        if brief["status"] == "awaiting_clarification":
            brief["classification"] = brief["priority"] = None
        return brief

    def review(self, answer):
        brief = self.compose(answer)
        known = verify.records(self.case.state, meter_of(self.case.state, self.records))
        brief["priority"] = verify.priority_of(brief["classification"], known)
        return brief, verify.check(brief, known, verify.sources(self.case.state))

    def investigate_and_draft(self):
        """Return (brief, problems, the model's draft). A brief that fails is sent back once."""
        self.investigate()
        answer = self.draft()
        # A hazard goes to a person as it stands: it never waits for lookups or a better draft.
        if self.case.state["hazard"]["hazard"]:
            return self.compose(answer), [], answer
        brief, problems = self.review(answer)
        if problems:
            self.case.control("brief_rejected", brief=brief, problems=problems)
            self.send_back(problems)
            # New lookups can show faults in the first draft that could not be judged before them.
            remaining = self.review(answer)[1]
            if remaining and remaining != problems:
                self.case.control("brief_rechecked", problems=remaining)
                self.send_back(remaining)
            answer = self.draft(remaining)
            brief, problems = self.review(answer)
        return brief, problems, answer

    def send_back(self, problems):
        self.messages.append({"role": "user", "content": SEND_BACK.format(listed(problems))})
        self.investigate()

    def withdraw_work_order(self, brief):
        if brief["action"] != "none":
            self.case.control("proposal_withdrawn", proposal=self.proposals.latest)
        self.case.state["proposal"] = self.proposals.latest = None
        brief.update(action="none", target=None)

    def finish(self, brief, problems, answer, stopped):
        """Apply the application's rules to the brief, save it and set the case status."""
        state = self.case.state
        citable = verify.sources(state)
        reason = "brief ready"
        if stopped:
            self.case.control(stopped.control, reason=stopped.reason)
            reason = stopped.reason
            brief = self.compose({
                "status": "escalated", "classification": None, "priority": None, "evidence": [],
                "gaps": [], "question": None,
                "explanation": f"The investigation stopped: {stopped.reason}."})
            self.withdraw_work_order(brief)  # it was never checked against the rules
        if problems and not stopped:
            self.case.control("verification_failed", problems=problems)
            reason = "the brief failed its checks twice"
            brief["status"] = "escalated"
            if any(p["field"] not in verify.NOT_ABOUT_THE_WORK_ORDER for p in problems):
                self.withdraw_work_order(brief)
        if brief["priority"] and answer:
            if answer["priority"] != brief["priority"]:
                self.case.control("priority_set", drafted=answer["priority"],
                                  applied=brief["priority"])
            # The work order a reviewer approves carries the same priority as the brief.
            if state["proposal"]:
                state["proposal"] = {**state["proposal"], "priority": brief["priority"]}
        if state["hazard"]["hazard"]:
            reason = "hazard rule"
            meter_id = meter_of(self.case.state, self.records)
            brief = hazard.enforce(state["hazard"], brief, meter_id)
            forced = self.proposals.propose_work_order(
                brief["action"], brief["priority"],
                "A hazard was reported or seen. Raised by the application.", meter_id)
            state["proposal"] = forced
            self.case.control("hazard_rule", proposal=forced)
            raised_by = [source for source, found in (("report", state["hazard"]["report"]),
                                                      ("image", state["hazard"]["image"])) if found]
            brief["evidence"] = list(dict.fromkeys(raised_by + brief["evidence"]))
        brief["priority_note"] = verify.priority_note(brief["explanation"], brief["priority"])
        brief["evidence"] =[item for item in brief["evidence"] if item in citable]
        brief["evidence_links"] = {item: citable[item] for item in brief["evidence"]}
        brief["failed_checks"] = [p["message"] for p in problems or []]
        self.case.record_draft(brief, model_draft=None if stopped else answer, usage=self.usage())
        self.case.set_status(brief["status"], reason)
        return brief


def run(case, records, documents, generate=llm.generate, memory=None):
    """Investigate a new or resumed case and leave it paused, awaiting review or escalated."""
    if case.state["status"] == "intake":
        case.set_status("investigating", "intake complete")
    if case.state["status"] != "investigating":
        raise ValueError(f"the case is {case.state['status']}, not ready to investigate")
    case.state["proposal"] = None  # an earlier run's work order does not stand for this one
    investigation = Investigation(case, records, documents, generate, memory)
    brief = problems = answer = stopped = None
    try:
        brief, problems, answer = investigation.investigate_and_draft()
    except Stop as stop:
        stopped = stop
    return investigation.finish(brief, problems, answer, stopped)
