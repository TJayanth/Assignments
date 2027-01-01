# Demonstration

Three scenarios, each with its output and trace, then the design choices and the figures. All data is synthetic and every work order is simulated. Models run locally (`qwen3-vl:4b` for the photo, `qwen3:4b` for the agent).

| Scenario | Case | Run from | Result against `data/cases.json` |
|---|---|---|---|
| 1. Successful run | C01 (development) | Reviewer screen | As expected |
| 2. Clarification and human intervention | C07 (development) | Reviewer screen | Question as expected; after the reply, classification, priority and work order as expected, status `escalated` instead of `awaiting_review` |
| 3. A failure changes the path | C28 (test, **a rerun, not unseen**) | `scripts/run_agent.py` | Path changed and no work order, but `new_fault` instead of `unverified` and `escalated` instead of `awaiting_review` |

The runs were recorded on 2027-01-01. Trace line numbers below are the `seq` field. Screen runs used a new, empty `memory.db`, and were driven by browser automation: the reviewer's clicks and the customer's reply were scripted by the coding assistant standing in for the operator. Times are wall time between trace events; runs vary between attempts.

## 1. Successful run: restored record, silent meter

**Input:** "No power at my house since 18:10.", reported 18:40, with a meter photo.

**Output** ([ready for review](demo/c01_review.png), [after approval](demo/c01_approved.png)):

| Classification | Priority | Work order | Meter | Status |
|---|---|---|---|---|
| nested_outage | P2 | dispatch_crew | MTR-48213 | awaiting_review, then closed on approval |

Evidence cited: `telemetry:MTR-48213`, `doc:E-04`, `OUT-901`, `WO-5001`.

> The meter (MTR-48213) shows a display code E-04, which indicates the meter lost supply after being restored (per procedure doc:E-04). The outage record for transformer TX-221 shows a restored status at 17:55, but the meter's telemetry shows it went off again at 18:09. There is no open work order for this meter, so a crew dispatch is proposed.

**Trace** ([`results/t18_trace_C01.jsonl`](results/t18_trace_C01.jsonl)):

| Line | What happened |
|---|---|
| 2 | Photo read: MTR-48213, code E-04 (130 s) |
| 4 | `get_meter_telemetry`: meter not supplied |
| 7 | Model reply cut off at the output limit |
| 8 | `retrieve_documents("E-04")`: passage `doc:E-04` |
| 11 | `get_asset_topology`: TX-221, feeder F-17 |
| 14 | `query_outage_records(TX-221)`: OUT-901, restored |
| 17 | `get_work_orders(TX-221)`: WO-5001, none open |
| 20 | Control: repeated call refused |
| 21 | `propose_work_order` without a meter ID: refused |
| 24 | `propose_work_order` with the meter ID: accepted, awaiting approval |
| 28 | Status `awaiting_review` (investigation about 260 s) |
| 29 to 31 | Reviewer approves, work order executed (simulated), case closed |

**The record conflict leading to a lookup.** In this run the model asked for telemetry before it had seen the restored record. The other order, where the restored record comes first and telemetry is checked next, is in [`results/t15_trace_C01.jsonl`](results/t15_trace_C01.jsonl) (same case through the screen, earlier code): line 10 returns the restored outage and line 11 requests `get_meter_telemetry`. The model chooses the order, so it differs between runs.

**First attempt** ([screen](demo/c01_attempt1.png), [`results/t18_trace_C01_attempt1.jsonl`](results/t18_trace_C01_attempt1.jsonl)): same decision, but the screen printed "Question for the customer: null" because the model wrote the word `null` as text. The screen now hides that; the saved brief and the agent are unchanged.

## 2. Clarification, then human intervention

**Input:** "No electricity since this afternoon.", reported 17:15, no photo, no account ID.

**First output** ([screen](demo/c07_question.png)): status `awaiting_clarification`, question "Can you provide your meter ID?". No lookup ran, because there was no ID to look up. The screen also said the model ran out of output room twice.

**Reply:** "It is meter MTR-33917. The whole lane is still dark."

**Second output** ([ready for review](demo/c07_review.png), [after approval](demo/c07_approved.png)):

| Classification | Priority | Work order | Meter | Status |
|---|---|---|---|---|
| new_fault | P2 | dispatch_crew | MTR-33917 | escalated, then closed on approval |

The screen listed a failed check: three cited items (`get_asset_topology:TX-209` and two like it) are tool names, not evidence from the case. It also showed a gap (no meter ID for the rest of the lane) and a further question for the customer.

**Trace** ([`results/t18_trace_C07.jsonl`](results/t18_trace_C07.jsonl)):

| Line | What happened |
|---|---|
| 3, 4 | Model reply cut off, then output limit |
| 6 | Status `awaiting_clarification` (about 60 s) |
| 7, 8 | Reply received, status back to `investigating` |
| 9, 12, 15, 18 | Telemetry (not supplied), topology (TX-209), outages (none), work orders (none open) |
| 21 | `propose_work_order` without a meter ID: refused |
| 24 | Accepted with the meter ID |
| 27 | Control: first brief rejected and sent back |
| 28 | Control: verification failed again (invalid evidence IDs) |
| 30 | Status `escalated`: "the brief failed its checks twice" (about 130 s after the reply) |
| 31 to 33 | Reviewer approves, work order executed (simulated), case closed |

A person is needed twice: to relay the question, and to review a brief the code would not pass. Approve was chosen because the records support the dispatch; reject, request changes and escalate were also available.

For a path changed by reviewer feedback instead, see [`results/t14_trace_C23.jsonl`](results/t14_trace_C23.jsonl) (request changes, then a different brief).

## 3. A source fails and the path changes

**Input:** "We have had no power for an hour.", reported 15:20, with a meter photo. The case makes `query_outage_records` fail every time. `scripts/run_app.py` has no failure switch, so this was run headless:

```
.venv/Scripts/python scripts/run_agent.py --case C28 --out generated/demo/c28.jsonl
```

**Output** ([`results/t18_run_C28.jsonl`](results/t18_run_C28.jsonl)):

| Classification | Priority | Work order | Status |
|---|---|---|---|
| new_fault (expected `unverified`) | P2 | none | escalated (expected `awaiting_review`) |

Gap reported: `query_outage_records stayed unavailable after 2 retries.` Failed check: with that source unavailable the classification must be `unverified`.

**Trace** ([`results/t18_trace_C28.jsonl`](results/t18_trace_C28.jsonl)):

| Line | What happened |
|---|---|
| 2 | Photo read: MTR-85621 (150 s) |
| 4, 7 | Telemetry and topology succeed |
| 10 to 21 | `query_outage_records(TX-233)` fails, is retried twice, then the retry limit |
| 22 | Control: brief rejected and sent back |
| 23 | Path changes: the model now calls `get_work_orders` |
| 26 | Control: verification fails on the classification |
| 27 | Code replaces the drafted P3 with P2 |
| 29 | Status `escalated` (investigation about 230 s) |

**What went wrong.** The model kept `new_fault` although the check told it why that was not allowed, and its explanation says "supplied (supplied: false)". The controls held: no work order, the gap is stated and the case is escalated. In the T16 evaluation run the same case gave `unverified` and `awaiting_review`; the cause of the difference was not investigated.

**An invalid attempt.** The first C28 rerun was given a mistyped `--db` path, so every record lookup failed, not only the outage lookup. It is kept in [`results/t18_trace_C28_wrong_db.jsonl`](results/t18_trace_C28_wrong_db.jsonl) and is not a demo result.

## Design choices

| Choice | Why | Cost or limit |
|---|---|---|
| Single agent, with the photo read by a fixed step before it | One report is one investigation over one case record, with no separate role to hand work to. On a 6 GB GPU the two models load one after the other, and a second agent would add model calls to a case that already takes minutes | One small model both chooses tools and writes the brief |
| Plain Python tool loop, no framework | Argument checks, limits, retries and the trace are in code I can read and test | I maintain the loop |
| Local models only, no hosted fallback | No hosted API key available; weak results are reported as findings | Slow, and weaker than larger models |
| Live records through lookups; documents through retrieval | Records need exact IDs and current values; procedures and regulations are searched by meaning and cited | Thresholds miss some close matches (`TOOLS.md`) |
| Rules enforced in code | The model invents IDs and ignores instructions. Code checks arguments, applies the hazard rule, sets the priority and checks the brief, sending it back once | Priority no longer measures the model; the explanation text is not checked |
| A person approves every work order | Dispatch decisions stay with people | No login and no reviewer identity |
| Memory limited to reviewer decisions and comments | Feedback can change the next draft without carrying customer data forward | Kept per meter and transformer only |

Measured results, the baseline comparison and the error analysis are in [`EVALUATION.md`](EVALUATION.md).

## Figures

These match the implementation and replace the presubmission figures.

- Figure 1a, intake: [`figures/figure1a_intake.png`](figures/figure1a_intake.png)
- Figure 1b, agent, tools and data: [`figures/figure1b_core_tools.png`](figures/figure1b_core_tools.png)
- Figure 1c, verify and review: [`figures/figure1c_review.png`](figures/figure1c_review.png)
- Figure 2, execution flow: [`figures/figure2_execution_flow.png`](figures/figure2_execution_flow.png)

Changes from the presubmission:

- A hazard does not skip the investigation; code overrides the brief at the end (escalated, P1, emergency dispatch).
- There is no separate duty supervisor route; an escalated case is shown on the same screen.
- The model asks the clarification question and code checks it.
- Outage and work-order lookups take a transformer ID.
- Code sets the priority.
- The reviewer can also reject.
- A vendor meter manual was not built.
- The MCP wrapper (`scripts/run_mcp.py`) was built after these figures; the agent does not use it.

Sources are the `.dot` and `.mmd` files beside the images. Render with Graphviz (`dot -Tpng`) and Mermaid CLI (`@mermaid-js/mermaid-cli`), both locally.
