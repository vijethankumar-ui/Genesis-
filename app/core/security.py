"""Passwords, one-time codes, and sign-ins that can't be copied.

Signing in creates a session that is tied to a key pair made by the person's
browser. The browser signs every request with the private key, which scripts
can use but never read. So a stolen session token is useless by itself, and a
captured request can't be sent a second time. (This follows DPoP, RFC 9449.)
"""

import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import uuid4

import jwt
from fastapi import Depends, HTTPException, Request
from jwt.algorithms import ECAlgorithm

from app.core import config
from app.db.database import get_connection

COOKIE = "genesis_session"


# --------------------------------------------------------------------------- #
# Passwords and codes
# --------------------------------------------------------------------------- #
_N, _R, _P = 2**15, 8, 1  # scrypt: about 32 MB and a tenth of a second per guess


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${_scrypt(password, salt, _N, _R, _P).hex()}"


def check_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, expected = stored.split("$")
    actual = _scrypt(password, bytes.fromhex(salt), int(n), int(r), int(p))
    return secrets.compare_digest(actual, bytes.fromhex(expected))


# Checked when the email is unknown, so that takes as long as a wrong password.
NO_SUCH_ACCOUNT = hash_password(secrets.token_hex())

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I to mix up


def new_code() -> str:
    """80 random bits, as ABCD-EFGH-JKLM-NPQR."""
    letters = "".join(secrets.choice(_ALPHABET) for _ in range(16))
    return "-".join(letters[i:i + 4] for i in range(0, 16, 4))


def hash_code(code: str) -> str:
    letters = "".join(c for c in code.upper() if c.isalnum())
    return hashlib.sha256(letters.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# Signed requests
# --------------------------------------------------------------------------- #
def _refuse(message: str) -> HTTPException:
    return HTTPException(401, message)


def key_fingerprint(jwk: dict) -> str:
    """RFC 7638 thumbprint of an EC public key."""
    text = json.dumps({name: jwk[name] for name in ("crv", "kty", "x", "y")}, sort_keys=True, separators=(",", ":"))
    return base64.urlsafe_b64encode(hashlib.sha256(text.encode("utf-8")).digest()).rstrip(b"=").decode()


def check_proof(request: Request) -> str:
    """Check the request's signature and return the fingerprint of the key that made it."""
    proof = request.headers.get("DPoP")
    if not proof:
        raise _refuse("This request isn't signed.")
    try:
        header = jwt.get_unverified_header(proof)
        jwk = header["jwk"]
        if header["typ"] != "dpop+jwt" or header["alg"] != "ES256" or jwk["kty"] != "EC" or jwk["crv"] != "P-256" or "d" in jwk:
            raise ValueError("wrong kind of key")
        claims = jwt.decode(proof, ECAlgorithm.from_jwk(jwk), algorithms=["ES256"],
                            options={"require": ["iat", "jti"]}, leeway=config.PROOF_SECONDS)
        fingerprint, target = key_fingerprint(jwk), urlsplit(claims["htu"])
        age = datetime.now(timezone.utc).timestamp() - claims["iat"]
        if (claims["htm"], target.netloc, target.path) != (request.method, request.url.netloc, request.url.path):
            raise ValueError("signed for a different request")
        if abs(age) > config.PROOF_SECONDS:
            raise ValueError("too old")
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise _refuse("This request's signature isn't valid.") from exc

    proof_id = hashlib.sha256(f"{fingerprint}:{claims['jti']}".encode("utf-8")).hexdigest()
    expires = datetime.now(timezone.utc) + timedelta(seconds=2 * config.PROOF_SECONDS)
    with get_connection() as conn:
        first_use = conn.execute(
            "INSERT INTO used_proofs VALUES (%s, %s) ON CONFLICT DO NOTHING", (proof_id, expires)
        ).rowcount
        if secrets.randbelow(200) == 0:
            conn.execute("DELETE FROM used_proofs WHERE expires_at < CURRENT_TIMESTAMP")
    if not first_use:
        raise _refuse("This request was already used.")
    return fingerprint


# --------------------------------------------------------------------------- #
# Sessions
# --------------------------------------------------------------------------- #
def start_session(conn, account_id, key_id: str) -> str:
    """Create a session and return its token."""
    if not config.JWT_SECRET_KEY:
        raise RuntimeError("JWT_SECRET_KEY is missing from .env")
    session_id, now = uuid4(), datetime.now(timezone.utc)
    expires = now + timedelta(hours=config.SESSION_HOURS)
    conn.execute(
        "INSERT INTO sessions (session_id, account_id, key_id, expires_at) VALUES (%s, %s, %s, %s)",
        (session_id, account_id, key_id, expires),
    )
    return jwt.encode(
        {"sid": str(session_id), "sub": str(account_id), "type": "authentication",
         "cnf": {"jkt": key_id}, "iat": now, "exp": expires},
        config.JWT_SECRET_KEY, algorithm=config.JWT_ALGORITHM,
    )


def end_sessions(conn, account_id, keep=None) -> None:
    """Sign an account out everywhere, except in the session to keep."""
    conn.execute(
        """
        UPDATE sessions SET ended_at = CURRENT_TIMESTAMP
        WHERE account_id = %s AND ended_at IS NULL AND session_id IS DISTINCT FROM %s
        """,
        (account_id, keep),
    )


def signed_in(request: Request) -> dict:
    """The account making this request, with its session_id. Raises 401 if there isn't one."""
    scheme, _, bearer = request.headers.get("Authorization", "").partition(" ")
    token = bearer if scheme.lower() == "bearer" else request.cookies.get(COOKIE)
    if not token:
        raise _refuse("Please sign in.")
    try:
        claims = jwt.decode(token, config.JWT_SECRET_KEY, algorithms=[config.JWT_ALGORITHM],
                            options={"require": ["exp", "sid", "type", "cnf"]})
    except jwt.PyJWTError as exc:
        raise _refuse("Your sign-in has ended. Please sign in again.") from exc
    if claims["type"] != "authentication":
        raise _refuse("Please sign in.")
    key_id = check_proof(request)

    with get_connection() as conn:
        # The database decides, not the token: ending a session, disabling an
        # account or changing a role takes effect on the very next request.
        user = conn.execute(
            """
            UPDATE sessions s SET last_seen_at = CURRENT_TIMESTAMP
            FROM accounts a
            WHERE s.session_id = %s AND s.key_id = %s AND s.ended_at IS NULL
              AND s.expires_at > CURRENT_TIMESTAMP
              AND s.last_seen_at > CURRENT_TIMESTAMP - make_interval(mins => %s)
              AND a.account_id = s.account_id AND a.status <> 'DISABLED'
            RETURNING s.session_id, a.account_id, a.email, a.name, a.role, a.status,
                      a.organisation, a.participant_id
            """,
            (claims["sid"], key_id, config.SESSION_IDLE_MINUTES),
        ).fetchone()
    if user is None:
        raise _refuse("Your sign-in has ended. Please sign in again.")
    return user


def only(*roles: str):
    """Use as ``user: dict = only("admin")`` to let in approved accounts with these roles."""
    def check(user: dict = Depends(signed_in)) -> dict:
        if user["status"] != "ACTIVE":
            raise HTTPException(403, "Your account is waiting for approval.")
        if user["role"] not in roles:
            raise HTTPException(403, "Your account can't do that.")
        return user
    return Depends(check)
