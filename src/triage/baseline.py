"""The baseline: one multimodal call with all the context, no tools and no checks."""
import base64
import json
from pathlib import Path

from triage import llm
from triage.actions import ACTIONS, PRIORITIES
from triage.config import SETTINGS
from triage.tools import failure

ROOT = Path(__file__).resolve().parents[2]
RULES = ROOT / "data" / "triage_rules.md"
PROCEDURES = ROOT / "data" / "documents" / "procedures"

MODEL = SETTINGS["image_model"]
OPTIONS = {"num_ctx": 12288, "num_predict": 8192, "temperature": 0, "seed": 42}
# qwen3-vl:4b reasons even when told not to, so thinking is on and the output budget covers it.
THINK = True
ATTEMPTS = 2

STATUSES = ("awaiting_review", "awaiting_clarification", "escalated")
CLASSIFICATIONS = ("hazard", "known_outage", "planned_maintenance", "nested_outage", "new_fault",
                   "customer_side_issue", "unverified")

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "explanation": {"type": "string"},
        "status": {"type": "string", "enum": list(STATUSES)},
        "classification": {"enum": [*CLASSIFICATIONS, None]},
        "priority": {"enum": [*PRIORITIES, None]},
        "action": {"type": "string", "enum": list(ACTIONS)},
        "target": {"type": ["string", "null"]},
        "evidence": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["explanation", "status", "classification", "priority", "action", "target",
                 "evidence"],
}

INSTRUCTIONS = """You triage outage and fault reports for a power distribution control room.
Use the rules, the procedures, the report, the photo if there is one, and the records given.

Answer with one JSON object:
- explanation: two or three sentences.
- status: "escalated" for a hazard; "awaiting_clarification" if you must ask the customer for \
something first; otherwise "awaiting_review".
- classification and priority: from the rules, or null while awaiting clarification.
- action and target: the proposed work order. target is a meter ID, or null.
- evidence: what your answer rests on. Each item is only an ID with no label: an outage ID, a work order ID, \
"telemetry:<meter ID>", "account:<account ID>", "doc:<procedure section ID>", "image" or "report".
"""


def gather_records(records, meter_id=None, account_id=None, unavailable=()):
    """Everything the four lookups say about one meter. An account ID takes precedence."""
    if not (meter_id or account_id):
        return {}
    topology = (records.get_asset_topology(account_id=account_id) if account_id
                else records.get_asset_topology(meter_id=meter_id))
    found = {"get_asset_topology": topology}
    if not topology["ok"]:
        return found
    for name, key in (("query_outage_records", "transformer_id"),
                      ("get_meter_telemetry", "meter_id"),
                      ("get_work_orders", "transformer_id")):
        found[name] = (failure("unavailable", f"{name}: the records could not be read")
                       if name in unavailable else getattr(records, name)(topology[key]))
    return found


def build_messages(report_text, account_id, reported_at, records, image=None):
    procedures = "\n".join(path.read_text(encoding="utf-8")
                           for path in sorted(PROCEDURES.glob("*.md")))
    system = "\n".join([INSTRUCTIONS, RULES.read_text(encoding="utf-8"), procedures])
    found = (json.dumps(records, separators=(",", ":")) if records
             else "none: no meter could be identified")
    user = {"role": "user", "content": "\n".join([
        f"Reported at: {reported_at}",
        f"Account ID: {account_id or 'not given'}",
        f"Report: {report_text}",
        f"Photo: {'attached' if image else 'none'}",
        f"Records: {found}"])}
    if image:
        user["images"] = [base64.b64encode(Path(image).read_bytes()).decode()]
    return [{"role": "system", "content": system}, user]


def run(messages, chat=llm.chat):
    """Return the answer with its cost, or the error. A failed call is retried once."""
    result = {"answer": None, "error": None, "calls": 0, "seconds": 0.0,
              "prompt_tokens": None, "output_tokens": None}
    for _ in range(ATTEMPTS):
        result["calls"] += 1
        try:
            response = chat(MODEL, messages, think=THINK, options=OPTIONS, schema=ANSWER_SCHEMA)
        except llm.ModelError as error:
            result["error"] = str(error)
            continue
        result["seconds"] += round(response.get("total_duration", 0) / 1e9, 1)
        result["prompt_tokens"] = response.get("prompt_eval_count")
        result["output_tokens"] = response.get("eval_count")
        content = response["message"].get("content", "")
        try:
            answer = json.loads(content)
        except ValueError:
            answer = None
        if isinstance(answer, dict):
            result["answer"], result["error"] = answer, None
            break
        result["error"] = (f"unusable reply ({response.get('done_reason')}): "
                           f"{content[:200]!r}")
        if response.get("done_reason") == "length":
            break  # with a fixed seed it would only run out again
    return result
