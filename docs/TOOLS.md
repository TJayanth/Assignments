# Tools

The four record lookups are in `src/triage/tools.py`. All are read-only and return a JSON-serialisable dictionary.

```python
records = Records("generated/ops.db", reported_at="2026-11-12T18:40")
```

The application supplies `reported_at` and the database path. The model only supplies the inputs listed below.

## Tools

| Tool | Inputs | Output on success |
|---|---|---|
| `get_asset_topology` | Exactly one of `meter_id`, `account_id` | `meter_id`, `transformer_id`, `feeder_id`, `substation`, `area`; `account_id` if it was the input |
| `query_outage_records` | `transformer_id` | `outages` on the transformer and its feeder, open ones first, at most 5; `total` |
| `get_meter_telemetry` | `meter_id` | `supplied`, `latest`, `minutes_since_latest`, `recent_events` (last 6), `power_events` (last 4 power losses and restorations), `reporting_interval_minutes`, `as_of` |
| `get_work_orders` | `transformer_id` | `work_orders` on the transformer and its feeder, open ones first, at most 5; `total`; `open_work_order_ids` |

- Every successful result has `ok: true`. Fields with no value are left out.
- `supplied` is true when the latest event up to the report time is not a `last_gasp` and is at most 15 minutes old.
- An empty `outages` or `work_orders` list means there is no such record. It is not a failure.

## Failure response

`{"ok": false, "error": "<code>", "message": "<what went wrong>"}`

| Code | When |
|---|---|
| `not_found` | The meter, account or transformer does not exist |
| `invalid_arguments` | `get_asset_topology` was given both IDs or neither |
| `unavailable` | The records could not be read |

A failed lookup never returns an empty list, so a missing source cannot be mistaken for "no outage".

## Document search

`retrieve_documents` is in `src/triage/retrieval.py`. Build the index first with `python scripts/build_index.py` (needs Ollama with `nomic-embed-text`).

```python
result = DocumentIndex().retrieve_documents("notice before a planned power cut")
```

| | |
|---|---|
| Input | `query`: text, at most 200 characters |
| Output | `passages`, each with `cite`, `source`, `text` and, for a search by meaning, `score`; `query` |
| No match | `ok: true`, empty `passages`, and a `message` telling the model not to cite a document |
| Failure | `unavailable`: the index is missing or the documents could not be searched |

- **When it runs:** when the agent calls it, for example to learn what a display code means or what a procedure says.
- **What it searches:** the four synthetic procedures (one passage per section) and the listed DOE and CEA pages (passages of about 600 characters that never cross a page).
- **How passages reach the model:** as the result of its tool call, which is part of the next prompt.
- **Citations:** `doc:<section ID>` for a procedure, `doc:<document>:p<PDF page>` for a public document.
- **Display codes:** a query containing a code such as `E-04` returns only that code's section, or nothing if no section documents it. Embeddings barely tell codes apart.
- **Other queries:** ranked by cosine similarity. At most 2 procedure passages scoring 0.62 or more and 3 public passages scoring 0.68 or more are returned.

### How well the thresholds work

The passage size, result counts and thresholds were chosen from a set of test questions, so results on those questions are regression checks, not a measure of quality. On new questions tried afterwards:

- Both undocumented codes and 4 of 5 unrelated questions returned nothing.
- An unrelated question about an internet bill matched two passages (scores 0.627 and 0.686).
- "What is a last gasp message" returned nothing although the right DOE page ranked first (0.677).
- "Advance notice to consumers before cutting supply" found the procedure but missed CEA page 15 (0.674).

A score shows that a passage is on a similar topic, not that it answers the question. Whether cited passages support the brief's claims is checked in evaluation.

## Work-order proposal

`propose_work_order` is in `src/triage/actions.py`. It is simulated: it never creates a real work order. There is one `Proposals` per case.

```python
proposals = Proposals(records)
validator.call(proposals, "propose_work_order",
               {"action": "dispatch_crew", "priority": "P2",
                "reason": "Supply lost, no open work order", "meter_id": "MTR-48213"})
```

| | |
|---|---|
| Inputs | `action`: `emergency_dispatch`, `dispatch_crew`, `meter_check` or `none`; `priority`: `P1`, `P2` or `P3`; `reason`: text, at most 300 characters; `meter_id`: the target |
| Target | Required for `dispatch_crew` and `meter_check`, not allowed for `none`, optional for `emergency_dispatch` (a hazard may have no known meter) |
| Output | `status: awaiting_approval`, `simulated: true` and the inputs; also kept in `proposals.latest`, where a later accepted proposal replaces it |
| Failures | `invalid_arguments` (target does not fit the action), `not_found` (no such meter), `unavailable` (records could not be read), `not_allowed` (a work order is still open) |

- `dispatch_crew` is refused while the meter's transformer or feeder has an open or in-progress work order, and when that cannot be checked.
- `meter_check` needs the meter to exist in the records.
- `emergency_dispatch` is not checked against the records, so an unreadable database or an open work order cannot block a hazard.
- A failed call leaves the earlier proposal unchanged.
- Whether the action and priority follow the triage rules is not checked here. The agent loop replaces the proposal's priority with the one the rules give (`priority_of` in `src/triage/verify.py`) before review. Approval by a reviewer is task T15.

## Argument validation

`src/triage/validation.py` checks every tool call from the model before it runs. There is one `Validator` per case.

```python
validator = Validator(report_text, account_id)
validator.add_ids(image_observation_text)
result = validator.call(records, "get_meter_telemetry", {"meter_id": "MTR-48213"})
```

A rejected call runs nothing and returns the failure shape above.

| Code | Check |
|---|---|
| `unknown_tool` | The name is one of the listed tools |
| `invalid_arguments` | Arguments are an object with only the listed names; required ones are present; `get_asset_topology` has exactly one ID; each ID is a string in its format (`MTR-` 5 digits, `ACC-` 5 digits, `TX-` 3 digits); `action` and `priority` are listed values; `query` and `reason` are non-empty text within their limits |
| `id_not_seen` | The ID appears in the report text, the account field, an image observation or an earlier successful lookup |

The only correction made is that an empty or null listed argument is treated as not given. `schemas()` gives the tool definitions for the model, built from the same table as the checks. Queries are also parameterised, so an input is only ever used as a value.

These checks confirm where an ID came from, not that it is the right one. A misread meter ID that belongs to another meter would pass, as would the photo's meter when the account points to a different one.

Only the four record lookups can make a new ID usable. IDs that appear in a document or in a proposal's reason never do. Call limits and repeat calls are task T12.

## MCP server

`scripts/run_mcp.py` offers the four record lookups to any [Model Context Protocol](https://modelcontextprotocol.io) client. It is an optional extra: the agent does not use it and calls `Records` directly.

```
.venv/Scripts/python scripts/run_mcp.py --reported-at 2026-11-12T18:40 [--db PATH]
```

| | |
|---|---|
| Transport | stdio only. The client starts the script; no port is opened |
| `--reported-at` | Required, as `YYYY-MM-DDTHH:MM`. Telemetry is read up to this time |
| `--db` | Default `generated/ops.db` in the project folder. A missing file stops the server |
| Tools | The four lookups, with the descriptions and argument schemas above. `retrieve_documents` and `propose_work_order` are not offered |
| Result | The same dictionary as above, as JSON text. A failure is also marked `isError` |

Neither start-up argument can be changed by a tool call.

- **Checks:** tool name, argument names and ID formats, with the codes in [Argument validation](#argument-validation). The server applies them itself, because the SDK's low-level server does not check arguments against the schema. Its high-level `MCPServer` was not used: in version 2.4.1 it accepts an unknown argument and drops it.
- **No `id_not_seen`:** that check compares an ID with one case's report and lookups. A client has no case, so **any well-formed ID can be looked up**.
- **Access:** there is no sign-in. Any program that can start the script can read all the records.
- **Local use:** the server calls nothing over the network, but a client may pass the results to a hosted model.

`tests/test_mcp.py` starts the server as a separate process and calls it with the SDK's client. No other client has been tried.
