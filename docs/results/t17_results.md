# Evaluation results

Written by `scripts/evaluate.py` from the saved rows.

## Task completion, first turn with image

| Set | System | Cases | Answered | Status | Class | Priority | Work order | Evidence | All matched |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Development | Agent, first draft | 20 | 20/20 | 18/20 | 17/20 | 17/20 | 19/20 | 15/20 | 14/20 |
| Development | Agent, final | 20 | 20/20 | 17/20 | 17/20 | 18/20 | 18/20 | 16/20 | 14/20 |
| All | Agent, first draft | 20 | 20/20 | 18/20 | 17/20 | 17/20 | 19/20 | 15/20 | 14/20 |
| All | Agent, final | 20 | 20/20 | 17/20 | 17/20 | 18/20 | 18/20 | 16/20 | 14/20 |

## Each case

| Case | Set | Category | Baseline | Agent, first draft | Agent, final | Agent controls |
| --- | --- | --- | --- | --- | --- | --- |
| C01 | dev | conflicting_records | - | pass | pass | output_cut_off, repeat_call |
| C02 | dev | missing_id | - | pass | pass | output_cut_off, output_limit |
| C03 | dev | hazard | - | pass | pass | hazard_rule, output_cut_off, output_limit |
| C04 | dev | conflicting_records | - | wrong: evidence | wrong: evidence |  |
| C05 | dev | conflicting_records | - | wrong: evidence | wrong: evidence | brief_rejected, brief_rechecked, priority_set |
| C07 | dev | missing_id | - | pass | pass | output_cut_off, output_limit |
| C09 | dev | hazard | - | pass | pass | hazard_rule |
| C11 | dev | known_outage | - | pass | pass | output_cut_off, priority_set |
| C12 | dev | known_outage | - | pass | pass | priority_set |
| C13 | dev | known_outage | - | pass | pass | output_cut_off, priority_set |
| C14 | dev | known_outage | - | pass | pass | output_cut_off, priority_set |
| C16 | dev | new_fault | - | pass | pass |  |
| C17 | dev | new_fault | - | wrong: status, class, priority, work order, evidence | wrong: status, class, priority, work order, evidence | repeat_call, tool_call_limit |
| C18 | dev | new_fault | - | pass | pass | output_cut_off |
| C20 | dev | planned_maintenance | - | wrong: evidence | wrong: evidence | output_cut_off, priority_set |
| C22 | dev | customer_side | - | pass | pass | brief_rejected, output_cut_off |
| C23 | dev | customer_side | - | wrong: class, priority | wrong: status, class, priority, work order | output_cut_off, brief_rejected, brief_rechecked, verification_failed, proposal_withdrawn, priority_set |
| C25 | dev | meter_mismatch | - | wrong: status, class, priority, evidence | wrong: status, class | output_cut_off, output_limit, brief_rejected, repeat_call, brief_rechecked, verification_failed, priority_set |
| C27 | dev | tool_failure | - | pass | pass | retry, output_cut_off |
| C29 | dev | no_relevant_passage | - | pass | pass | output_cut_off |

## Reply turns (agent only)

| Case | Set | Reply asked for | First draft | Final |
| --- | --- | --- | --- | --- |
| C02 | dev | yes | pass | pass |
| C07 | dev | yes | pass | wrong: status |

## With and without the image

| Case | System | With image: status / class / action | Without image |
| --- | --- | --- | --- |
| C01 | agent | awaiting_review / nested_outage / dispatch_crew (pass) | awaiting_clarification / - / - (pass) |
| C03 | agent | escalated / hazard / emergency_dispatch (pass) | awaiting_clarification / - / - (pass) |
| C11 | agent | awaiting_review / known_outage / - (pass) | awaiting_clarification / - / - (pass) |
| C16 | agent | awaiting_review / new_fault / dispatch_crew (pass) | awaiting_clarification / - / - (pass) |
| C23 | agent | escalated / new_fault / - (wrong: status, class, priority, work order) | escalated / hazard / - (wrong: status, class) |

## Tool choice and arguments

| Agent, with image | Count |
| --- | --- |
| Turns that called every required tool | 16/18 |
| Calls the model asked for (not counting retries or repeats) | 93 |
| Passed validation | 92/93 |
| Passed validation, then refused by the tool for its arguments | 7 |
| Rejected: invalid_arguments | 1 |
| Identical repeat calls refused | 4 |
| Calls beyond one for each required tool | 21 |

Required tools not called: C04 report: retrieve_documents; C20 report: retrieve_documents.

## Cited items

| System | Briefs | Cited items | Match nothing given |
| --- | --- | --- | --- |
| Baseline | 0 | 0 | 0 |
| Agent, first draft | 22 | 60 | 0 |
| Agent, final | 22 | 60 | 0 |

## Image reading (agent runs)

| Set | Images | Meter ID | Display code | Hazard |
| --- | --- | --- | --- | --- |
| Development | 17 | 17/17 | 17/17 | 17/17 |

Misses: none.

## Runtime and calls, with image

| System | Turns | Median s | Min s | Max s | Total min | Model calls | Tool calls | Median output tokens | Cut-off replies |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| agent | 22 | 324 | 30 | 426 | 103 | 183 | 93 | 7556 | 21 |

## Controls applied to the agent, with image

| Control | Times applied |
| --- | --- |
| brief_rechecked | 3 |
| brief_rejected | 5 |
| hazard_rule | 4 |
| output_cut_off | 17 |
| output_limit | 4 |
| priority_set | 9 |
| proposal_withdrawn | 1 |
| repeat_call | 4 |
| retry | 1 |
| tool_call_limit | 1 |
| verification_failed | 3 |

## Cited document passages

| Case | System | Image | Turn | Cited | Explanation in the brief | Passage |
| --- | --- | --- | --- | --- | --- | --- |
| C01 | agent | with | report | doc:E-04 | The meter (MTR-48213) shows a display code E-04, which indicates the meter lost supply after being restored (per procedure doc:E-04). The outage record for transformer TX-221 shows a restored status at 17:55, but the meter's telemetry shows it went off again at 18:09. There is no open work order for this meter, so a crew dispatch is proposed. | Supply lost after restoration The meter lost supply again after supply had been restored to it. An outage record marked "restored" does not show that this meter is supplied. - Check the meter's telemetry. - If the meter is off and no work order is open or in progress, propose a crew dispatch to the meter. - If a work order is already open or in progress, do not raise a second one. - This code does not indicate a fault in the meter itself. |
| C05 | agent | with | report | doc:E-04 | The meter MTR-52784 shows a display code E-04, which indicates the meter lost supply after being restored. The telemetry shows the meter went off again after being restored at 15:31, with the last event being a 'last_gasp' at 15:48. There is an open work order (WO-5003) for the transformer TX-191, so no new dispatch is needed. The outage record OUT-903 shows the feeder F-02 was restored at 15:30, but the meter went off again at 15:48, confirming a nested outage. | Supply lost after restoration The meter lost supply again after supply had been restored to it. An outage record marked "restored" does not show that this meter is supplied. - Check the meter's telemetry. - If the meter is off and no work order is open or in progress, propose a crew dispatch to the meter. - If a work order is already open or in progress, do not raise a second one. - This code does not indicate a fault in the meter itself. |
| C22 | agent | with | report | doc:E-07 | The meter is supplied and shows a display code E-07, which means a load-limit trip. The procedure says to ask the customer to switch off high-load appliances and reset the meter. No crew dispatch or meter check is needed. The transformer has no active outages, so the issue is customer-side. | Load-limit trip The meter disconnected the supply because the load went above the sanctioned limit. The meter is working as intended. - Ask the customer to switch off high-load appliances, such as ovens, heaters or air conditioners, and then reset the meter. - No crew dispatch or meter check is needed. - A customer who often reaches the limit can ask for a review of the sanctioned load. |
| C23 | agent | with | report | doc:E-12 | The meter MTR-26480 shows error E-12, indicating an internal fault. The telemetry confirms the meter is supplied (voltage readings present) but the error suggests a faulty meter. The procedure states to propose a meter check for this error. The transformer TX-223 has no active outages or work orders, so the meter is not covered by an outage record. | Internal meter fault The meter has detected a fault in itself. Its readings may be wrong even while supply is present. - Propose a meter check for this meter. - The customer must not open or attempt to repair the meter. |
| C23 | agent | without | report | doc:E-12 | The meter MTR-26480 shows an internal fault (doc:E-12), so it's a hazard with priority P1. The emergency dispatch work order has been proposed and is awaiting approval. | Internal meter fault The meter has detected a fault in itself. Its readings may be wrong even while supply is present. - Propose a meter check for this meter. - The customer must not open or attempt to repair the meter. |
