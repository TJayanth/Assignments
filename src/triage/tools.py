"""Read-only record lookups over ops.db, with no agent or UI dependency. See docs/TOOLS.md."""
import functools
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

REPORTING_INTERVAL_MINUTES = 15
MAX_RECORDS = 5
MAX_RECENT_EVENTS = 6
MAX_POWER_EVENTS = 4


def failure(error, message):
    return {"ok": False, "error": error, "message": message}


def lookup(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except sqlite3.Error:
            return failure("unavailable", f"{method.__name__}: the records could not be read")
    return wrapper


class Records:
    """The four lookups. reported_at is set by the application, never by the model."""

    def __init__(self, db_path, reported_at: str):
        self.db_path = Path(db_path)
        self.reported_at = reported_at

    def _query(self, sql, params=()):
        uri = self.db_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            return [{key: row[key] for key in row.keys() if row[key] is not None}
                    for row in db.execute(sql, params)]

    def _feeder_of(self, transformer_id):
        rows = self._query("SELECT feeder_id FROM transformers WHERE transformer_id = ?",
                           (transformer_id,))
        return rows[0]["feeder_id"] if rows else None

    @lookup
    def get_asset_topology(self, meter_id: str | None = None,
                           account_id: str | None = None) -> dict:
        if bool(meter_id) == bool(account_id):
            return failure("invalid_arguments", "give exactly one of meter_id or account_id")
        if account_id:
            rows = self._query("SELECT meter_id FROM accounts WHERE account_id = ?", (account_id,))
            if not rows:
                return failure("not_found", f"no account {account_id}")
            meter_id = rows[0]["meter_id"]
        rows = self._query(
            "SELECT meter_id, transformer_id, feeder_id, substation, area FROM meters "
            "JOIN transformers USING (transformer_id) JOIN feeders USING (feeder_id) "
            "WHERE meter_id = ?", (meter_id,))
        if not rows:
            return failure("not_found", f"no meter {meter_id}")
        account = {"account_id": account_id} if account_id else {}
        return {"ok": True, **account, **rows[0]}

    @lookup
    def query_outage_records(self, transformer_id: str) -> dict:
        feeder_id = self._feeder_of(transformer_id)
        if feeder_id is None:
            return failure("not_found", f"no transformer {transformer_id}")
        rows = self._query(
            "SELECT outage_id, asset_type, asset_id, kind, status, started_at, "
            "expected_restore_at, restored_at, cause FROM outages "
            "WHERE (asset_type = 'transformer' AND asset_id = ?) "
            "OR (asset_type = 'feeder' AND asset_id = ?) "
            "ORDER BY status = 'restored', started_at DESC", (transformer_id, feeder_id))
        return {"ok": True, "transformer_id": transformer_id, "feeder_id": feeder_id,
                "total": len(rows), "outages": rows[:MAX_RECORDS]}

    @lookup
    def get_meter_telemetry(self, meter_id: str) -> dict:
        if not self._query("SELECT 1 FROM meters WHERE meter_id = ?", (meter_id,)):
            return failure("not_found", f"no meter {meter_id}")
        events = self._query(
            "SELECT ts, event, voltage FROM meter_telemetry WHERE meter_id = ? AND ts <= ? "
            "ORDER BY ts, event = 'last_gasp'", (meter_id, self.reported_at))
        result = {"ok": True, "meter_id": meter_id, "as_of": self.reported_at,
                  "reporting_interval_minutes": REPORTING_INTERVAL_MINUTES, "supplied": False}
        if events:
            latest = events[-1]
            age = datetime.fromisoformat(self.reported_at) - datetime.fromisoformat(latest["ts"])
            minutes = int(age.total_seconds() // 60)
            result["supplied"] = (latest["event"] != "last_gasp"
                                  and minutes <= REPORTING_INTERVAL_MINUTES)
            result["latest"] = latest
            result["minutes_since_latest"] = minutes
        result["recent_events"] = events[-MAX_RECENT_EVENTS:]
        result["power_events"] = [{"ts": e["ts"], "event": e["event"]} for e in events
                                  if e["event"] != "reading"][-MAX_POWER_EVENTS:]
        return result

    @lookup
    def get_work_orders(self, transformer_id: str) -> dict:
        feeder_id = self._feeder_of(transformer_id)
        if feeder_id is None:
            return failure("not_found", f"no transformer {transformer_id}")
        rows = self._query(
            "SELECT work_order_id, asset_type, asset_id, outage_id, status, priority, "
            "created_at, completed_at, description FROM work_orders "
            "WHERE (asset_type = 'transformer' AND asset_id = ?) "
            "OR (asset_type = 'feeder' AND asset_id = ?) "
            "ORDER BY status IN ('completed', 'cancelled'), created_at DESC",
            (transformer_id, feeder_id))
        return {"ok": True, "transformer_id": transformer_id, "feeder_id": feeder_id,
                "total": len(rows),
                "open_work_order_ids": [r["work_order_id"] for r in rows
                                        if r["status"] in ("open", "in_progress")],
                "work_orders": rows[:MAX_RECORDS]}
