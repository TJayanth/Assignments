"""Checks a drafted brief against what the case looked up (decision 24). No model is involved.

It reports problems and never rewrites a classification. The priority follows from the
classification and the records, so priority_of gives it and the model's own is not used
(decision 108). That a cited passage supports a claim cannot be checked here.
"""
import re

from triage.retrieval import DISPLAY_CODE
from triage.validation import RECORD_LOOKUPS

OUTAGE_CLASSES = ("known_outage", "planned_maintenance", "nested_outage")  # rest on a record
TELEMETRY_CLASSES = ("new_fault", "nested_outage", "customer_side_issue", "unverified")
CREW_CLASSES = ("known_outage", "nested_outage", "new_fault")  # supply is lost, a crew may be due
FILLER = ("", "none", "no", "n/a", "na", "nil", "null")
# A failure on one of these leaves the work order standing.
NOT_ABOUT_THE_WORK_ORDER = ("evidence", "explanation", "question")


def tidy(item):
    """One evidence item with any label or trailing description removed."""
    text = str(item).strip()
    head, colon, rest = text.partition(":")
    label, rest = head.strip().lower(), rest.strip()
    if label in ("report", "image"):
        return label
    if not colon:
        return text
    if label in ("outage", "work_order", "workorder", "transformer"):
        return rest
    return f"{label}:{rest}"


def real_gaps(gaps):
    return [str(gap) for gap in gaps if str(gap).strip().rstrip(".").lower() not in FILLER]


def sources(state):
    """Every ID the brief may cite, with the trace line it comes from."""
    found = {}
    for given in state["inputs"]:
        if given["report_text"]:
            found["report"] = given["trace_seq"]
        if given["observation"]:
            found["image"] = given["observation_seq"]
    for call in state["tool_calls"]:
        result, seq = call["result"], call["trace_seq"]
        if not (call["executed"] and result["ok"]):
            continue
        if call["tool"] == "get_asset_topology":
            found[result["transformer_id"]] = seq
            if "account_id" in result:
                found[f"account:{result['account_id']}"] = seq
        elif call["tool"] == "get_meter_telemetry":
            found[f"telemetry:{result['meter_id']}"] = seq
        for outage in result.get("outages", []):
            found[outage["outage_id"]] = seq
        for order in result.get("work_orders", []):
            found[order["work_order_id"]] = seq
        for passage in result.get("passages", []):
            found[passage["cite"]] = seq
    return found


def records(state, meter_id):
    """What the lookups showed about this meter. None means it was not checked."""
    calls = [(c["tool"], c["result"]) for c in state["tool_calls"] if c["executed"]]
    last = dict(calls)
    answered = [(tool, result) for tool, result in calls if result["ok"]]

    def latest(tool, key, value):
        return next((result for name, result in reversed(answered)
                     if value and name == tool and result[key] == value), None)

    topology = latest("get_asset_topology", "meter_id", meter_id)
    transformer = topology and topology["transformer_id"]
    outages = latest("query_outage_records", "transformer_id", transformer)
    orders = latest("get_work_orders", "transformer_id", transformer)
    telemetry = latest("get_meter_telemetry", "meter_id", meter_id)

    code = None
    for given in state["inputs"]:
        for text in (given["report_text"], (given["observation"] or {}).get("display_code") or ""):
            match = DISPLAY_CODE.search(text)
            if match:
                code = f"E-{match[1]}"
    searches = [result for tool, result in answered if tool == "retrieve_documents"]
    return {
        "meter_id": meter_id,
        "meter_not_found": any(
            c["tool"] == "get_asset_topology" and c["executed"]
            and c["result"].get("error") == "not_found"
            and str(c["arguments"].get("meter_id")).upper() == meter_id
            for c in state["tool_calls"]),
        "down": [tool for tool in RECORD_LOOKUPS
                 if tool in last and last[tool].get("error") == "unavailable"],
        "outages": outages and outages["outages"],
        "open_orders": orders and orders["open_work_order_ids"],
        "supplied": telemetry and telemetry["supplied"],
        "code": code,
        "code_looked_up": any(f"E-{number}" == code for result in searches
                              for number in DISPLAY_CODE.findall(result["query"])),
        "code_explained": any(passage["cite"] == f"doc:{code}"
                              for result in searches for passage in result["passages"]),
    }


def priority_of(classification, known):
    """The priority the triage rules give, or None without a classification."""
    if not classification:
        return None
    if classification == "hazard":
        return "P1"
    unassigned = classification in CREW_CLASSES and not known["open_orders"]
    return "P2" if known["down"] or unassigned else "P3"


def priority_note(explanation, priority):
    """A note for the reviewer when the model's explanation names another priority."""
    others = sorted(set(re.findall(r"\bP[123]\b", str(explanation))) - {priority})
    if not priority or not others:
        return None
    return (f"The priority of this brief, {priority}, is set by the application from the triage "
            f"rules. The explanation is the model's own text and names {', '.join(others)}.")


def check(brief, known, citable):
    """The problems with a brief, each as {"field", "message"}. An empty list means it passes."""
    problems = []

    def wrong(field, message):
        problems.append({"field": field, "message": message})

    if not str(brief["explanation"]).strip():
        wrong("explanation", "The explanation is empty.")
    unknown = [item for item in brief["evidence"] if item not in citable]
    if unknown:
        wrong("evidence", f"Not evidence from this case: {', '.join(unknown)}. Cite only from: "
                          f"{', '.join(citable)}.")
    if not brief["evidence"] and brief["status"] != "awaiting_clarification":
        wrong("evidence", f"Cite at least one item from: {', '.join(citable)}.")

    if brief["status"] == "awaiting_clarification":
        if known["meter_id"] and not known["meter_not_found"]:
            wrong("status", f"Meter {known['meter_id']} is known, so do not ask for it. Check the "
                            "records and write the brief for review.")
        if not brief["question"]:
            wrong("question", "Say what the customer is to be asked.")
        if brief["action"] != "none":
            wrong("action", "No work order can be proposed while a question is open. Call "
                            "propose_work_order with action none.")
    elif brief["classification"] == "hazard":
        if (brief["status"], brief["action"]) != ("escalated", "emergency_dispatch"):
            wrong("action", "A hazard is escalated at P1 with an emergency_dispatch work order.")
    else:
        check_against_records(brief, known, wrong)
    return problems


def check_against_records(brief, known, wrong):
    kind, meter_id = brief["classification"], known["meter_id"]
    if brief["status"] == "escalated":
        wrong("status", "The status escalated is only for a hazard. Use awaiting_review.")
    if not kind:
        return wrong("classification", "A brief for review needs a classification and a priority.")
    if known["down"]:
        if (kind, brief["action"]) != ("unverified", "none"):
            wrong("classification", f"{', '.join(known['down'])} is unavailable, so the "
                  "classification is unverified, the priority P2 and there is no work order "
                  "(call propose_work_order with action none if you proposed one).")
        return
    if not meter_id:
        return wrong("status", "No meter ID is known, so ask for it: status "
                               "awaiting_clarification.")

    missing = []
    if known["outages"] is None:
        missing.append("the outage records of the meter's transformer (get_asset_topology, then "
                       "query_outage_records)")
    if kind in TELEMETRY_CLASSES and known["supplied"] is None:
        missing.append("get_meter_telemetry")
    if kind in CREW_CLASSES and known["open_orders"] is None:
        missing.append("get_work_orders")
    if (kind in ("customer_side_issue", "unverified") and known["code"]
            and not known["code_looked_up"]):
        missing.append(f"retrieve_documents for {known['code']}")
    if missing:
        return wrong("lookup", f"Not checked yet: {'; '.join(missing)}.")

    outages, supplied = known["outages"], known["supplied"]
    active = [o for o in outages if o["status"] == "active"]
    unexplained = bool(known["code_looked_up"] and not known["code_explained"])
    holds, needs = {
        "known_outage": (any(o["kind"] != "planned" for o in active) and supplied is not True,
                         "an active unplanned outage and a meter that is off"),
        "planned_maintenance": (any(o["kind"] == "planned" for o in active),
                                "an active planned outage"),
        "nested_outage": (supplied is False and not active
                          and any(o["status"] == "restored" for o in outages),
                          "a restored outage record and a meter that is still off"),
        "new_fault": (supplied is False and not outages,
                      "a meter that is off and no outage record covering it"),
        "customer_side_issue": (supplied is True and not unexplained,
                                "a supplied meter with no unexplained code"),
        "unverified": (supplied is True and unexplained,
                       "an unavailable source, or a supplied meter with a code no document "
                       "explains"),
    }[kind]
    if not holds:
        return wrong("classification", f"{kind} needs {needs}; the records do not show that.")

    assigned = bool(known["open_orders"])
    if kind in ("new_fault", "nested_outage"):
        actions = ("none",) if assigned else ("dispatch_crew",)
    elif kind == "unverified":
        actions = ("meter_check",)
    elif kind == "customer_side_issue" and known["code"]:
        actions = ("meter_check", "none")
    else:
        actions = ("none",)
    if brief["action"] not in actions:
        wrong("action", f"The work order should be {' or '.join(actions)}. Call "
                        "propose_work_order to set it.")
    elif brief["action"] != "none" and brief["target"] != meter_id:
        wrong("action", f"The work order must be for meter {meter_id}.")

    evidence = brief["evidence"]
    if kind in OUTAGE_CLASSES and not any(o["outage_id"] in evidence for o in outages):
        wrong("evidence", "Cite the outage record the classification rests on: "
                          f"{', '.join(o['outage_id'] for o in outages)}.")
    if kind in TELEMETRY_CLASSES and f"telemetry:{meter_id}" not in evidence:
        wrong("evidence", f"Cite telemetry:{meter_id}.")
    other_codes = [item for item in evidence
                   if item.startswith("doc:E-") and item != f"doc:{known['code']}"]
    if other_codes:
        wrong("evidence", f"{', '.join(other_codes)} is about a code this meter does not show.")
