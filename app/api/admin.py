"""Running the place: approvals, joining codes, accounts and the audit log."""

from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core import security
from app.core.security import only
from app.db.database import get_connection
from app.services import audit_service as audit

router = APIRouter(prefix="/admin", tags=["admin"])
CODE_DAYS = {"JOIN": 30, "RESET": 1}


class Status(BaseModel):
    status: Literal["ACTIVE", "DISABLED"]


@router.get("/overview")
def overview(user: dict = only("admin")):
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT (SELECT count(*) FROM participants) AS samples,
                   (SELECT count(DISTINCT subject_id) FROM consent_policies
                    WHERE status = 'ACTIVE' AND expiry_date > CURRENT_TIMESTAMP) AS agreeing,
                   (SELECT count(*) FROM participants WHERE simulated) AS simulated,
                   (SELECT count(*) FROM variants) AS variants,
                   (SELECT count(*) FROM questions WHERE stopped_at IS NULL) AS answered,
                   (SELECT count(*) FROM questions WHERE stopped_at IS NOT NULL) AS refused,
                   (SELECT count(*) FROM accounts WHERE role = 'researcher' AND status = 'ACTIVE') AS researchers,
                   (SELECT count(*) FROM participants p WHERE NOT simulated
                        AND NOT EXISTS (SELECT 1 FROM accounts a WHERE a.participant_id = p.participant_id)) AS places
            """
        ).fetchone()


@router.get("/accounts")
def accounts(user: dict = only("admin")):
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT account_id, name, email, role, status, organisation, participant_id, created_at
            FROM accounts ORDER BY status = 'PENDING' DESC, created_at DESC LIMIT 500
            """
        ).fetchall()


@router.post("/accounts/{account_id}/status")
def set_status(account_id: UUID, data: Status, user: dict = only("admin")):
    if account_id == user["account_id"]:
        raise HTTPException(400, "You can't change your own account here.")
    with get_connection() as conn:
        changed = conn.execute(
            "UPDATE accounts SET status = %s WHERE account_id = %s AND status <> %s", (data.status, account_id, data.status)
        ).rowcount
        if not changed:
            raise HTTPException(409, "That account is already set that way.")
        if data.status == "DISABLED":
            security.end_sessions(conn, account_id)
        audit.record(conn, f"ACCOUNT_{data.status}", actor=user["account_id"], subject=account_id)
    return {"status": data.status}


def _issue_code(conn, kind: str, *, participant_id=None, account_id=None) -> dict:
    """Only the code's hash is stored, so it can be shown this once."""
    code, expires = security.new_code(), datetime.now(timezone.utc) + timedelta(days=CODE_DAYS[kind])
    conn.execute(
        "INSERT INTO one_time_codes (code_hash, kind, participant_id, account_id, expires_at) VALUES (%s, %s, %s, %s, %s)",
        (security.hash_code(code), kind, participant_id, account_id, expires),
    )
    return {"code": code, "expires_at": expires}


@router.post("/accounts/{account_id}/reset-code", status_code=201)
def reset_code(account_id: UUID, user: dict = only("admin")):
    with get_connection() as conn:
        if not conn.execute("SELECT 1 FROM accounts WHERE account_id = %s", (account_id,)).fetchone():
            raise HTTPException(404, "There is no account like that.")
        audit.record(conn, "RESET_CODE_ISSUED", actor=user["account_id"], subject=account_id)
        return _issue_code(conn, "RESET", account_id=account_id)


@router.post("/participant-codes", status_code=201)
def joining_code(user: dict = only("admin")):
    """Set aside the next free sample for someone who wants to take part."""
    with get_connection() as conn:
        person = conn.execute(
            """
            SELECT participant_id FROM participants p
            WHERE NOT simulated
              AND NOT EXISTS (SELECT 1 FROM accounts a WHERE a.participant_id = p.participant_id)
              AND NOT EXISTS (SELECT 1 FROM one_time_codes c WHERE c.participant_id = p.participant_id
                              AND c.used_at IS NULL AND c.expires_at > CURRENT_TIMESTAMP)
            ORDER BY participant_id LIMIT 1 FOR UPDATE SKIP LOCKED
            """
        ).fetchone()
        if person is None:
            raise HTTPException(409, "Every sample already belongs to someone.")
        audit.record(conn, "JOINING_CODE_ISSUED", actor=user["account_id"], subject=person["participant_id"])
        return {**_issue_code(conn, "JOIN", participant_id=person["participant_id"]), **person}


@router.get("/audit")
def audit_log(before: int | None = None, user: dict = only("admin")):
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT e.id, e.timestamp, e.action, e.decision, e.reason, e.details, e.subject_id,
                   coalesce(a.name, e.actor_id) AS actor, coalesce(p.title, s.name, e.subject_id) AS subject
            FROM governance_audit e
            LEFT JOIN accounts a ON a.account_id::text = e.actor_id
            LEFT JOIN accounts s ON s.account_id::text = e.subject_id
            LEFT JOIN projects p ON p.project_id::text = e.subject_id
            WHERE %s::bigint IS NULL OR e.id < %s ORDER BY e.id DESC LIMIT 50
            """,
            (before, before),
        ).fetchall()


@router.post("/audit/verify")
def check_audit_log(user: dict = only("admin")):
    with get_connection() as conn:
        return audit.verify(conn)
