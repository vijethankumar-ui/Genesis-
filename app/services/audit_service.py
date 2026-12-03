"""The audit log: every decision and change, in a chain of hashes.

Each entry's hash covers everything in it plus the hash before it, so editing,
removing or reordering an old entry breaks the chain from there on. Someone who
can rewrite the whole table could still recompute every hash: to catch that,
keep a copy of the latest hash somewhere else.
"""

import hashlib
import json
from datetime import datetime, timezone

AUDIT_ROOT = "GOVERNANCE-ROOT"
_LOCK = 7236001  # one writer at a time, so two events can't follow the same one


def _event_hash(event: dict) -> str:
    covered = ("timestamp", "actor_id", "action", "subject_id", "decision", "reason", "details", "previous_hash")
    text = json.dumps({name: event[name] for name in covered}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def record(conn, action: str, *, actor=None, subject=None, decision: str = "SUCCESS", reason: str = "", **details) -> None:
    """Add one event in the caller's transaction, so it is saved if and only if the change is."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
    last = conn.execute("SELECT event_hash FROM governance_audit ORDER BY id DESC LIMIT 1").fetchone()
    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "actor_id": str(actor) if actor else None,
        "action": action,
        "subject_id": str(subject) if subject else None,
        "decision": decision,
        "reason": reason,
        "details": {name: value if isinstance(value, int) else str(value) for name, value in details.items() if value is not None},
        "previous_hash": last["event_hash"] if last else AUDIT_ROOT,
    }
    conn.execute(
        """
        INSERT INTO governance_audit (timestamp, actor_id, action, subject_id, decision, reason,
                                      details, previous_hash, event_hash)
        VALUES (%(timestamp)s, %(actor_id)s, %(action)s, %(subject_id)s, %(decision)s, %(reason)s,
                %(details)s, %(previous_hash)s, %(event_hash)s)
        """,
        {**event, "details": json.dumps(event["details"]), "event_hash": _event_hash(event)},
    )


def verify(conn) -> dict:
    """Recompute every hash. ``broken_at`` is the first entry that doesn't add up."""
    previous, checked = AUDIT_ROOT, 0
    with conn.cursor(name="audit_check") as rows:  # read in batches, not all at once
        for event in rows.execute("SELECT * FROM governance_audit ORDER BY id"):
            if event["previous_hash"] != previous or event["event_hash"] != _event_hash(event):
                return {"ok": False, "checked": checked, "broken_at": event["id"]}
            previous, checked = event["event_hash"], checked + 1
    return {"ok": True, "checked": checked, "broken_at": None}
