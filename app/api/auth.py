"""Joining, signing in and out, and changing a password."""

from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, model_validator

from app.core import config, security
from app.db.database import get_connection
from app.services import audit_service as audit

router = APIRouter(prefix="/auth", tags=["accounts"])


class Join(BaseModel):
    role: Literal["participant", "researcher"]
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=10, max_length=200)
    organisation: str | None = Field(default=None, max_length=150)
    code: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def check_details(self):
        self.name = self.name.strip()
        self.email = self.email.lower()
        self.organisation = (self.organisation or "").strip() or None
        if not self.name:
            raise ValueError("Please enter your name.")
        if self.role == "researcher" and not self.organisation:
            raise ValueError("Please enter where you work.")
        if self.role == "participant" and not self.code:
            raise ValueError("Please enter your joining code.")
        return self


class SignIn(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=200)


class ChangePassword(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=10, max_length=200)


class ResetPassword(BaseModel):
    email: str = Field(max_length=320)
    code: str = Field(max_length=40)
    new: str = Field(min_length=10, max_length=200)


def _use_code(conn, code: str, kind: str) -> dict:
    """Mark a code as used and return it. The update makes sure only one request can."""
    row = conn.execute(
        """
        UPDATE one_time_codes SET used_at = CURRENT_TIMESTAMP
        WHERE code_hash = %s AND kind = %s AND used_at IS NULL AND expires_at > CURRENT_TIMESTAMP
        RETURNING participant_id, account_id
        """,
        (security.hash_code(code), kind),
    ).fetchone()
    if row is None:
        raise HTTPException(400, "That code isn't valid. It may have been used or run out, so ask for a new one.")
    return row


@router.post("/join", status_code=201)
def join(data: Join):
    account_id = uuid4()
    password_hash = security.hash_password(data.password)
    try:
        with get_connection() as conn:
            participant_id = _use_code(conn, data.code, "JOIN")["participant_id"] if data.role == "participant" else None
            status = "ACTIVE" if participant_id else "PENDING"
            conn.execute(
                """
                INSERT INTO accounts (account_id, email, name, role, status, organisation, participant_id, password_hash)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (account_id, data.email, data.name, data.role, status,
                 data.organisation if data.role == "researcher" else None, participant_id, password_hash),
            )
            audit.record(conn, "ACCOUNT_CREATED", actor=account_id, subject=participant_id, role=data.role)
    except UniqueViolation as exc:
        raise HTTPException(409, "There is already an account with that email.") from exc
    return {"status": status}


@router.post("/login")
def login(data: SignIn, request: Request, response: Response):
    key_id = security.check_proof(request)
    with get_connection() as conn:
        # FOR UPDATE: guesses for one account are checked one at a time, so the limit holds.
        account = conn.execute(
            """
            SELECT *, locked_until > CURRENT_TIMESTAMP AS locked FROM accounts WHERE email = %s FOR UPDATE
            """,
            (data.email.strip().lower(),),
        ).fetchone()
        known = account is not None and account["status"] != "DISABLED"
        if known and account["locked"]:
            raise HTTPException(429, f"Too many wrong passwords. Please wait {config.LOCK_MINUTES} minutes and try again.")
        correct = security.check_password(data.password, account["password_hash"] if known else security.NO_SUCH_ACCOUNT)
        token = None
        if known and correct:
            conn.execute("UPDATE accounts SET failed_logins = 0, locked_until = NULL WHERE account_id = %s", (account["account_id"],))
            token = security.start_session(conn, account["account_id"], key_id)
            audit.record(conn, "SIGNED_IN", actor=account["account_id"])
        elif known:
            locked = account["failed_logins"] + 1 >= config.MAX_FAILED_LOGINS
            conn.execute(
                """
                UPDATE accounts SET failed_logins = %s,
                    locked_until = CASE WHEN %s THEN CURRENT_TIMESTAMP + make_interval(mins => %s) END
                WHERE account_id = %s
                """,
                (0 if locked else account["failed_logins"] + 1, locked, config.LOCK_MINUTES, account["account_id"]),
            )
            audit.record(conn, "SIGN_IN_FAILED", actor=account["account_id"], decision="DENY", reason="Wrong password.")
    if token is None:
        raise HTTPException(401, "That email and password don't match.")
    # Scripts can't read it, other sites can't send it, and it is useless without the key.
    response.set_cookie(security.COOKIE, token, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", max_age=config.SESSION_HOURS * 3600)
    return {"status": account["status"], "role": account["role"]}


@router.post("/logout")
def logout(response: Response, user: dict = Depends(security.signed_in)):
    with get_connection() as conn:
        conn.execute("UPDATE sessions SET ended_at = CURRENT_TIMESTAMP WHERE session_id = %s", (user["session_id"],))
    response.delete_cookie(security.COOKIE)
    return {"signed_in": False}


@router.get("/me")
def me(user: dict = Depends(security.signed_in)):
    return {name: user[name] for name in ("account_id", "name", "email", "role", "status", "organisation", "participant_id")}


@router.post("/password")
def change_password(data: ChangePassword, user: dict = Depends(security.signed_in)):
    with get_connection() as conn:
        stored = conn.execute("SELECT password_hash FROM accounts WHERE account_id = %s", (user["account_id"],)).fetchone()
        if not security.check_password(data.current, stored["password_hash"]):
            raise HTTPException(400, "Your current password isn't right.")
        _set_password(conn, user["account_id"], data.new, keep=user["session_id"])
    return {"changed": True}


@router.post("/reset")
def reset_password(data: ResetPassword):
    with get_connection() as conn:
        account_id = _use_code(conn, data.code, "RESET")["account_id"]
        account = conn.execute("SELECT email FROM accounts WHERE account_id = %s", (account_id,)).fetchone()
        if account["email"] != data.email.strip().lower():
            raise HTTPException(400, "That code is for a different email.")
        _set_password(conn, account_id, data.new)
    return {"changed": True}


def _set_password(conn, account_id, password: str, keep=None) -> None:
    conn.execute(
        "UPDATE accounts SET password_hash = %s, failed_logins = 0, locked_until = NULL WHERE account_id = %s",
        (security.hash_password(password), account_id),
    )
    security.end_sessions(conn, account_id, keep=keep)
    audit.record(conn, "PASSWORD_CHANGED", actor=account_id)
