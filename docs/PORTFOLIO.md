# Checking an outage report before a crew is sent

**Capstone II, Energy / Utilities. Jayanth Thyagarajan.** All data is synthetic.

## The problem

A customer says the power is off. Before acting, a control-room operator has to check the report against outage records, meter readings and open work orders, and these can disagree: a record says "restored" while the meter is still silent.

## What I built

A local assistant that reads the report and a photo, looks up the records, cites the procedure it relied on, and drafts a brief for the operator to approve, change, reject or escalate. It runs on a laptop with small open models and simulates every work order.

*Example (synthetic):* "No power at my house since 18:10", with a photo of the meter. The assistant read the meter ID and an error code from the photo, found the outage marked restored but the meter off again, and proposed a crew for approval.

## One design decision

**Rules that must hold are enforced in code, not asked of the model.** Code checks every tool argument, escalates hazards, sets the priority, rejects a brief that contradicts the records, and waits for a person before any work order. The model chooses what to look up and explains what it found.

## One measured result

On 10 held-back test cases the assistant got **4 fully right** and a single model call with all the records got **0**. Fully right means status, classification, priority, work order and cited evidence all matched. The cases were synthetic, run once each, and not completely unseen: the rules had been written with them in view.

## One limitation to fix before deployment

**It is too slow.** The median was about five and a half minutes (325 s) per turn on a 6 GB graphics card, which does not suit a live queue. Accuracy also needs to improve before a pilot.
