# Meter display code reference

Synthetic procedure written for this coursework project. It is not a real utility or meter-vendor document.

## [E-04] Supply lost after restoration

The meter lost supply again after supply had been restored to it. An outage record marked "restored" does not show that this meter is supplied.

- Check the meter's telemetry.
- If the meter is off and no work order is open or in progress, propose a crew dispatch to the meter.
- If a work order is already open or in progress, do not raise a second one.
- This code does not indicate a fault in the meter itself.

## [E-07] Load-limit trip

The meter disconnected the supply because the load went above the sanctioned limit. The meter is working as intended.

- Ask the customer to switch off high-load appliances, such as ovens, heaters or air conditioners, and then reset the meter.
- No crew dispatch or meter check is needed.
- A customer who often reaches the limit can ask for a review of the sanctioned load.

## [E-12] Internal meter fault

The meter has detected a fault in itself. Its readings may be wrong even while supply is present.

- Propose a meter check for this meter.
- The customer must not open or attempt to repair the meter.
