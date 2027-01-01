"""The one place that calls the local Ollama chat model."""
import json
import urllib.error
import urllib.request

from triage.config import SETTINGS

CHAT_URL = SETTINGS["ollama_url"] + "/api/chat"
AGENT_MODEL = SETTINGS["agent_model"]
AGENT_OPTIONS = {"num_ctx": 8192, "num_predict": 2048, "temperature": 0, "seed": 42}


class ModelError(Exception):
    pass


def generate(messages, tools=None, schema=None, timeout=300):
    """The agent's model call. Changing the agent's backend means changing only this."""
    return chat(AGENT_MODEL, messages, think=False, options=AGENT_OPTIONS, tools=tools,
                schema=schema, timeout=timeout)


def chat(model, messages, *, think, options, tools=None, schema=None, timeout=1500):
    """Return Ollama's response. schema, if given, constrains the reply to that JSON shape."""
    body = {"model": model, "messages": messages, "think": think, "options": options,
            "stream": False}
    if tools:
        body["tools"] = tools
    if schema:
        body["format"] = schema
    request = urllib.request.Request(CHAT_URL, json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")[:300]
        raise ModelError(f"HTTP {error.code}: {detail}") from error
    except (OSError, ValueError) as error:
        raise ModelError(str(error)) from error
