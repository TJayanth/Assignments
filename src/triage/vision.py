"""Image pre-step: turn one photo into observations that stay linked to the image."""
import base64
import io
import json
import re
from pathlib import Path

from PIL import Image, ImageOps

from triage import llm
from triage.config import SETTINGS
from triage.validation import ID_FORMATS

MODEL = SETTINGS["image_model"]
OPTIONS = {"num_ctx": 4096, "num_predict": 3072, "temperature": 0}
MAX_SIDE = 1536
# qwen3-vl:4b reasons even when told not to, so thinking is on and the output budget covers it.
THINK = True
SEEDS = (42, 43)  # one retry, on another seed so it is not a repeat of the first call
CODE_FORMAT = r"[A-Z]{1,3}-?\d{1,3}"  # keeps a status like "METER OFFLINE" out of the code

HAZARDS = ("none", "downed_line", "sparking", "fire_smoke", "flooding")

OBSERVATION_SCHEMA = {
    "type": "object",
    "properties": {
        "description": {"type": "string"},
        "meter_id": {"type": ["string", "null"]},
        "display_code": {"type": ["string", "null"]},
        "supply_status": {"type": ["string", "null"]},
        "hazard": {"type": "string", "enum": list(HAZARDS)},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
    },
    "required": ["description", "meter_id", "display_code", "supply_status", "hazard",
                 "confidence"],
}

PROMPT = """This photo came with a power outage or fault report. Report only what you can see.
Answer with one JSON object:
- description: one sentence.
- meter_id: the meter serial number, starting MTR-, or null if it is not fully readable. Never guess.
- display_code: the meter screen shows either a kWh reading or a code (a letter, a dash and two digits). \
Copy a code exactly; null for a reading or if there is no screen.
- supply_status: a connection status written on an app or dashboard screen, or null.
- hazard: "downed_line" (fallen or low-hanging wire), "sparking" (sparks or arcing), "fire_smoke", \
"flooding" (water near equipment) or "none".
- confidence: how clearly you could read the photo.
"""


def parse(content):
    """The observation in the reply, or None. A badly formed meter ID or display code is dropped."""
    try:
        found = json.loads(content)
    except ValueError:
        return None
    if not isinstance(found, dict) or found.get("hazard") not in HAZARDS:
        return None
    for field, pattern in (("meter_id", ID_FORMATS["meter_id"]), ("display_code", CODE_FORMAT)):
        value = str(found.get(field) or "").strip().upper()
        found[field] = value if re.fullmatch(pattern, value) else None
    return found


def image_bytes(image):
    """The file as it is, or a smaller copy if it is too large for the context window."""
    with Image.open(image) as opened:
        if max(opened.size) <= MAX_SIDE:
            return Path(image).read_bytes()
        smaller = ImageOps.exif_transpose(opened).convert("RGB")
    smaller.thumbnail((MAX_SIDE, MAX_SIDE))
    buffer = io.BytesIO()
    smaller.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def observe(image, chat=llm.chat):
    """Return the image path, the observation (None if both tries fail) and what each try cost."""
    message = {"role": "user", "content": PROMPT,
               "images": [base64.b64encode(image_bytes(image)).decode()]}
    result = {"image": Path(image).as_posix(), "observation": None, "error": None, "attempts": []}
    for seed in SEEDS:
        attempt = {"seed": seed}
        result["attempts"].append(attempt)
        try:
            response = chat(MODEL, [message], think=THINK, options={**OPTIONS, "seed": seed},
                            schema=OBSERVATION_SCHEMA)
        except llm.ModelError as error:
            result["error"] = str(error)
            continue
        attempt.update(seconds=round(response.get("total_duration", 0) / 1e9, 1),
                       load_seconds=round(response.get("load_duration", 0) / 1e9, 1),
                       prompt_tokens=response.get("prompt_eval_count"),
                       output_tokens=response.get("eval_count"),
                       done_reason=response.get("done_reason"))
        content = response["message"].get("content", "")
        result["observation"] = parse(content)
        if result["observation"]:
            result["error"] = None
            break
        result["error"] = f"unusable reply ({response.get('done_reason')}): {content[:200]!r}"
    return result
