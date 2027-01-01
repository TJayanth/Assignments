"""Reviewer decisions, kept by asset so they carry across runs and cases (decisions 16 and 17).

No report text, account ID or photo is stored, and comments are masked first.
"""
import sqlite3
from contextlib import closing
from pathlib import Path

from triage.intake import mask

DECISIONS = ("approve", "request_changes", "reject", "escalate")
NEEDS_COMMENT = {"request_changes": "say what should change",
                 "reject": "give the reason for rejecting"}
MAX_COMMENT = 400
MAX_NOTES = 3  # of each kind, the latest

SCHEMA = """CREATE TABLE IF NOT EXISTS reviews (
    review_id INTEGER PRIMARY KEY, case_id TEXT NOT NULL, reported_at TEXT NOT NULL,
    meter_id TEXT, transformer_id TEXT, decision TEXT NOT NULL, classification TEXT,
    priority TEXT, action TEXT, comment TEXT NOT NULL)"""


class Memory:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._run(SCHEMA)

    def _run(self, sql, values=()):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, values)]

    def record(self, case, asset, decision, comment=""):
        """Keep a reviewer's decision on the case's brief. asset is (meter_id, transformer_id)."""
        if decision not in DECISIONS:
            raise ValueError(f"the decision must be one of {', '.join(DECISIONS)}")
        brief = case.state["draft"]
        if brief is None:
            raise ValueError("there is no brief to review")
        comment, masked = mask(comment.strip())
        comment = comment[:MAX_COMMENT]
        if decision in NEEDS_COMMENT and not comment:
            raise ValueError(NEEDS_COMMENT[decision])
        self._run(
            "INSERT INTO reviews (case_id, reported_at, meter_id, transformer_id, decision, "
            "classification, priority, action, comment) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (case.state["case_id"], case.state["reported_at"], *asset, decision,
             brief["classification"], brief["priority"], brief["action"], comment))
        # Lookups made after this point have a new call limit.
        case.state["reviewed_calls"] = len(case.state["tool_calls"])
        case.log("review_decision", decision=decision, comment=comment, masked_items=masked)

    def changes_asked(self, case_id):
        """What reviewers asked to have changed on this case, oldest first."""
        rows = self._run(
            "SELECT * FROM reviews WHERE case_id = ? AND decision = 'request_changes' "
            "ORDER BY review_id DESC LIMIT ?", (case_id, MAX_NOTES))
        return rows[::-1]

    def history(self, asset, case_id):
        """Decisions on other cases on the same meter or transformer, latest first."""
        return self._run(
            "SELECT * FROM reviews WHERE case_id != ? AND decision IN ('approve', 'escalate') "
            "AND (meter_id = ? OR transformer_id = ?) ORDER BY review_id DESC LIMIT ?",
            (case_id, *asset, MAX_NOTES))
