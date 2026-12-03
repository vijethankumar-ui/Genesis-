"""Finding a variant and asking about it."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core.security import only
from app.db.database import get_connection
from app.services import question_service

router = APIRouter(tags=["questions"])


class Question(BaseModel):
    """The last four fields are optional because GENESIS already knows them. If one
    is sent it has to be right: it can narrow a question, never widen it."""

    project_id: str = Field(min_length=1, max_length=100)
    query_type: Literal["variant_presence", "variant_count"]
    variant_id: str = Field(min_length=1, max_length=200)
    participant_id: str | None = Field(default=None, max_length=100)
    requester_id: str | None = None
    purpose: str | None = None
    consent_id: str | None = None
    sample_id: str | None = None


@router.post("/query")
def ask(question: Question, user: dict = only("researcher")):
    return question_service.ask(user, question)


@router.get("/variants")
def find_variants(search: str = "", user: dict = only("researcher")):
    """Search by ID, gene or position. With no search, the well-known ones."""
    text = search.strip().lower()[:50]
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT * FROM variants
            WHERE CASE WHEN %(text)s = '' THEN about IS NOT NULL
                  ELSE starts_with(lower(variant_id), %(text)s) OR starts_with(lower(gene), %(text)s)
                       OR starts_with(position::text, %(digits)s) AND %(digits)s <> '' END
            ORDER BY about IS NULL, length(variant_id), position LIMIT 12
            """,
            {"text": text, "digits": text.replace(",", "") if text.replace(",", "").isdigit() else ""},
        ).fetchall()
