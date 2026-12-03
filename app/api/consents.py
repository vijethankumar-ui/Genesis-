"""A participant's own pages: what they agreed to, and what was asked about them."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel, field_validator

from app.core.config import PURPOSES, QUESTIONS_PER_PURPOSE
from app.core.security import only
from app.db.database import get_connection
from app.services import consent_service as consent

router = APIRouter(prefix="/consents", tags=["consent"])


class Permission(BaseModel):
    approved_purpose: str
    expiry_date: AwareDatetime
    subject_id: str | None = None  # only ever yourself; anyone else is refused

    @field_validator("approved_purpose")
    @classmethod
    def known_purpose(cls, value: str) -> str:
        if value not in PURPOSES:
            raise ValueError("That isn't one of the purposes people can agree to.")
        return value

    @field_validator("expiry_date")
    @classmethod
    def sensible_end(cls, value: datetime) -> datetime:
        now = datetime.now(timezone.utc)
        if not now < value < now + timedelta(days=366 * 5):
            raise ValueError("Please choose an end date in the next five years.")
        return value


@router.get("")
def my_permissions(user: dict = only("participant")):
    with get_connection() as conn:
        agreed = consent.current(conn, user["participant_id"])
        asked = conn.execute(
            """
            SELECT p.purpose, count(*) AS n FROM questions q JOIN projects p USING (project_id)
            WHERE q.participant_id = %s AND q.stopped_at IS NULL GROUP BY p.purpose
            """,
            (user["participant_id"],),
        ).fetchall()
    answered = {row["purpose"]: row["n"] for row in asked}
    return {
        "most_questions": QUESTIONS_PER_PURPOSE,
        "purposes": [
            {"purpose": key, "label": label, "policy_id": agreed[key]["policy_id"] if key in agreed else None,
             "until": agreed[key]["expiry_date"] if key in agreed else None, "answered": answered.get(key, 0)}
            for key, label in PURPOSES.items()
        ],
    }


@router.post("", status_code=201)
def give_permission(data: Permission, user: dict = only("participant")):
    if data.subject_id not in (None, user["participant_id"]):
        raise HTTPException(403, "Only the person themself can agree to this.")
    with get_connection() as conn:
        return consent.give(conn, user["participant_id"], data.approved_purpose, data.expiry_date, actor=user["account_id"])


@router.post("/{policy_id}/revoke")
def withdraw_permission(policy_id: UUID, user: dict = only("participant", "admin")):
    mine = user["participant_id"] if user["role"] == "participant" else None
    with get_connection() as conn:
        policy = consent.withdraw(conn, policy_id, actor=user["account_id"], participant_id=mine)
    if policy is None:
        raise HTTPException(404, "There is no active permission like that.")
    return policy


@router.get("/questions")
def asked_about_me(user: dict = only("participant")):
    """Who asked what. The answers stay out: a health result needs someone to explain it."""
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT q.question_id, q.asked_at, q.variant_id, v.gene, v.about, q.stopped_at,
                   p.title AS project, p.purpose, a.organisation
            FROM questions q
            JOIN projects p USING (project_id)
            JOIN accounts a ON a.account_id = p.owner_id
            LEFT JOIN variants v USING (variant_id)
            WHERE q.participant_id = %s ORDER BY q.asked_at DESC LIMIT 200
            """,
            (user["participant_id"],),
        ).fetchall()
