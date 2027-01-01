# Restoration check

Synthetic procedure written for this coursework project. It is not a real utility document.

## [restoration_check] Customer reports no supply after an outage was restored

Meter telemetry outranks the status written on the outage record. Meters report every 15 minutes. Treat a meter as off if its latest event is a last gasp, or if it has sent nothing for more than 15 minutes.

- If the meter is off, treat it as a nested outage: a smaller fault left behind by the larger one. Propose a crew dispatch to the meter unless a work order is already open or in progress.
- If the meter is supplied and shows no display code, the problem is likely on the customer's side of the meter. Ask the customer to check the main switch and breakers. Do not dispatch a crew.
- If the meter is supplied and shows a display code, look the code up before deciding.
