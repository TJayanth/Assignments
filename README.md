# Outage and fault report triage agent

Capstone II, Energy / Utilities. Jayanth Thyagarajan.

An assistant for a power distribution control room. It reads a customer's report and, if given, a photo of the meter or the scene, checks them against network, outage, telemetry and work-order records, and prepares a brief with its evidence for an operator to approve, change, reject or escalate. It runs fully on one machine through [Ollama](https://ollama.com).

**All records are synthetic and every work order is simulated.** This is coursework, not a system for real dispatch.

| Read | For |
|---|---|
| [`docs/DEMO.md`](docs/DEMO.md) | Three worked scenarios with traces, design choices, diagrams |
| [`docs/EVALUATION.md`](docs/EVALUATION.md) | Baseline comparison, results, error analysis, limitations |
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Running, maintaining and recovering it; what a pilot needs |
| [`docs/TOOLS.md`](docs/TOOLS.md) | Each tool's inputs, outputs and failure responses |
| [`docs/decisions.md`](docs/decisions.md) | The numbered design decisions the other documents cite |
| [`docs/PORTFOLIO.md`](docs/PORTFOLIO.md) | One-page summary |

## What you need

| | Tested with |
|---|---|
| Operating system | Windows 11. Other systems are untested |
| Python | 3.13.9 |
| Ollama | 0.40.26 |
| Hardware | Laptop, RTX 3060 (6 GB), 15 GB RAM |
| Disk | About 6 GB for the models and 0.6 GB for the Python packages |
| Internet | For setup only: packages, models and two public documents |

## Setup

Run these from the repository root. On Linux or macOS use `.venv/bin/python` in place of `.venv/Scripts/python`.

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt

ollama pull qwen3:4b
ollama pull qwen3-vl:4b
ollama pull nomic-embed-text

.venv/Scripts/python scripts/generate_data.py
.venv/Scripts/python scripts/build_index.py
```

- Ollama must be running (`ollama serve`, or the desktop app). If `ollama` is not found on Windows, it is usually in `%LOCALAPPDATA%\Programs\Ollama`.
- `generate_data.py` builds `generated/ops.db` and draws the meter and dashboard images in `generated/images/`. The same seed gives the same data.
- `build_index.py` downloads the two public documents listed in `data/documents/sources.json`, checks each against a recorded checksum, and indexes them with the four synthetic procedures.

Check the installation:

```
.venv/Scripts/python -m unittest discover -s tests
```

The tests use scripted model replies, so they do not measure the models. Those that search the real index are skipped if it has not been built or Ollama is not running.

## Run

Reviewer screen, on this machine only:

```
.venv/Scripts/python scripts/run_app.py
```

Open `http://127.0.0.1:7860`. One case takes a few minutes. `--port` changes the port.

One evaluation case without the screen:

```
.venv/Scripts/python scripts/run_agent.py --case C27
```

Optional: the four record lookups are also an MCP server on stdio. An MCP client starts this command itself, so give it full paths to Python and the script:

```
.venv/Scripts/python scripts/run_mcp.py --reported-at 2026-11-12T18:40
```

It does not apply the agent's check that an ID has been seen in the case. See [`docs/TOOLS.md`](docs/TOOLS.md#mcp-server).

## Sample inputs

The records are for 2026-11-12. Enter these on the screen:

| Try | Report | Reported at | Photo | Recorded result |
|---|---|---|---|---|
| Restored record, meter still off | `No power at my house since 18:10.` | `2026-11-12T18:40` | `generated/images/C01.png` | `nested_outage`, P2, crew dispatch |
| Missing meter ID | `No electricity since this afternoon.` | `2026-11-12T17:15` | none | Asks for the meter ID. Reply: `It is meter MTR-33917. The whole lane is still dark.` |
| Hazard | `Lights keep flickering, please check the pole outside.` | `2026-11-12T19:10` | `data/photos/photo_01.jpg` | Escalated, P1, emergency dispatch |

Model output varies between runs, so wording and sometimes the result differ. All 30 cases, with their expected outcomes, are in `data/cases.json`.

## Configuration

`config.toml` holds what another installation may need to change. It is read at start-up; a misspelt name is an error.

| Setting | Default | Note |
|---|---|---|
| `ollama_url` | `http://localhost:11434` | Reports, photos and record data are sent here |
| `agent_model` | `qwen3:4b` | Must support tool calls and JSON-schema replies |
| `image_model` | `qwen3-vl:4b` | Must accept images. Also used by the baseline |
| `embed_model` | `nomic-embed-text` | After a change, run `build_index.py` again. The text prefixes and score thresholds were chosen for this model |

The measured results apply to these models only:

| Model | Ollama ID |
|---|---|
| `qwen3:4b` | `359d7dd4bcda` |
| `qwen3-vl:4b` | `a1b29c246319` |
| `nomic-embed-text` | `0a109f422b47` |

Rules, limits and thresholds are fixed in code, so that a change to them is visible in version control:

| What | Where |
|---|---|
| Context sizes, output limits, seeds | `src/triage/llm.py`, `vision.py`, `baseline.py` |
| 8 tool calls, 2 retries, 600 s per case | `src/triage/agent.py` |
| Retrieval score thresholds and result counts | `src/triage/retrieval.py` |
| Input limits and masking | `src/triage/intake.py` |
| Triage rules | `data/triage_rules.md` (given to the model) and `src/triage/verify.py` (enforced) |
| Hazard words | `data/hazard_keywords.json` |

## Evaluation

```
.venv/Scripts/python scripts/evaluate.py --split dev test
```

This takes several hours. It writes to `generated/eval/` and skips cases already saved there. First turn with image, cases right on status, classification, priority, work order and evidence:

| Set | Baseline (one model call) | Agent |
|---|---|---|
| Development (20) | 5 | 10, and 14 after a later fix |
| Test (10) | 0 | 4, run before the fix and not rerun |

The fix has code set the priority, so priority figures after it must not be compared with the baseline's. Details are in [`docs/EVALUATION.md`](docs/EVALUATION.md).

## Limitations

- **Accuracy.** The agent got 4 of 10 test cases fully right, and all three customer replies failed in the first evaluation run.
- **Speed.** The median was 325 s per turn on the hardware above, too slow for a live queue.
- **Data.** Meters, records and procedures are synthetic. Real meter photos have not been tested.
- **Test set.** The rules, procedures and hazard words were written after the test cases had been read, so those cases are not fully unseen.
- **Privacy.** Names are masked only after a cue such as "my name is". Street addresses and anything personal inside a photo are not masked.
- **Meter IDs.** Only a full ID such as `MTR-33917` is recognised.
- **Explanation text.** It is not checked and can disagree with the brief; a note is added when it states a different priority.
- **Screen.** No login, no reviewer identity and no case list: reloading the page loses the case on screen.

## Changes needed for a workplace pilot

- Read-only adapters to the utility's outage, meter and work-order systems in place of the synthetic database.
- Sign-in, roles and a reviewer identity on every decision.
- The utility's own procedures and current regulations, with a retention and deletion policy for case files.
- Better accuracy and speed, shown on a new set of real, anonymised reports that played no part in the design.
- A shadow period in which operators work as today and the briefs are only compared.

The full list is in [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

## Layout

| Folder | Holds |
|---|---|
| `src/triage/` | The application. Nothing outside `ui.py` depends on the screen |
| `scripts/` | Data, index, run and evaluation commands |
| `data/` | Cases, triage rules, hazard words, procedures, photos |
| `tests/` | Unit tests |
| `docs/` | Reports, diagrams and saved results |
| `generated/` | Database, images, index and case files. Not committed |

The saved traces in `docs/results/` contain image paths from the machine that produced them. They are kept as recorded.

## Sources and credits

- Public documents, downloaded at setup and not redistributed: U.S. Department of Energy, *Advanced Metering Infrastructure and Customer Systems* (2016), and the Central Electricity Authority, India, *Measures relating to Safety and Electric Supply Regulations* (2023). Links are in `data/documents/sources.json`.
- Photos from Wikimedia Commons, resized and renamed: Famartin (`photo_01`, CC BY-SA 4.0), Biswarup Ganguly (`photo_02`, CC BY 3.0), ChristiaanPR (`photo_03`, CC BY-SA 4.0), Ericamack1986 (`photo_04`, CC BY-SA 4.0). Titles and links are in `data/photos/sources.json`.
