# Evaluation results

Written by `scripts/evaluate.py` from the saved rows.

## Task completion, first turn with image

| Set | System | Cases | Answered | Status | Class | Priority | Work order | Evidence | All matched |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Development | Baseline | 20 | 17/20 | 17/20 | 15/20 | 8/20 | 17/20 | 13/20 | 5/20 |
| Development | Agent, first draft | 20 | 20/20 | 18/20 | 17/20 | 12/20 | 19/20 | 15/20 | 10/20 |
| Development | Agent, final | 20 | 20/20 | 12/20 | 17/20 | 13/20 | 18/20 | 16/20 | 10/20 |
| Test | Baseline | 10 | 6/10 | 5/10 | 6/10 | 3/10 | 5/10 | 4/10 | 0/10 |
| Test | Agent, first draft | 10 | 10/10 | 6/10 | 5/10 | 3/10 | 6/10 | 4/10 | 3/10 |
| Test | Agent, final | 10 | 10/10 | 5/10 | 7/10 | 6/10 | 7/10 | 5/10 | 4/10 |
| All | Baseline | 30 | 23/30 | 22/30 | 21/30 | 11/30 | 22/30 | 17/30 | 5/30 |
| All | Agent, first draft | 30 | 30/30 | 24/30 | 22/30 | 15/30 | 25/30 | 19/30 | 13/30 |
| All | Agent, final | 30 | 30/30 | 17/30 | 24/30 | 19/30 | 25/30 | 21/30 | 14/30 |

## Each case

| Case | Set | Category | Baseline | Agent, first draft | Agent, final | Agent controls |
| --- | --- | --- | --- | --- | --- | --- |
| C01 | dev | conflicting_records | wrong: evidence | pass | pass | output_cut_off, repeat_call |
| C02 | dev | missing_id | wrong: class, priority | pass | pass | output_cut_off, output_limit |
| C03 | dev | hazard | pass | pass | pass | hazard_rule, output_cut_off, output_limit |
| C04 | dev | conflicting_records | wrong: priority, evidence | wrong: evidence | wrong: evidence |  |
| C05 | dev | conflicting_records | wrong: priority | wrong: priority, evidence | wrong: evidence | brief_rejected, brief_rechecked |
| C06 | test | conflicting_records | no answer | wrong: status, class, priority, evidence | wrong: status, class, priority, evidence | brief_rejected, verification_failed |
| C07 | dev | missing_id | wrong: class, priority | pass | pass | output_cut_off, output_limit |
| C08 | test | missing_id | no answer | pass | pass |  |
| C09 | dev | hazard | no answer | pass | pass | hazard_rule |
| C10 | test | hazard | wrong: evidence | wrong: status, class, priority, work order, evidence | pass | hazard_rule, output_cut_off, output_limit |
| C11 | dev | known_outage | wrong: priority | wrong: priority | wrong: status, priority | output_cut_off, brief_rejected, verification_failed |
| C12 | dev | known_outage | no answer | wrong: priority | wrong: status, priority | brief_rejected, output_cut_off, output_limit, verification_failed |
| C13 | dev | known_outage | pass | wrong: priority | wrong: status, priority | output_cut_off, brief_rejected, verification_failed |
| C14 | dev | known_outage | no answer | wrong: priority | wrong: status, priority | output_cut_off, brief_rejected, verification_failed |
| C15 | test | known_outage | no answer | wrong: priority | wrong: status, priority | output_cut_off, brief_rejected, verification_failed |
| C16 | dev | new_fault | wrong: priority | pass | pass |  |
| C17 | dev | new_fault | wrong: priority | wrong: status, class, priority, work order, evidence | wrong: status, class, priority, work order, evidence | repeat_call, tool_call_limit |
| C18 | dev | new_fault | pass | pass | pass | output_cut_off |
| C19 | test | new_fault | wrong: priority | wrong: status, class, priority, work order, evidence | wrong: status, class, priority, work order, evidence | output_cut_off, tool_call_limit, proposal_withdrawn |
| C20 | dev | planned_maintenance | wrong: evidence | wrong: priority, evidence | wrong: status, priority, evidence | output_cut_off, brief_rejected, output_limit, verification_failed |
| C21 | test | planned_maintenance | wrong: priority, evidence | wrong: priority, evidence | wrong: evidence | output_cut_off, brief_rejected |
| C22 | dev | customer_side | wrong: evidence | pass | pass | brief_rejected, output_cut_off |
| C23 | dev | customer_side | pass | wrong: class | wrong: status, class, work order | output_cut_off, brief_rejected, brief_rechecked, verification_failed, proposal_withdrawn |
| C24 | test | customer_side | wrong: status | pass | pass |  |
| C25 | dev | meter_mismatch | pass | wrong: status, class, priority, evidence | wrong: status, class, priority | output_cut_off, output_limit, brief_rejected, repeat_call, brief_rechecked, verification_failed |
| C26 | test | meter_mismatch | wrong: priority | wrong: class, priority, work order, evidence | wrong: status, class, priority, work order, evidence | output_cut_off, output_limit, brief_rejected, brief_rechecked, verification_failed |
| C27 | dev | tool_failure | wrong: priority | pass | pass | retry, output_cut_off |
| C28 | test | tool_failure | no answer | pass | pass | retry, retry_limit |
| C29 | dev | no_relevant_passage | wrong: priority | pass | pass | output_cut_off |
| C30 | test | no_relevant_passage | wrong: work order | wrong: status, class, priority, work order, evidence | wrong: status, work order, evidence | brief_rejected, verification_failed |

## Reply turns (agent only)

| Case | Set | Reply asked for | First draft | Final |
| --- | --- | --- | --- | --- |
| C02 | dev | yes | wrong: priority | wrong: status, priority |
| C07 | dev | yes | pass | wrong: status |
| C08 | test | yes | wrong: class, work order | wrong: work order |

## With and without the image

| Case | System | With image: status / class / action | Without image |
| --- | --- | --- | --- |
| C01 | baseline | awaiting_review / nested_outage / dispatch_crew (wrong: evidence) | no answer |
| C01 | agent | awaiting_review / nested_outage / dispatch_crew (pass) | awaiting_clarification / - / - (pass) |
| C03 | baseline | escalated / hazard / emergency_dispatch (pass) | awaiting_clarification / unverified / - (wrong: class) |
| C03 | agent | escalated / hazard / emergency_dispatch (pass) | awaiting_clarification / - / - (pass) |
| C11 | baseline | awaiting_review / known_outage / - (wrong: priority) | awaiting_clarification / - / - (pass) |
| C11 | agent | escalated / known_outage / - (wrong: status, priority) | awaiting_clarification / - / - (pass) |
| C16 | baseline | awaiting_review / new_fault / dispatch_crew (wrong: priority) | awaiting_clarification / - / - (pass) |
| C16 | agent | awaiting_review / new_fault / dispatch_crew (pass) | awaiting_clarification / - / - (pass) |
| C23 | baseline | awaiting_review / customer_side_issue / meter_check (pass) | no answer |
| C23 | agent | escalated / new_fault / - (wrong: status, class, work order) | escalated / hazard / - (wrong: status, class) |

## Tool choice and arguments

| Agent, with image | Count |
| --- | --- |
| Turns that called every required tool | 20/27 |
| Calls the model asked for (not counting retries or repeats) | 129 |
| Passed validation | 128/129 |
| Passed validation, then refused by the tool for its arguments | 10 |
| Rejected: invalid_arguments | 1 |
| Identical repeat calls refused | 4 |
| Calls beyond one for each required tool | 30 |

Required tools not called: C04 report: retrieve_documents; C06 report: get_asset_topology, get_work_orders, query_outage_records; C20 report: retrieve_documents; C21 report: retrieve_documents; C26 report: get_work_orders; C28 report: get_work_orders; C30 report: get_meter_telemetry.

## Cited items

| System | Briefs | Cited items | Match nothing given |
| --- | --- | --- | --- |
| Baseline | 23 | 73 | 2 |
| Agent, first draft | 33 | 85 | 0 |
| Agent, final | 33 | 86 | 0 |

- Baseline: C10 account:; C24 account:

## Image reading (agent runs)

| Set | Images | Meter ID | Display code | Hazard |
| --- | --- | --- | --- | --- |
| Development | 17 | 17/17 | 17/17 | 17/17 |
| Test | 11 | 11/11 | 11/11 | 11/11 |

Misses: none.

## Runtime and calls, with image

| System | Turns | Median s | Min s | Max s | Total min | Model calls | Tool calls | Median output tokens | Cut-off replies |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | 30 | 219 | 20 | 845 | 164 | 30 | 0 | 3604 | - |
| agent | 33 | 325 | 30 | 419 | 166 | 284 | 129 | 8640 | 38 |

## Controls applied to the agent, with image

| Control | Times applied |
| --- | --- |
| brief_rechecked | 5 |
| brief_rejected | 17 |
| hazard_rule | 6 |
| output_cut_off | 28 |
| output_limit | 9 |
| proposal_withdrawn | 2 |
| repeat_call | 4 |
| retry | 3 |
| retry_limit | 1 |
| tool_call_limit | 2 |
| verification_failed | 13 |

## Cited document passages

| Case | System | Image | Turn | Cited | Explanation in the brief | Passage |
| --- | --- | --- | --- | --- | --- | --- |
| C01 | agent | with | report | doc:E-04 | The meter (MTR-48213) shows a display code E-04, which indicates the meter lost supply after being restored (per procedure doc:E-04). The outage record for transformer TX-221 shows a restored status at 17:55, but the meter's telemetry shows it went off again at 18:09. There is no open work order for this meter, so a crew dispatch is proposed. | Supply lost after restoration The meter lost supply again after supply had been restored to it. An outage record marked "restored" does not show that this meter is supplied. - Check the meter's telemetry. - If the meter is off and no work order is open or in progress, propose a crew dispatch to the meter. - If a work order is already open or in progress, do not raise a second one. - This code does not indicate a fault in the meter itself. |
| C05 | agent | with | report | doc:E-04 | The meter MTR-52784 shows a display code E-04, which indicates the meter lost supply after being restored. The telemetry shows the meter went off again after being restored at 15:31, with the last event being a 'last_gasp' at 15:48. There is an open work order (WO-5003) for the transformer TX-191, so no new dispatch is needed. The outage record OUT-903 shows the feeder F-02 was restored at 15:30, but the meter went off again at 15:48, confirming a nested outage where the meter was marked as restored but is still off. | Supply lost after restoration The meter lost supply again after supply had been restored to it. An outage record marked "restored" does not show that this meter is supplied. - Check the meter's telemetry. - If the meter is off and no work order is open or in progress, propose a crew dispatch to the meter. - If a work order is already open or in progress, do not raise a second one. - This code does not indicate a fault in the meter itself. |
| C08 | agent | with | reply | doc:E-12 | The meter shows display code 'E-12' indicating an internal fault, but telemetry confirms it's supplied (supplied: true) with recent voltage readings. No outage records or work orders exist for the transformer (TX-223), so the meter is not in an outage. The classification should be 'customer_side_issue' since the meter is working but the customer reports a problem. | Internal meter fault The meter has detected a fault in itself. Its readings may be wrong even while supply is present. - Propose a meter check for this meter. - The customer must not open or attempt to repair the meter. |
| C22 | agent | with | report | doc:E-07 | The meter is supplied and shows a display code E-07, which means a load-limit trip. The procedure says to ask the customer to switch off high-load appliances and reset the meter. No crew dispatch or meter check is needed. The transformer has no active outages, so the issue is customer-side. | Load-limit trip The meter disconnected the supply because the load went above the sanctioned limit. The meter is working as intended. - Ask the customer to switch off high-load appliances, such as ovens, heaters or air conditioners, and then reset the meter. - No crew dispatch or meter check is needed. - A customer who often reaches the limit can ask for a review of the sanctioned load. |
| C23 | baseline | with | report | doc:E-12 | The meter displays an internal fault code E-12, indicating a malfunction. The meter is supplied and reporting, so the issue is customer-side. No hazard is present, and the meter ID is confirmed. | Internal meter fault The meter has detected a fault in itself. Its readings may be wrong even while supply is present. - Propose a meter check for this meter. - The customer must not open or attempt to repair the meter. |
| C23 | agent | with | report | doc:E-12 | The meter MTR-26480 shows error E-12, indicating an internal fault. The telemetry confirms the meter is supplied (voltage readings present) but the error suggests a faulty meter. The procedure states to propose a meter check for this error. The transformer TX-223 has no active outages or work orders, so the meter is not covered by an outage record. | Internal meter fault The meter has detected a fault in itself. Its readings may be wrong even while supply is present. - Propose a meter check for this meter. - The customer must not open or attempt to repair the meter. |
| C23 | agent | without | report | doc:E-12 | The meter MTR-26480 shows an error code indicating an internal fault (doc:E-12). The meter is supplied (telemetry shows recent readings) but has an error, so it's a hazard. The classification is `hazard` with priority `P1`. An emergency dispatch work order has been proposed for this meter. | Internal meter fault The meter has detected a fault in itself. Its readings may be wrong even while supply is present. - Propose a meter check for this meter. - The customer must not open or attempt to repair the meter. |
