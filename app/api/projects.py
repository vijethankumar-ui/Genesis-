"""Research projects. An admin approves each one for a single purpose."""

import csv
import io
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, field_validator

from app.core.config import MIN_GROUP, PURPOSES
from app.core.security import only
from app.db.database import get_connection
from app.services import audit_service as audit
from app.services import consent_service as consent
from app.services import question_service as questions

router = APIRouter(prefix="/projects", tags=["projects"])


class NewProject(BaseModel):
    title: str = Field(min_length=3, max_length=100)
    summary: str = Field(min_length=10, max_length=600)
    purpose: str

    @field_validator("purpose")
    @classmethod
    def known_purpose(cls, value: str) -> str:
        if value not in PURPOSES:
            raise ValueError("Please choose a purpose from the list.")
        return value


class Decision(BaseModel):
    decision: Literal["APPROVED", "DECLINED", "CLOSED"]
    note: str | None = Field(default=None, max_length=300)


class Member(BaseModel):
    email: str = Field(min_length=3, max_length=320)


def _mine(conn, project_id: UUID, user: dict) -> dict:
    """The project, if this researcher is on it. Otherwise it might as well not exist."""
    project = conn.execute(
        """
        SELECT p.* FROM projects p JOIN project_members m USING (project_id)
        WHERE p.project_id = %s AND m.account_id = %s
        """,
        (project_id, user["account_id"]),
    ).fetchone()
    if project is None:
        raise HTTPException(404, "You aren't on a project like that.")
    return project


@router.get("")
def list_projects(user: dict = only("researcher", "admin")):
    """A researcher's own projects, or all of them for an admin."""
    with get_connection() as conn:
        projects = conn.execute(
            """
            SELECT p.*, o.name AS owner, o.organisation,
                   (SELECT json_agg(json_build_object('name', a.name, 'email', a.email) ORDER BY a.name)
                    FROM project_members m JOIN accounts a USING (account_id)
                    WHERE m.project_id = p.project_id) AS members
            FROM projects p JOIN accounts o ON o.account_id = p.owner_id
            WHERE %s OR EXISTS (SELECT 1 FROM project_members m
                                WHERE m.project_id = p.project_id AND m.account_id = %s)
            ORDER BY p.created_at DESC
            """,
            (user["role"] == "admin", user["account_id"]),
        ).fetchall()
        for project in projects:
            project["purpose_label"] = PURPOSES.get(project["purpose"], project["purpose"])
            project["people"] = consent.count_who_agreed(conn, project["purpose"])
    for project in projects:
        project["group"] = {**questions.group_budget(project["project_id"]), "smallest": MIN_GROUP}
    return projects


@router.post("", status_code=201)
def propose_project(data: NewProject, user: dict = only("researcher")):
    project_id = uuid4()
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO projects (project_id, title, summary, purpose, owner_id) VALUES (%s, %s, %s, %s, %s)",
            (project_id, data.title.strip(), data.summary.strip(), data.purpose, user["account_id"]),
        )
        conn.execute("INSERT INTO project_members VALUES (%s, %s)", (project_id, user["account_id"]))
        audit.record(conn, "PROJECT_PROPOSED", actor=user["account_id"], subject=project_id, purpose=data.purpose)
    return {"project_id": project_id, "status": "PENDING"}


@router.post("/{project_id}/decision")
def decide(project_id: UUID, data: Decision, user: dict = only("admin")):
    allowed_from = {"APPROVED": ["PENDING"], "DECLINED": ["PENDING"], "CLOSED": ["APPROVED"]}[data.decision]
    with get_connection() as conn:
        changed = conn.execute(
            "UPDATE projects SET status = %s, note = %s WHERE project_id = %s AND status = ANY(%s)",
            (data.decision, data.note, project_id, allowed_from),
        ).rowcount
        if not changed:
            raise HTTPException(409, "That project has already been decided.")
        audit.record(conn, f"PROJECT_{data.decision}", actor=user["account_id"], subject=project_id, reason=data.note or "")
    return {"status": data.decision}


@router.post("/{project_id}/members")
def add_member(project_id: UUID, data: Member, user: dict = only("researcher")):
    with get_connection() as conn:
        if _mine(conn, project_id, user)["owner_id"] != user["account_id"]:
            raise HTTPException(403, "Only the person who started the project can add people.")
        colleague = conn.execute(
            "SELECT account_id, name FROM accounts WHERE email = %s AND role = 'researcher' AND status = 'ACTIVE'",
            (data.email.strip().lower(),),
        ).fetchone()
        if colleague is None:
            raise HTTPException(404, "There is no approved researcher with that email.")
        conn.execute("INSERT INTO project_members VALUES (%s, %s) ON CONFLICT DO NOTHING", (project_id, colleague["account_id"]))
        audit.record(conn, "PROJECT_MEMBER_ADDED", actor=user["account_id"], subject=project_id, member=colleague["account_id"])
    return {"name": colleague["name"]}


@router.get("/{project_id}/participants")
def people_to_ask_about(project_id: UUID, search: str = "", user: dict = only("researcher")):
    """Research IDs of people who agreed to this project's purpose."""
    with get_connection() as conn:
        project = _mine(conn, project_id, user)
        found = consent.people_who_agreed(conn, project["purpose"], search.strip()[:20], limit=8)
    return [person["participant_id"] for person in found]


@router.get("/{project_id}/participants/{participant_id}/budget")
def questions_left(project_id: UUID, participant_id: str, user: dict = only("researcher")):
    with get_connection() as conn:
        project = _mine(conn, project_id, user)
        policy = consent.current(conn, participant_id).get(project["purpose"])
    if policy is None:
        raise HTTPException(404, "This person hasn't agreed to this kind of research.")
    return questions.person_budget().get_status(**questions.person_scope(participant_id, project))


@router.get("/{project_id}/questions")
def asked(project_id: UUID, user: dict = only("researcher")):
    with get_connection() as conn:
        _mine(conn, project_id, user)
        return questions.history(conn, project_id)


@router.get("/{project_id}/questions.csv")
def download(project_id: UUID, user: dict = only("researcher")):
    with get_connection() as conn:
        _mine(conn, project_id, user)
        rows = questions.history(conn, project_id)
        audit.record(conn, "ANSWERS_DOWNLOADED", actor=user["account_id"], subject=project_id, rows=len(rows))
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["asked_at", "asked_by", "about", "variant", "answer"])
    for row in rows:
        # A name starting with = + - @ would run as a formula in a spreadsheet.
        name = "'" + row["asked_by"] if row["asked_by"][:1] in "=+-@\t\r" else row["asked_by"]
        writer.writerow([row["asked_at"].isoformat(), name, row["participant_id"] or "group", row["variant_id"],
                         f"refused ({row['stopped_at']})" if row["stopped_at"] else _in_words(row["answer"])])
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="genesis-answers.csv"'})


def _in_words(answer: dict) -> str:
    result = answer["result"]
    if answer["query_type"] == "variant_presence":
        return {True: "yes", False: "no", None: "unknown"}[result]
    return f"{'fewer than 5' if result is None else f'about {result}'} of about {answer['group_size']}"
