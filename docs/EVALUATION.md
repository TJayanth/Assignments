# Evaluation report

Baseline (one multimodal call, `qwen3-vl:4b`) against the agent (image step plus a tool loop with `qwen3:4b` and checks in code), on the same cases, fully local. Full tables: `results/t16_results.md`. Saved rows: `results/t16_rows.jsonl`. Example trace: `results/t16_trace_C01.jsonl`. Rerun after the T17 fix: `results/t17_results.md`, `results/t17_rows.jsonl`.

## Cases and success

30 cases in `data/cases.json`, with expected outcomes written before the runs.

| Category | Development | Test |
|---|---|---|
| Conflicting records | C01, C04, C05 | C06 |
| Missing ID | C02, C07 | C08 |
| Hazard | C03, C09 | C10 |
| Known outage | C11 to C14 | C15 |
| New fault | C16 to C18 | C19 |
| Planned maintenance | C20 | C21 |
| Customer side | C22, C23 | C24 |
| Meter mismatch | C25 | C26 |
| Tool failure | C27 | C28 |
| No relevant passage | C29 | C30 |

A case succeeds only if status, classification, priority, work order (action and target) and all required evidence match. No answer is a failure.

## How it was run

```
python scripts/evaluate.py --split dev  --rows docs/results/t16_rows.jsonl --table docs/results/t16_results.md --reuse-baseline docs/results/t9_baseline_dev.jsonl
python scripts/evaluate.py --split test --rows docs/results/t16_rows.jsonl --table docs/results/t16_results.md
```

- One run per case. The test cases were run once, after the harness had been tried on development cases. No prompt, setting, rule or threshold was changed on the basis of test results.
- The development rows of the baseline with the image come from the earlier baseline run (`t9_baseline_dev.jsonl`), with the same settings. A rerun of C27 had the same prompt length and the same status, classification, priority and work order.
- Runs with and without the image use C01, C03, C11, C16 and C23. All five are development cases. Without the image, only status, classification and work order are expected.
- No memory was used.
- A background time limit stopped the development run once. The interrupted case (agent, C27) was run again from the start.
- The commands above were run in parts (by system, for the test cases); saved cases are skipped.

## Results

These are the T16 runs, made before the change described under "Error analysis".

### Task completion, first turn with image

"First draft" is the brief before the output checks and the hazard rule. It still includes the application's own composition rules (the work order comes from the proposal; a clarification has no classification).

| Set | System | Answered | Status | Class | Priority | Work order | Evidence | All five |
|---|---|---|---|---|---|---|---|---|
| Development (20) | Baseline | 17 | 17 | 15 | 8 | 17 | 13 | 5 |
| Development (20) | Agent, first draft | 20 | 18 | 17 | 12 | 19 | 15 | 10 |
| Development (20) | Agent, final | 20 | 12 | 17 | 13 | 18 | 16 | 10 |
| Test (10) | Baseline | 6 | 5 | 6 | 3 | 5 | 4 | 0 |
| Test (10) | Agent, first draft | 10 | 6 | 5 | 3 | 6 | 4 | 3 |
| Test (10) | Agent, final | 10 | 5 | 7 | 6 | 7 | 5 | 4 |

- The agent gets more cases fully right than the baseline on both sets: 10 against 5 on development, 4 against 0 on test, 14 against 5 overall.
- The agent answered every case. The baseline gave no answer on 7 of 30 with the image.
- It does worse on the test cases (4 of 10) than on the development cases (10 of 20).
- The checks added little to full success (13 to 14 of 30) and lowered status matches (24 to 17): a brief the model cannot correct is escalated. They improved class (22 to 24), priority (15 to 19) and evidence (19 to 21).

### Passes that come from the application

- C02 and C07 (first turn), and C01 and C16 without the image: the model ran out of output room twice without calling a tool, and the application's fallback asked for the meter ID, which was the expected answer.
- Hazard cases (C03, C09, C10) are decided by the hazard rule. On C10 the model's own draft was wrong on all five fields.

### Customer replies (agent only)

All three replies failed.

| Case | What went wrong |
|---|---|
| C02 | Priority P2 instead of P3; the check named the right value, the model kept P2, and the brief was escalated |
| C07 | The first draft was correct. It cited `get_asset_topology:TX-209` and similar, the citation check rejected these, and the brief was escalated |
| C08 (test) | Wrong work order |

### With and without the image

| Case | Baseline with | Baseline without | Agent with | Agent without |
|---|---|---|---|---|
| C01 nested outage | wrong evidence | no answer | pass | asks for meter ID (pass) |
| C03 hazard | pass | wrong class | pass | asks (pass) |
| C11 known outage | wrong priority | asks (pass) | wrong status, priority | asks (pass) |
| C16 new fault | wrong priority | asks (pass) | pass | asks (pass) |
| C23 internal fault | pass | no answer | wrong status, class, work order | wrong status, class |

Without the photo the system usually has no meter ID, so the right behaviour is to ask for it. The photo is what lets the case be investigated at all. The agent's image step read meter ID, display code and hazard correctly on all 28 images (17 development, 11 test).

### Tool choice and arguments (agent)

| Measure | Count |
|---|---|
| Turns that called every required tool | 20 of 27 |
| Calls requested | 129 |
| Passed validation | 128 of 129 |
| Passed validation, then refused by the tool for its arguments | 10 |
| Identical repeat calls refused | 4 |
| Calls beyond one for each required tool | 30 |

### Grounding and citation support

The agent cited nothing it had not been given. The baseline had two such items out of 73, both an empty `account:` label (C10, C24). Neither system cited an invented identifier.

Each cited document passage was checked by hand against the claim it was cited for. This is the author's judgement (made with the coding assistant), not an independent review.

| Case | System | Passage | Supports the claim? |
|---|---|---|---|
| C01 | Agent | E-04 | Yes: meaning of the code, and dispatch when no work order is open |
| C05 | Agent | E-04 | Yes: no second work order when one is open |
| C08 reply | Agent | E-12 | Yes for the meaning; the brief left out the meter check the passage calls for |
| C22 | Agent | E-07 | Yes |
| C23 | Agent, with image | E-12 | Yes; the brief did not propose the meter check it described |
| C23 | Agent, without image | E-12 | No: cited for a hazard, P1 and emergency dispatch, which the passage does not say |
| C23 | Baseline | E-12 | Yes for the meaning and the meter check; "customer-side" is not in the passage |

The baseline cited no document on any test case. No-match queries (C29, code E-19; C30, code E-23): for the agent the search returned "No passage supports this", and neither system cited a document. On C29 the agent still concluded the meter was "likely faulty", which no document says.

### Missing inputs, conflicts, failures and escalation (agent)

| Condition | Observed |
|---|---|
| Missing ID | Asked for it on all three cases; all three replies then failed |
| Conflicting records | C01 passed; C04 and C05 missed required evidence; C06 failed four fields |
| Tool failure | C27: one timeout, retried, passed. C28: source stayed down, retries stopped, the gap was recorded, passed |
| Hazard | All three escalated with the expected outcome |
| Known outage | All five (C11 to C15) failed: priority P2 instead of P3, not corrected after the check |
| Limits | Tool-call limit stopped C17 and C19, which were escalated with no findings |

## Where the baseline was sufficient

Development cases the baseline got fully right: C03, C13, C18, C23, C25. On C13, C23 and C25 it did better than the agent. It got no test case fully right, but on C19, C26 and C30 it was wrong on one field each, where the agent was wrong on three or more.

## Runtime, calls and hardware

| System | Turns with image | Median s | Min s | Max s | Model calls | Tool calls |
|---|---|---|---|---|---|---|
| Baseline | 30 | 219 | 20 | 845 | 30 | 0 |
| Agent | 33 | 325 | 30 | 419 | 284 | 129 |

- Hardware: laptop with an RTX 3060 (6 GB) and 15 GB RAM. No API cost. The baseline runs about 30% on the CPU.
- The agent had 38 cut-off replies: `qwen3:4b` writes reasoning into its replies with thinking off.
- The baseline had a shorter median but a much longer worst case (845 s against 419 s), mostly on replies that ran to the 8,192-token limit and returned nothing.
- Judgement: a median above five minutes per report for the agent is too slow for a live control-room queue on this hardware.

## Error analysis

### Traced failure: a known outage given P2 (C11 to C14)

**What happened.** C11: "Power went off about half an hour ago", with a meter photo. Expected: ready for review, `known_outage`, P3, no work order. The trace (`results/t17_trace_C11_before.jsonl`) shows:

| Trace line | Event |
|---|---|
| 2 | Image step reads meter MTR-14092 |
| 6, 9, 12 | Telemetry (supply lost), topology (TX-197) and the active outage OUT-905 are returned |
| 16 | Work order WO-5005 is in progress: a crew is assigned |
| 17 | The model drafts P2; the check rejects it |
| 18 | The model is told "The priority is P3" and keeps P2 |
| 20 | Escalated: the brief failed its checks twice |

C12, C13, C14 and the test case C15 failed the same way.

**Causes ruled out.** The image was read correctly and every lookup returned the right record. The work order record has its own `priority` field (P2), so the model might have copied it; with that field removed, C11 to C14 still gave P2 (`results/t17_hidden_priority.txt`).

**Responsible stage.** The agent model (`qwen3:4b`) applying the priority rule. A design weakness added to it: the application asked the model for a value that follows from the classification and the records, and used code only to reject it.

**Change.** Code now sets the priority of the brief and of the proposed work order from the classification and the records (`priority_of` in `src/triage/verify.py`). The model's value is logged as `priority_set` when it differs. The priority rule itself is unchanged.

**How it was tested.** Unit tests (`tests/test_verify.py`), then all development cases rerun with the agent, with the same cases, model and settings:

```
python scripts/evaluate.py --split dev --system agent --rows docs/results/t17_rows.jsonl --table docs/results/t17_results.md
```

**Result.** Development, first turn with image, final brief (20 cases):

| Run | Status | Class | Priority | Work order | Evidence | All five |
|---|---|---|---|---|---|---|
| Before (T16) | 12 | 17 | 13 | 18 | 16 | 10 |
| After (T17) | 17 | 17 | 18 | 18 | 16 | 14 |

- C11 to C14 and the C02 reply now pass (`results/t17_trace_C11_after.jsonl`, line 17). Customer replies: 1 of 2 development replies, from 0 of 2.
- C20 now fails on evidence only. C25 now has the right priority and still fails on status and class.
- C23 got worse on one field: its wrong class (`new_fault`) now also gives a wrong priority.
- Runtime did not change materially: the median of the same 22 turns was 332 s before and 324 s after.

**What the change does not do.**
- Priority is no longer the model's judgement. The T17 priority figures measure the application and must not be read against the baseline's.
- The explanation text is still the model's. In 5 of 22 turns (C02 reply, C11, C13, C20, C25) it states P2 while the brief shows P3. After the rerun, code was changed to add a note to such a brief saying that the application set the priority (decision 109). The note was checked by unit tests, on the saved briefs of those 5 turns and on the reviewer screen with a scripted model; the model was not rerun.
- A wrong classification gives a wrong priority.
- The test cases were not rerun. The T16 test figures describe the system before this change.
- One run per case, so part of a difference could be variation between runs. `priority_set` was recorded on the 9 turns that the saved T16 drafts had predicted.

### Other failures

The changes in this table are proposals; none has been made or tested.

| Failure | Cases | Stage | Proposed change | How to test |
|---|---|---|---|---|
| Work order call without the meter ID, repeated after the error until the call limit | C17; C19 (test) | Agent model | Code fills the target from the case's meter | Scripted-model test; rerun C17 |
| Wrong class kept after being told | C23, C25 | Agent model | Where the records settle the class, the check names it | Rerun C23 and C25 |
| Required passage not retrieved | C04, C20; C21 (test) | Agent model, tool choice | The application retrieves the passage for the display code or planned outage itself | Rerun C04 and C20 |
| Open work order not cited | C05 | Agent model, citation | The check requires the work order the priority rests on to be cited | Unit test; rerun C05 |
| Correct draft rejected for citation format (`get_work_orders:TX-209`) | C07 reply | Output check | Accept tool-name labels in citations | Unit test; rerun C07 |
| Stopped after one lookup and tried to ask for a known meter | C06 (test) | Agent model; the check refused the question and escalated | Run the four lookups in code once the meter is known | Rerun development cases |
| No meter check for an internal-fault code | C08 reply (test) | Agent model; the check allows both actions | The check takes the action from the display code | Unit test; rerun C22 and C23 |
| Used the photo's meter instead of the account's | C26 (test) | Agent model | Code picks the account's meter and records the mismatch | Rerun C25 |
| Cited telemetry it never looked up, then escalated | C30 (test) | Agent model; the check caught it | As for C06 | Rerun development cases |

Also seen:
- `qwen3:4b` writes reasoning into its replies, so some are cut off: 21 cut-off replies in the 22 T17 turns.
- The baseline gave no answer on 7 of 30 cases.
- On a rerun after a change request (C07, `results/t15_trace_C07.jsonl`) a brief awaiting review also held a question for the customer, and listed as unchecked the telemetry it had cited.

## Limitations

- The test cases are not fully unseen: the triage rules and procedures were written with all 30 cases in view, and the hazard word list after the test texts had been read (C10).
- One run per case. Variation between runs was seen but not measured: a C27 rerun at temperature 0 with a fixed seed gave 2,185 against 1,681 output tokens and took 231 s against 89 s.
- Data, meters and records are synthetic.
- The with/without comparison is five development cases.
- Runtimes were measured on a laptop without controlling other load.
- The explanation text of a brief is not checked, apart from the cited passages above. It can state a different priority from the brief; the brief then carries a note (see "Error analysis").
