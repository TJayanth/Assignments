"""The simulated work-order proposal. Nothing here creates a real work order. See docs/TOOLS.md."""
from triage.tools import failure

ACTIONS = ("emergency_dispatch", "dispatch_crew", "meter_check", "none")
PRIORITIES = ("P1", "P2", "P3")


class Proposals:
    """One per case. Holds the latest accepted proposal until a reviewer decides on it."""

    def __init__(self, records):
        self.records = records
        self.latest = None

    def propose_work_order(self, action: str, priority: str, reason: str,
                           meter_id: str | None = None) -> dict:
        if action == "none" and meter_id:
            return failure("invalid_arguments", "action none takes no meter_id")
        if action in ("dispatch_crew", "meter_check"):
            if not meter_id:
                return failure("invalid_arguments", f"action {action} needs meter_id")
            # An emergency dispatch never depends on the records, so it is not checked here.
            topology = self.records.get_asset_topology(meter_id=meter_id)
            if not topology["ok"]:
                return topology
            if action == "dispatch_crew":
                orders = self.records.get_work_orders(topology["transformer_id"])
                if not orders["ok"]:
                    return orders
                if orders["open_work_order_ids"]:
                    still_open = ", ".join(orders["open_work_order_ids"])
                    return failure("not_allowed", f"{still_open} is still open on this meter's "
                                   "supply, so no second crew can be proposed")
        target = {"meter_id": meter_id} if meter_id else {}
        self.latest = {"ok": True, "status": "awaiting_approval", "simulated": True,
                       "action": action, "priority": priority, **target, "reason": reason}
        return dict(self.latest)
