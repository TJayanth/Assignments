# Deployment and handover note

How another person runs and maintains the application. Setup and configuration are in the [README](../README.md). All data is synthetic and every work order is simulated.

## Ownership and access

| | |
|---|---|
| Owner | Jayanth Thyagarajan (student) |
| Repository | `github.com/TJayanth/Assignments`, branch `feature/capstone-2` |
| Intended user | A control-room operator who reviews each brief |
| Sign-in | None. Anyone who can use the machine can act as reviewer, and no reviewer identity is recorded |
| Network | The screen listens on `127.0.0.1` only. In use, the application calls only the Ollama server named in `config.toml` |
| Accounts and keys | None |
| MCP server | Optional (`scripts/run_mcp.py`), stdio only. Any program that can start it can read all the records; see [`TOOLS.md`](TOOLS.md#mcp-server) |

## Dependencies

| Dependency | Version | If it is missing or changes |
|---|---|---|
| Python packages | Direct ones pinned in `requirements.txt`; theirs are not | Install fails or behaviour changes. Run the tests after any upgrade |
| Ollama | Tested with 0.40.26 | No model runs |
| Three models | IDs in the README | Results may differ from the evaluation if a tag is republished |
| Two public documents | URL and checksum in `data/documents/sources.json` | `build_index.py` stops. Put a saved copy in `generated/documents/`, so keep one |

## Where information is kept

| Path | Holds | Personal data | If lost |
|---|---|---|---|
| `generated/ops.db` | Synthetic network and operational records | None | Run `generate_data.py` again |
| `generated/chroma/` | Document index | None | Run `build_index.py` again |
| `generated/cases/` | One folder per case: state, trace, photo | Masked report, account ID, the photo as uploaded | Cannot be rebuilt |
| `generated/memory.db` | Reviewer decisions and comments | Masked comments | Cannot be rebuilt |

Files are not encrypted and nothing deletes them. Gradio's temporary copy of an upload is cleared hourly.

## Daily running

1. Check that Ollama answers: `curl http://localhost:11434/api/version`.
2. Start the screen: `.venv/Scripts/python scripts/run_app.py`, then open `http://127.0.0.1:7860`.
3. Stop it with Ctrl+C. Case files and memory stay on disk.

Back up `generated/cases/` and `generated/memory.db` while the screen is stopped.

## Monitoring

There is no dashboard or alerting. Each case has a `trace.jsonl` with one event per line, and unexpected errors are printed in the window running the screen.

| In the trace | Means | Worry when |
|---|---|---|
| `status_change` with its `reason` | Why the case paused, finished or escalated | Many read "failed its checks twice" |
| `model_failure`, `no_draft` | The model did not answer usably | Any: check Ollama |
| `time_limit`, `tool_call_limit`, `context_limit` | A limit stopped the investigation | They become frequent |
| `retry`, `retry_limit` | A record or document source was unavailable | Any `retry_limit` |
| `output_cut_off`, `output_limit` | The model ran out of reply room | `output_limit`: the brief may be incomplete |
| `brief_rejected`, `verification_failed` | The brief broke a rule | A rising share of cases |
| `hazard_rule` | The safety rule acted | Review every one |
| `review_decision` | What the operator decided | Rejections or change requests rise |

Count these across all saved cases:

```
.venv/Scripts/python -c "import collections,json,pathlib; print(collections.Counter(e.get('control') or e['event'] for p in pathlib.Path('generated/cases').rglob('trace.jsonl') for e in map(json.loads, p.read_text(encoding='utf-8').splitlines()) if e['event'] in ('control_triggered', 'review_decision')))"
```

Run time per case is in the `usage` field of each `draft_produced` event.

## Failures and recovery

| Symptom | Cause | Recovery |
|---|---|---|
| Case escalated, "the model call failed twice" | Ollama stopped, or a model is not pulled. A hazard in the report text is still escalated at P1 | Start Ollama, check `ollama list`, submit the report again |
| Gap: the photo could not be read | Image model failed | As above, or send a clearer photo |
| Gap: `retrieve_documents` stayed unavailable | Index missing, or the embedding model is not available | Run `build_index.py`, check `ollama list` |
| Screen does not start, database missing | `ops.db` not built | Run `generate_data.py` |
| Screen does not start, port in use | Another copy is running | Stop it, or use `--port` |
| An MCP client cannot start the server | Database missing, report time wrong, or a relative path | Run the client's command by hand: the message is printed. Use full paths |
| `build_index.py` reports a checksum difference | The publisher changed the file | Use the saved copy. A new edition needs a new checksum and a new evaluation |
| Cases are much slower than usual | The model is partly on the CPU | Close other programs using the GPU; `curl http://localhost:11434/api/ps` shows how much is on it |
| Page reloaded, case gone | The screen holds one case and has no list | Files are in `generated/cases/app/`; submit the report again to review it |
| Stopped during an investigation | The case stays `investigating` | The screen cannot resume it: submit the report again |
| Wrong reviewer history affects drafts | An entry in `memory.db` | Delete the file to start with no history (all history is lost) |

## Maintaining it

| Change | Do |
|---|---|
| A model | Edit `config.toml`, pull it, run the tests and the evaluation. The image step assumes a model that reasons before answering |
| A triage rule | Change `data/triage_rules.md` and `src/triage/verify.py` together, then rerun the evaluation |
| A procedure or public document | Edit `data/documents/`, run `build_index.py`, check the thresholds against `docs/TOOLS.md` |
| A hazard word | Edit `data/hazard_keywords.json`, run the tests |
| A tool or limit | Change the code and its test; see `docs/TOOLS.md` |

The saved results in `docs/results/` describe the code at the time of each run. Write reruns to new files.

## What remains before a workplace pilot

| Area | Today | Needed |
|---|---|---|
| Accuracy | 4 of 10 test cases; all three customer replies failed in the first run | Work through the error analysis, then measure on new, unseen reports |
| Speed | Median 325 s per turn, one model run at a time | Larger hardware or a faster model, and a queue |
| Live data | A generated SQLite database | Read-only adapters to outage, meter and work-order systems; a server database for shared use |
| Work orders | Simulated | Integration that creates one order per approval |
| Access | No sign-in | Sign-in, roles, reviewer identity, an audit record that cannot be edited |
| Privacy | Pattern-based masking; photos unmasked; no retention rule | Better masking, photo handling, encryption, retention and deletion |
| Documents | Synthetic procedures and two public documents | The utility's approved procedures, with an owner for updates |
| Inputs | English text; rendered meter images | Real meter photos tested; other languages if customers use them |
| Hazards | Word list that ignores negation, plus the image step | Review by the utility's safety staff; hazard calls must not wait for this system |
| Operations | No case list, alerting or safe concurrent writing | Case queue, monitoring, locking, automatic backup |
| Rollout | Not used by any operator | A shadow period: operators work as today and briefs are compared |
