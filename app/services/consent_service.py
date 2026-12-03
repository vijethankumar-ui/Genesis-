"""Who agreed to what. A permission covers one person, one purpose, until a date."""

from datetime import datetime
from uuid import uuid4

from app.services import audit_service as audit

GENOMIC_DATA = "genomic_variant_data"
RESEARCHER = "researcher"

_VALID = "status = 'ACTIVE' AND expiry_date > CURRENT_TIMESTAMP"
_COVERS = "data_scope = %(scope)s AND approved_purpose = %(purpose)s AND recipient_role = %(role)s"


def _what(purpose: str) -> dict:
    return {"scope": GENOMIC_DATA, "purpose": purpose, "role": RESEARCHER}


def give(conn, participant_id: str, purpose: str, until: datetime, *, actor) -> dict:
    """Give permission, replacing any earlier one for the same purpose."""
    conn.execute(
        f"""
        UPDATE consent_policies SET status = 'REVOKED', revoked_at = CURRENT_TIMESTAMP, revoked_by = %(actor)s
        WHERE subject_id = %(participant)s AND {_COVERS} AND status = 'ACTIVE'
        """,
        {**_what(purpose), "participant": participant_id, "actor": str(actor)},
    )
    policy = conn.execute(
        """
        INSERT INTO consent_policies (policy_id, subject_id, data_scope, approved_purpose,
                                      recipient_role, expiry_date, created_by)
        VALUES (%(id)s, %(participant)s, %(scope)s, %(purpose)s, %(role)s, %(until)s, %(actor)s)
        RETURNING policy_id, approved_purpose, expiry_date, status
        """,
        {**_what(purpose), "id": uuid4(), "participant": participant_id, "until": until, "actor": str(actor)},
    ).fetchone()
    audit.record(conn, "CONSENT_GIVEN", actor=actor, subject=participant_id,
                 purpose=purpose, policy_id=policy["policy_id"], until=until.date())
    return policy


def withdraw(conn, policy_id, *, actor, participant_id: str | None = None) -> dict | None:
    """Withdraw an active permission. With a participant_id, only if it is theirs."""
    policy = conn.execute(
        """
        UPDATE consent_policies SET status = 'REVOKED', revoked_at = CURRENT_TIMESTAMP, revoked_by = %s
        WHERE policy_id = %s AND status = 'ACTIVE' AND (%s::text IS NULL OR subject_id = %s)
        RETURNING policy_id, subject_id, approved_purpose, expiry_date, status
        """,
        (str(actor), policy_id, participant_id, participant_id),
    ).fetchone()
    if policy:
        audit.record(conn, "CONSENT_WITHDRAWN", actor=actor, subject=policy["subject_id"],
                     purpose=policy["approved_purpose"], policy_id=policy_id)
    return policy


def current(conn, participant_id: str) -> dict[str, dict]:
    """One person's valid permissions, by purpose."""
    rows = conn.execute(
        f"""
        SELECT policy_id, approved_purpose, expiry_date FROM consent_policies
        WHERE subject_id = %s AND data_scope = %s AND recipient_role = %s AND {_VALID}
        """,
        (participant_id, GENOMIC_DATA, RESEARCHER),
    ).fetchall()
    return {row["approved_purpose"]: row for row in rows}


def authorize(conn, participant_id: str, purpose: str, *, actor) -> str | None:
    """The permission that allows this, or None. Either way the decision is logged."""
    policy = conn.execute(
        f"SELECT policy_id FROM consent_policies WHERE subject_id = %(participant)s AND {_COVERS} AND {_VALID}",
        {**_what(purpose), "participant": participant_id},
    ).fetchone()
    audit.record(conn, "AUTHORIZATION", actor=actor, subject=participant_id, purpose=purpose,
                 decision="PERMIT" if policy else "DENY", policy_id=policy and policy["policy_id"],
                 reason="They agreed to this purpose." if policy else "They have no active permission for this purpose.")
    return str(policy["policy_id"]) if policy else None


def people_who_agreed(conn, purpose: str, search: str = "", limit: int | None = None) -> list[dict]:
    """Everyone with a valid permission for this purpose."""
    return conn.execute(
        f"""
        SELECT p.participant_id, p.sample_id FROM participants p
        JOIN consent_policies c ON c.subject_id = p.participant_id
        WHERE {_COVERS} AND {_VALID} AND p.participant_id ILIKE %(search)s
        ORDER BY p.participant_id LIMIT %(limit)s
        """,
        {**_what(purpose), "search": f"%{search}%", "limit": limit},
    ).fetchall()


def count_who_agreed(conn, purpose: str) -> int:
    return conn.execute(
        f"SELECT count(*) AS n FROM consent_policies WHERE {_COVERS} AND {_VALID}", _what(purpose)
    ).fetchone()["n"]
