"""Scores saved runs against the expected outcomes, and reads traces. No model is involved."""
import re

from triage.validation import ANY_ID

FIELDS = ("status", "classification", "priority", "work_order", "evidence")
NO_VALUE = ("", "none", "null", "n/a")
ID_KEYS = ("meter_id", "account_id", "transformer_id", "feeder_id", "outage_id", "work_order_id")
SECTION = re.compile(r"^## \[([^\]]+)\] *(.*)$", re.MULTILINE)


def value(found):
    """A field that may be left empty, whichever way the model wrote "nothing"."""
    return None if found is None or str(found).strip().lower() in NO_VALUE else found


def cites(required, item):
    """Whether the required ID can be read from a cited item (decision 104)."""
    text = str(item).strip()
    if required in ("report", "image"):
        return text.lower() == required or text.lower().startswith(f"{required}:")
    pattern = re.escape(required).replace(":", r":\s*")
    return re.search(rf"(?<![\w-]){pattern}(?![\w-])", text, re.IGNORECASE) is not None


def score(outcome, expected):
    """{field: matched} for the fields the expectation holds. No outcome matches nothing."""
    answered = bool(outcome)
    outcome = outcome or {}
    checks = {field: answered and value(outcome.get(field)) == expected[field]
              for field in ("status", "classification", "priority") if field in expected}
    if "work_order" in expected:
        wanted = expected["work_order"]
        checks["work_order"] = answered and ((outcome.get("action"), value(outcome.get("target")))
                                             == (wanted["action"], wanted["target"]))
    if "required_evidence" in expected:
        items = outcome.get("evidence") or []
        checks["evidence"] = answered and all(any(cites(required, item) for item in items)
                                              for required in expected["required_evidence"])
    return checks


def grounded(item, given):
    """Whether a cited item names something the system was actually given (decision 105)."""
    text = str(item).strip()
    head, colon, rest = text.partition(":")
    words = (rest if colon else head).split()
    first = words[0].strip(".,;()") if words else ""
    if text in given:
        return True
    if not colon:
        return first in given or first.lower() in given
    label = head.strip().lower()
    if label in ("telemetry", "doc", "account"):
        return f"{label}:{first}" in given
    if label in ("report", "image"):
        return label in given and (not first or first in given)
    return first in given


def ids_in_text(text):
    return {found.upper() for found in ANY_ID.findall(text or "")}


def ids_in_result(tool, result):
    """The citable names one successful tool result puts in front of the model."""
    found = set()
    if not result.get("ok") or tool == "propose_work_order":
        return found
    if tool == "retrieve_documents":
        for passage in result["passages"]:
            found |= {passage["cite"], passage["cite"].removeprefix("doc:")}
        return found

    def walk(node):
        if isinstance(node, dict):
            for key, child in node.items():
                if key in ID_KEYS and isinstance(child, str):
                    found.add(child)
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, str):
            found.update(ids_in_text(node))

    walk(result)
    if tool == "get_meter_telemetry":
        found.add(f"telemetry:{result['meter_id']}")
    if "account_id" in result:
        found.add(f"account:{result['account_id']}")
    return found


def sections(text):
    """{ID: body} of one procedure file."""
    matches = list(SECTION.finditer(text))
    ends = [m.start() for m in matches[1:]] + [len(text)]
    return {m[1]: f"{m[2]}\n{text[m.end():end].strip()}" for m, end in zip(matches, ends)}


def read_trace(events):
    """One summary per turn of a case: the report, then each customer reply."""
    turns, given, hazard = [], set(), False
    turn = call = None
    retrying = False
    for event in events:
        kind = event["event"]
        if kind == "input_received":
            hazard = hazard or event["hazard"]["hazard"]
            if event["report_text"]:
                given |= {"report"} | ids_in_text(event["report_text"])
            if event["account_id"]:
                given |= {event["account_id"], f"account:{event['account_id']}"}
            turn = {"draft": None, "model_draft": None, "rejected": None, "usage": {},
                    "calls": [], "repeat_calls": 0, "controls": [], "observation": None,
                    "image_attempts": [], "passages": {}, "given_first": None}
            turns.append(turn)
        elif kind == "vlm_observation":
            turn["observation"] = event["observation"]
            turn["image_attempts"] = event["attempts"]
            if event["observation"]:
                seen = event["observation"]
                given |= {"image"} | {seen[k] for k in ("meter_id", "display_code") if seen.get(k)}
        elif kind == "control_triggered":
            name = event["control"]
            turn["controls"].append(name)
            if name == "retry":
                retrying = True
            elif name == "repeat_call":
                turn["repeat_calls"] += 1
            elif name == "brief_rejected" and turn["rejected"] is None:
                turn["rejected"] = event["brief"]
                turn["given_first"] = sorted(given)
        elif kind == "model_requested_tool":
            call = {"tool": event["tool"], "ok": False, "error": None, "result_error": None}
            if not retrying:  # the application's own retries are not the model's calls
                turn["calls"].append(call)
            retrying = False
        elif kind == "validation_result":
            call["ok"] = event["ok"]
            call["error"] = (event["error"] or {}).get("error")
        elif kind == "tool_executed":
            result = event["result"]
            call["result_error"] = result.get("error")
            given |= ids_in_result(event["tool"], result)
            for passage in result.get("passages", []):
                turn["passages"][passage["cite"]] = passage["text"]
        elif kind == "draft_produced":
            turn.update(draft=event["draft"], model_draft=event["model_draft"],
                        usage=event["usage"], given=sorted(given), hazard=hazard)
    for turn in turns:
        turn["first_draft"] = first_draft(turn)
        turn["given_first"] = turn["given_first"] or turn.get("given", [])
    return turns


def first_draft(turn):
    """The brief before the checks and the hazard rule (decision 107)."""
    if turn["rejected"]:
        return turn["rejected"]
    return turn["model_draft"] if turn.get("hazard") else turn["draft"]
