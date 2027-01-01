"""Checks a model's tool call before anything runs. See docs/TOOLS.md."""
import re

from triage.actions import ACTIONS, PRIORITIES
from triage.tools import failure

ID_FORMATS = {"meter_id": r"MTR-\d{5}", "account_id": r"ACC-\d{5}", "transformer_id": r"TX-\d{3}"}
ANY_ID = re.compile(rf"\b(?:{'|'.join(ID_FORMATS.values())})\b", re.IGNORECASE)
CHOICES = {"action": ACTIONS, "priority": PRIORITIES}
TEXT_LIMITS = {"query": 200, "reason": 300}
# Only these results can make an ID usable; documents and proposals repeat free text.
RECORD_LOOKUPS = ("get_asset_topology", "query_outage_records", "get_meter_telemetry",
                  "get_work_orders")

# name: (description, arguments, whether exactly one of them is given instead of all)
TOOLS = {
    "get_asset_topology": (
        "Find the transformer and feeder for a meter. Give meter_id or account_id, not both.",
        ("meter_id", "account_id"), True),
    "query_outage_records": (
        "List outages on a transformer and its feeder.", ("transformer_id",), False),
    "get_meter_telemetry": (
        "Show whether a meter is supplied, with its latest readings and power events.",
        ("meter_id",), False),
    "get_work_orders": (
        "List work orders on a transformer and its feeder.", ("transformer_id",), False),
    "retrieve_documents": (
        "Search procedures and public documents, for example for what a meter display code means.",
        ("query",), False),
    "propose_work_order": (
        "Propose a work order for a reviewer to approve; nothing is dispatched. meter_id is needed "
        "for dispatch_crew and meter_check, left out for none, and optional for emergency_dispatch.",
        ("action", "priority", "reason", "meter_id"), False),
}
OPTIONAL = {"propose_work_order": ("meter_id",)}


def argument_schema(argument):
    if argument in ID_FORMATS:
        return {"type": "string", "pattern": f"^{ID_FORMATS[argument]}$"}
    if argument in CHOICES:
        return {"type": "string", "enum": list(CHOICES[argument])}
    return {"type": "string", "maxLength": TEXT_LIMITS[argument]}


def schemas():
    """Tool definitions in the function-calling format Ollama accepts."""
    return [{"type": "function", "function": {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": {a: argument_schema(a) for a in args},
            "required": [] if one_of else [a for a in args if a not in OPTIONAL.get(name, ())],
        }}} for name, (description, args, one_of) in TOOLS.items()]


def shown(value):
    """A short form of a rejected value, so an error cannot flood the model's context."""
    return repr(value)[:40]


def format_problem(argument, value):
    """What is wrong with the value itself, or None."""
    if argument in ID_FORMATS:
        if isinstance(value, str) and re.fullmatch(ID_FORMATS[argument], value):
            return None
        prefix, digits = ID_FORMATS[argument][:-1].split(r"\d{")
        return f"{argument} {shown(value)} must be {prefix} followed by {digits} digits"
    if argument in CHOICES:
        if value in CHOICES[argument]:
            return None
        return f"{argument} {shown(value)} must be one of {', '.join(CHOICES[argument])}"
    if isinstance(value, str) and value.strip() and len(value) <= TEXT_LIMITS[argument]:
        return None
    return f"{argument} must be text of at most {TEXT_LIMITS[argument]} characters"


class Validator:
    """One per case. It remembers which IDs the case has actually seen."""

    def __init__(self, report_text="", account_id=None):
        self.known_ids = set()
        self.add_ids(report_text)
        self.add_ids(account_id or "")

    def add_ids(self, text):
        """For the report and image observations."""
        self.known_ids.update(match.upper() for match in ANY_ID.findall(text))

    def seen(self, value):
        return value in self.known_ids

    def add_result(self, result):
        """For record lookups. A failed one adds nothing, as its message repeats the bad ID."""
        if result["ok"]:
            self.add_ids(str(result))

    def check(self, name, arguments):
        """Return (cleaned arguments, None), or (None, failure)."""
        if not isinstance(name, str) or name not in TOOLS:
            return None, failure("unknown_tool",
                                 f"no tool {shown(name)}; tools are {', '.join(TOOLS)}")
        _, expected, one_of = TOOLS[name]
        if not isinstance(arguments, dict):
            return None, failure("invalid_arguments", "arguments must be an object")
        unknown = [a for a in arguments if a not in expected]
        if unknown:
            return None, failure("invalid_arguments", f"{name} has no argument "
                                 f"{shown(unknown[0])}; it takes {', '.join(expected)}")
        given = {k: v for k, v in arguments.items() if v is not None and v != ""}
        if one_of and len(given) != 1:
            return None, failure("invalid_arguments",
                                 f"give exactly one of {' or '.join(expected)}")
        missing = [a for a in expected if a not in given and a not in OPTIONAL.get(name, ())]
        if missing and not one_of:
            return None, failure("invalid_arguments", f"{name} needs {missing[0]}")
        for argument, value in given.items():
            problem = format_problem(argument, value)
            if problem:
                return None, failure("invalid_arguments", problem)
            if argument in ID_FORMATS and not self.seen(value):
                return None, failure("id_not_seen", f"{value} is not in the report, the image "
                                     "or an earlier lookup. Do not guess IDs.")
        return given, None

    def call(self, target, name, arguments):
        """Run a tool on its target (Records, DocumentIndex or Proposals) if the call passes."""
        checked, error = self.check(name, arguments)
        return error or self.run(target, name, checked)

    def run(self, target, name, checked):
        """Run a call that has passed check."""
        result = getattr(target, name)(**checked)
        if name in RECORD_LOOKUPS:
            self.add_result(result)
        return result
