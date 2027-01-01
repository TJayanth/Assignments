"""The Gradio screen over the review flow. What it does is in review.py; this only shows it."""
import html
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait

import gradio as gr
from PIL import Image

from triage import review, verify
from triage.case import Case
from triage.intake import MAX_REPORT_CHARS
from triage.memory import MAX_COMMENT

BUTTONS = {"approve": "Approve", "request_changes": "Request changes", "reject": "Reject",
           "escalate": "Escalate"}
MARKUP = re.compile(r"([\\`*_\[\]()#+!|~$-])")
# Markdown links bare addresses by itself; one character written as an entity stops that.
BARE_LINK = re.compile(r":(?=//)|(?<=www)\.|@", re.IGNORECASE)
EVIDENCE_HEADERS = ["Evidence", "Trace line", "From", "What it holds"]
# The telemetry reading list would fill the table; the latest reading and power events stay.
LEFT_TO_THE_TRACE = ("recent_events", "reporting_interval_minutes")


def plain(text):
    """Text from a customer or a model, shown so that it cannot add links, images or markup."""
    escaped = MARKUP.sub(r"\\\1", html.escape(" ".join(str(text).split()), quote=False))
    return BARE_LINK.sub(lambda found: f"&#{ord(found[0])};", escaped)


def listed(title, items):
    return f"**{title}**\n\n" + "\n".join(f"- {plain(item)}" for item in items)


def brief_text(case):
    state, brief = case.state, case.state["draft"]
    parts = [f"### Case {state['case_id']}: {state['status'].replace('_', ' ')}"]
    if state["hazard"]["hazard"]:
        parts.append("**HAZARD. The safety rule escalates this case.**")
    if brief:
        row = [plain(brief[key] or "not set")
               for key in ("classification", "priority", "action", "target")]
        parts.append("| Classification | Priority | Work order | Meter |\n|---|---|---|---|\n"
                     f"| {' | '.join(row)} |")
        parts.append(plain(brief["explanation"]))
        if brief.get("priority_note"):
            parts.append(f"**Note:** {plain(brief['priority_note'])}")
        # The model can write "null" or "none" as text where it has no question.
        for title, items in (("Question for the customer", verify.real_gaps([brief["question"]])),
                             ("Could not check", brief["gaps"]),
                             ("Failed checks", brief["failed_checks"])):
            if any(items):
                parts.append(listed(title, items))
    parts.append(listed("Report, as stored", [given["report_text"] for given in state["inputs"]]))
    readings = [", ".join(f"{key}: {value}" for key, value in given["observation"].items())
                for given in state["inputs"] if given["observation"]]
    if readings:
        parts.append(listed("Photo reading", readings))
    decisions = [f"{e['decision']}: {e['comment']}" if e["comment"] else e["decision"]
                 for e in review.events(case.folder) if e["event"] == "review_decision"]
    if decisions:
        parts.append(listed("Reviewer decisions", decisions))
    return "\n\n".join(parts)


def payload_text(case):
    proposal = case.state["proposal"]
    return json.dumps(proposal, indent=2, ensure_ascii=False) if proposal else "No work order."


def evidence_rows(case):
    def shown(value):
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)

    rows = [[item["id"], item["trace_line"], item["source"],
             "; ".join(f"{key}: {shown(value)}" for key, value in item["detail"].items()
                       if key not in LEFT_TO_THE_TRACE)]
            for item in review.evidence(case)]
    return gr.update(value=rows or [[""] * len(EVIDENCE_HEADERS)])


def photo(case):
    paths = [given["image"] for given in case.state["inputs"] if given["image"]]
    if not paths:
        return None
    with Image.open(paths[-1]) as opened:
        return opened.copy()


def outcome(case):
    """One line on where the case stands."""
    status, actions = case.state["status"], review.allowed(case)
    if status == "awaiting_clarification":
        return "Ask the customer the question below, then enter the reply."
    if status == "closed":
        done = any(e.get("control") == "simulated_execution" for e in review.events(case.folder))
        return "Case closed. The work order was executed (simulated)." if done else \
            "Case closed. No work order was executed."
    if "approve" not in actions:
        return "The investigation stopped, so this brief cannot be approved."
    return f"Ready for review ({status.replace('_', ' ')})."


def progress(label, started, folder):
    step = ""
    if folder:
        last = review.events(folder)[-1]
        name = last.get("tool") or last.get("control") or ""
        step = f" Last step: {last['event']} {name}".rstrip().replace("_", " ") + "."
    return f"**{label}...** {int(time.monotonic() - started)} s.{step}"


def build(desk, date):
    """date is the day the synthetic records are for; reports default to it."""
    pool = ThreadPoolExecutor(1)  # one model run at a time on this GPU

    # Uploaded photos are dropped from Gradio's cache after an hour; the case has its own copy.
    with gr.Blocks(title="Outage report triage", analytics_enabled=False,
                   delete_cache=(3600, 3600)) as screen:
        folder = gr.State(None)
        gr.Markdown("## Outage report triage\nSynthetic data. Every work order is simulated.")
        status = gr.Markdown("Enter a report. A case takes a few minutes.")
        with gr.Row():
            with gr.Column(scale=1):
                report = gr.Textbox(label="Customer report", lines=4,
                                    max_length=MAX_REPORT_CHARS)
                reported_at = gr.Textbox(label="Reported at", value=f"{date}T18:40")
                account = gr.Textbox(label="Account ID (optional)")
                upload = gr.Image(label="Photo (optional, PNG or JPEG)", type="filepath",
                                  image_mode=None, sources=["upload"], height=240)
                submit = gr.Button("Check report", variant="primary")
                with gr.Group(visible=False) as reply_box:
                    reply_text = gr.Textbox(label="Customer reply", lines=2,
                                            max_length=MAX_REPORT_CHARS)
                    reply_photo = gr.Image(label="Reply photo (optional)", type="filepath",
                                           image_mode=None, sources=["upload"], height=200)
                    send = gr.Button("Send reply", variant="primary")
            with gr.Column(scale=2):
                brief = gr.Markdown(latex_delimiters=[])
                payload = gr.Code(label="Work order: the exact payload", language="json",
                                  interactive=False, wrap_lines=True)
                comment = gr.Textbox(label="Comment (required to request changes or reject)",
                                     lines=2, max_length=MAX_COMMENT)
                with gr.Row():
                    buttons = {name: gr.Button(label, interactive=False,
                                               variant="primary" if name == "approve"
                                               else "secondary")
                               for name, label in BUTTONS.items()}
                evidence = gr.Dataframe(headers=EVIDENCE_HEADERS, label="Evidence", wrap=True,
                                        interactive=False,
                                        column_widths=["18%", "10%", "18%", "54%"])
                with gr.Accordion("Photo on the case", open=False):
                    seen = gr.Image(show_label=False, interactive=False, height=360)
                with gr.Accordion("Trace", open=False):
                    trace = gr.JSON(show_label=False)

        outputs = [folder, status, brief, payload, evidence, seen, trace, reply_box, comment,
                   reply_text, reply_photo, submit, send, *buttons.values()]

        def shown(case, message):
            actions = review.allowed(case)
            return {folder: str(case.folder), status: message, brief: brief_text(case),
                    payload: payload_text(case), evidence: evidence_rows(case),
                    seen: photo(case), trace: review.events(case.folder),
                    reply_box: gr.update(visible=case.state["status"] == "awaiting_clarification"),
                    submit: gr.update(interactive=True), send: gr.update(interactive=True),
                    **{button: gr.update(interactive=name in actions)
                       for name, button in buttons.items()}}

        def busy(message):
            return {status: message, **{button: gr.update(interactive=False)
                                        for button in (submit, send, *buttons.values())}}

        def refused(case_folder, message):
            """Say why nothing happened, and leave the case on screen usable."""
            if case_folder:
                return shown(Case.load(case_folder), message)
            return {status: message, submit: gr.update(interactive=True)}

        def watch(label, job, case_folder=None):
            """Run a slow job, reporting progress until it is done, and return its result."""
            future, started = pool.submit(job), time.monotonic()
            while not wait([future], timeout=1).done:
                yield {status: progress(label, started, case_folder)}
            return future.result()

        def investigate(case):
            yield {**shown(case, ""), **busy("**Investigating...**")}
            try:
                yield from watch("Investigating", lambda: desk.investigate(case), case.folder)
            except Exception as error:  # the screen must come back whatever failed
                logging.exception("the run failed")
                yield shown(Case.load(case.folder), f"The run failed: {plain(error)}")
                return
            yield shown(case, outcome(case))

        def check(case_folder, text, when, account_id, image):
            yield busy("**Checking the report...**")
            try:
                case = yield from watch("Reading the photo" if image else "Checking the report",
                                        lambda: desk.open(text, when, account_id, image))
            except ValueError as error:
                yield refused(case_folder, f"Not accepted: {plain(error)}")
                return
            yield from investigate(case)

        def answer(case_folder, text, image):
            case = Case.load(case_folder)
            yield busy("**Checking the reply...**")
            try:
                yield from watch("Reading the reply", lambda: desk.reply(case, text, image))
            except ValueError as error:
                yield refused(case_folder, f"Not accepted: {plain(error)}")
                return
            yield {reply_text: "", reply_photo: None}
            yield from investigate(case)

        def decide(decision):
            def handler(case_folder, text):
                case = Case.load(case_folder)
                try:
                    desk.decide(case, decision, text)
                except ValueError as error:
                    yield refused(case_folder, f"Not recorded: {plain(error)}")
                    return
                yield {comment: ""}
                if decision == "request_changes":
                    yield from investigate(case)
                else:
                    yield shown(case, outcome(case))
            return handler

        model = {"concurrency_id": "model", "show_progress": "hidden"}
        submit.click(check, [folder, report, reported_at, account, upload], outputs, **model)
        send.click(answer, [folder, reply_text, reply_photo], outputs, **model)
        for name, button in buttons.items():
            options = model if name == "request_changes" else {"show_progress": "hidden"}
            button.click(decide(name), [folder, comment], outputs, **options)
    return screen
