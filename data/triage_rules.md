# Triage rules

The agent and the baseline both receive these rules. Synthetic, written for this project.

## Evidence
- Meter telemetry outranks the status written on an outage record.
- If an account ID is given and its meter differs from the meter in the photo, use the account's meter and state the mismatch.
- Never guess a meter ID. If none can be found from the report, the photo or the account, ask for it.

## Classification

| Classification | When |
|---|---|
| `hazard` | A danger is reported or visible. This comes before everything else, including a missing meter ID. |
| `known_outage` | An active unplanned outage covers the meter and the meter is off. |
| `planned_maintenance` | An active planned outage covers the meter. |
| `nested_outage` | The record says restored, but the meter is still off or has gone off again. |
| `new_fault` | The meter is off and no outage record covers it. |
| `customer_side_issue` | The meter is supplied and reporting, but the customer has a problem. |
| `unverified` | A needed source is unavailable, or the meter is supplied and shows a code that no document explains. This comes before `customer_side_issue`. |

## Priority
- `P1`: hazard.
- `P2`: supply is lost and no crew is assigned, or a needed source is unavailable.
- `P3`: everything else.

## Proposed work order

| Action | When | Target |
|---|---|---|
| `emergency_dispatch` | Hazard | The meter, if known |
| `dispatch_crew` | `new_fault` or `nested_outage` with no open or in-progress work order | The meter |
| `meter_check` | The meter is supplied, and a document says it is faulty or its code is unexplained | The meter |
| `none` | All other cases, including when a source is unavailable | |
