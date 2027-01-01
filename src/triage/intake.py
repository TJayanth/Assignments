"""Intake: check the inputs, scan for hazards, mask personal data and read the photo."""
import re
from datetime import datetime
from pathlib import Path

from PIL import Image

from triage import hazard, vision
from triage.validation import ID_FORMATS

MAX_REPORT_CHARS = 2000
MAX_IMAGE_BYTES = 10 * 1024 * 1024
IMAGE_FORMATS = ("PNG", "JPEG")

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Not preceded by a letter or hyphen, so meter and account IDs are left alone.
PHONE = re.compile(r"(?<![\w-])(?:\+|\(\+?)?\d(?:[\d ().-]*\d)?(?![\w-])")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}[.-]\d{1,2}[.-]\d{4}")
NAME_WORD = r"[A-Z][a-z'’-]+"
FURTHER = rf"(?:[ \t]+{NAME_WORD}){{0,2}}"
NAMES = (
    # After an explicit cue the name may be typed in any case.
    re.compile(rf"\b((?i:my name is|name\s*:)\s*)[A-Za-z][A-Za-z'’-]*\b(?!-){FURTHER}"),
    re.compile(rf"\b((?i:this is|i am|i['’]m|mr|mrs|ms|dr)\.?[ \t]+){NAME_WORD}{FURTHER}"),
    # A sign-off at the very end of the report.
    re.compile(rf"\b((?i:regards|thanks|thank you)[,\s-]+){NAME_WORD}{FURTHER}(?=[\s.]*$)"),
)


class IntakeError(ValueError):
    pass


def mask(text):
    """Return (masked text, number of items masked). Names are only found after a cue."""
    count = 0

    def phone(match):
        nonlocal count
        found = match.group()
        if not 8 <= sum(c.isdigit() for c in found) <= 15 or DATE.search(found):
            return found
        count += 1
        return "[phone]"

    text, emails = EMAIL.subn("[email]", text)
    text = PHONE.sub(phone, text)
    count += emails
    for pattern in NAMES:
        text, names = pattern.subn(r"\1[name]", text)
        count += names
    return text, count


def check_report(report_text, account_id, reported_at):
    """Return the cleaned account ID, or raise IntakeError."""
    if not isinstance(report_text, str) or not report_text.strip():
        raise IntakeError("the report text is empty")
    if len(report_text) > MAX_REPORT_CHARS:
        raise IntakeError(f"the report text is over {MAX_REPORT_CHARS} characters")
    try:
        datetime.fromisoformat(reported_at)
    except (TypeError, ValueError):
        raise IntakeError("the report time must look like 2026-11-12T18:40") from None
    account_id = (account_id or "").strip().upper()
    if account_id and not re.fullmatch(ID_FORMATS["account_id"], account_id):
        raise IntakeError("the account ID must be ACC- followed by 5 digits")
    return account_id or None


def check_image(image):
    path = Path(image)
    if not path.is_file():
        raise IntakeError("the image file does not exist")
    if path.stat().st_size > MAX_IMAGE_BYTES:
        raise IntakeError("the image is over 10 MB")
    try:
        with Image.open(path) as opened:
            kind = opened.format
            opened.verify()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise IntakeError("the image cannot be read") from None
    if kind not in IMAGE_FORMATS:
        raise IntakeError("the image must be PNG or JPEG")


def intake(report_text, reported_at, account_id=None, image=None, observe=vision.observe):
    """The checked and masked start of a case. A failed image reading leaves observation None."""
    account_id = check_report(report_text, account_id, reported_at)
    seen = {"image": None, "observation": None, "error": None, "attempts": []}
    if image:
        check_image(image)
        seen = observe(image)
    # Scan before masking, so masking can never hide a hazard word.
    assessment = hazard.assess(report_text, seen["observation"])
    masked, count = mask(report_text)
    return {"report_text": masked, "masked_items": count, "account_id": account_id,
            "reported_at": reported_at, "image": seen["image"],
            "observation": seen["observation"], "image_error": seen["error"],
            "image_attempts": seen["attempts"], "hazard": assessment}
