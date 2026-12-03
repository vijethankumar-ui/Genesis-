"""Answering one question about the genome data, or refusing it.

Every question goes through the same checks, in this order:

    login     is the sign-in real, current and not copied?   (app.core.security)
    project   is this person on an approved project?
    consent   did the participant agree to the project's purpose?
    vault     is the stored record complete and unaltered?
    limit     are there questions left?
    answer    give the answer, and nothing else

The vault is only opened once the first three have passed, and the answer is only
returned once it has been counted and logged.
"""

import hmac
import json
import math
import random
from functools import lru_cache
from uuid import UUID, uuid4

from genesis_plugin.crypto_vault import StorageVault, aead
from genesis_plugin.crypto_vault.exceptions import VaultError
from genesis_plugin.crypto_vault.keys import load_vault_keys_from_env
from privacy.disclosure_budget import DisclosureBudget
from privacy.familial_exposure import FamilialExposure
from privacy.protected_query import execute_protected_query
from privacy.vault_repository import VaultRepository

from app.core import config
from app.db.database import get_connection
from app.services import audit_service as audit
from app.services import consent_service as consent

# Budgets are kept per project, not per researcher, so a second account or a
# colleague's account doesn't come with a second allowance.
TEAM = "project-team"
GROUP = "group"


class Refused(Exception):
    def __init__(self, stopped_at: str, message: str, status: int = 403):
        super().__init__(message)
        self.stopped_at, self.message, self.status = stopped_at, message, status


@lru_cache(maxsize=1)
def vault() -> VaultRepository:
    return VaultRepository(StorageVault.from_env(), index_path=config.VAULT_INDEX_PATH)


@lru_cache(maxsize=1)
def person_budget() -> DisclosureBudget:
    return DisclosureBudget(config.BUDGET_DB_PATH, default_limit=config.QUESTIONS_PER_PERSON,
                            overall_limit=config.QUESTIONS_PER_PURPOSE)


@lru_cache(maxsize=1)
def _group_budget() -> DisclosureBudget:
    return DisclosureBudget(config.BUDGET_DB_PATH, default_limit=config.GROUP_QUESTIONS)


@lru_cache(maxsize=1)
def exposure() -> FamilialExposure:
    return FamilialExposure(config.EXPOSURE_DB_PATH)


def person_scope(participant_id: str, project: dict) -> dict:
    """What a question about one person counts towards. It is tied to the purpose and
    not to one permission, so renewing a permission doesn't start the count again."""
    return {"participant_id": participant_id, "requester_id": TEAM, "project_id": str(project["project_id"]),
            "purpose": project["purpose"], "consent_id": project["purpose"]}


def group_budget(project_id) -> dict:
    return _group_budget().get_status(GROUP, TEAM, str(project_id), GROUP, GROUP)


# --------------------------------------------------------------------------- #
# Asking
# --------------------------------------------------------------------------- #
def ask(user: dict, request) -> dict:
    """Answer the question, or raise Refused naming the check that stopped it."""
    project = _check_project(user, request)
    try:
        answer = _about_one_person(user, project, request) if request.query_type == "variant_presence" \
            else _about_the_group(user, project, request)
    except Refused as refusal:
        _log(user, project, request, stopped_at=refusal.stopped_at)
        raise
    _log(user, project, request, answer=answer)
    return answer


def _check_project(user: dict, request) -> dict:
    if request.requester_id not in (None, str(user["account_id"])):
        raise Refused("project", "You can only ask as yourself.")
    with get_connection() as conn:
        project = conn.execute(
            """
            SELECT p.* FROM projects p JOIN project_members m USING (project_id)
            WHERE p.project_id::text = %s AND m.account_id = %s AND p.status = 'APPROVED'
            """,
            (request.project_id, user["account_id"]),
        ).fetchone()
        if project is None:
            reason = "You aren't on an approved project like that."
        elif request.purpose not in (None, project["purpose"]):
            reason = "This project isn't approved for that purpose."
        elif not conn.execute("SELECT 1 FROM variants WHERE variant_id = %s", (request.variant_id,)).fetchone():
            # "No" would be a wrong answer here, and wouldn't be worth a question.
            raise Refused("answer", "That variant isn't in the data.", status=404)
        else:
            return project
        audit.record(conn, "AUTHORIZATION", actor=user["account_id"], subject=request.participant_id,
                     decision="DENY", reason=reason, project=request.project_id[:100])
    raise Refused("project", reason)


def _about_one_person(user: dict, project: dict, request) -> dict:
    if not request.participant_id:
        raise Refused("consent", "Please choose a person to ask about.", status=400)
    with get_connection() as conn:
        policy_id = consent.authorize(conn, request.participant_id, project["purpose"], actor=user["account_id"])
        person = conn.execute("SELECT sample_id FROM participants WHERE participant_id = %s", (request.participant_id,)).fetchone()
    if policy_id is None:
        raise Refused("consent", "This person hasn't agreed to this kind of research.")
    if request.consent_id not in (None, policy_id):
        raise Refused("consent", "That isn't the permission this person gave.")
    # The sample is looked up, never taken from the caller, so one person's
    # permission can't open someone else's record.
    if request.sample_id not in (None, person["sample_id"]):
        raise Refused("consent", "That sample doesn't belong to this person.")

    scope = person_scope(request.participant_id, project)
    result = _answer(
        "There are no questions left about this person.",
        records=_open_record(user, request.variant_id), query_type="variant_presence", variant_id=request.variant_id,
        sample_id=person["sample_id"], budget=person_budget(), familial_exposure=exposure(), **scope,
    )
    return {"query_type": "variant_presence", "variant_id": request.variant_id, "result": result,
            "budget": person_budget().get_status(**scope)}


def _about_the_group(user: dict, project: dict, request) -> dict:
    """Count carriers among the people who agreed to this purpose, and nobody else.

    The count is blurred and rounded, so comparing it before and after one person
    joins or leaves says next to nothing about that person.
    """
    with get_connection() as conn:
        samples = {person["sample_id"] for person in consent.people_who_agreed(conn, project["purpose"])}
        audit.record(conn, "AUTHORIZATION", actor=user["account_id"], subject=GROUP, purpose=project["purpose"],
                     decision="PERMIT" if len(samples) >= config.MIN_GROUP else "DENY",
                     reason="Counted only people who agreed to this purpose.", people=len(samples))
    if len(samples) < config.MIN_GROUP:
        raise Refused("consent", f"Fewer than {config.MIN_GROUP} people have agreed, so a count could point to someone.")

    records = [
        {**record, "genotypes": {sample: value for sample, value in record["genotypes"].items() if sample in samples}}
        for record in _open_record(user, request.variant_id)
    ]
    count = _answer(
        "This project has no group questions left.",
        records=records, query_type="variant_count", variant_id=request.variant_id, budget=_group_budget(),
        participant_id=GROUP, requester_id=TEAM, project_id=str(project["project_id"]), purpose=GROUP, consent_id=GROUP,
    )
    count = min(count + _blur(request.variant_id, samples), len(samples))
    return {"query_type": "variant_count", "variant_id": request.variant_id,
            "result": _rounded(count) if count >= config.COUNT_STEP else None,
            "group_size": _rounded(len(samples)), "budget": group_budget(project["project_id"])}


def _blur(variant_id: str, samples: set[str]) -> int:
    """A small random number to add to a count, usually between -5 and 5.

    It comes from a secret key, the variant and the exact group. So asking again gives
    the same answer, which means it can't be averaged away, but one person more or
    less gives an unrelated number. (This is the geometric mechanism from differential
    privacy. Rounding alone would show a change whenever the count sat between two steps.)
    """
    group = "|".join([variant_id, *sorted(samples)]).encode("utf-8")
    chance = random.Random(hmac.digest(_answer_key(), b"genesis-count:" + group, "sha256"))
    up, down = (int(math.log(1 - chance.random()) / -config.COUNT_PRIVACY) for _ in range(2))
    return up - down


def _rounded(count: int) -> int:
    return config.COUNT_STEP * round(count / config.COUNT_STEP)


def _open_record(user: dict, variant_id: str) -> list[dict]:
    """The vault checks the signature, the encryption and the fingerprint before releasing anything."""
    try:
        return vault().get_variant_records(variant_id)
    except (VaultError, ValueError, OSError) as exc:
        with get_connection() as conn:
            audit.record(conn, "VAULT_REFUSED", actor=user["account_id"], subject=variant_id,
                         decision="DENY", reason=type(exc).__name__)
        raise Refused("vault", "This record didn't pass its safety check, so it stayed locked.", status=503) from exc


def _answer(used_up: str, **query):
    try:
        return execute_protected_query(**query)
    except PermissionError as exc:
        raise Refused("limit", used_up, status=429) from exc
    except ValueError as exc:
        raise Refused("answer", "There is no reading for this in the data.", status=404) from exc


# --------------------------------------------------------------------------- #
# History. Answers are genetic data too, so they are stored encrypted.
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def _answer_key() -> bytes:
    return load_vault_keys_from_env().encryption_key


def _log(user: dict, project: dict, request, *, stopped_at: str | None = None, answer: dict | None = None) -> None:
    question_id, sealed = uuid4(), None
    if answer:
        kept = {name: answer.get(name) for name in ("query_type", "result", "group_size")}
        nonce, text = aead.encrypt(_answer_key(), json.dumps(kept).encode("utf-8"), _label(question_id))
        sealed = nonce + text
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO questions (question_id, account_id, project_id, participant_id, variant_id, stopped_at, answer)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (question_id, user["account_id"], project["project_id"],
             request.participant_id if request.query_type == "variant_presence" else None,
             request.variant_id, stopped_at, sealed),
        )


def _label(question_id: UUID) -> bytes:
    """Ties an encrypted answer to its own row, so answers can't be swapped around."""
    return f"genesis-answer:{question_id}".encode("utf-8")


def history(conn, project_id, limit: int = 1000) -> list[dict]:
    rows = conn.execute(
        """
        SELECT q.question_id, q.asked_at, a.name AS asked_by, q.participant_id, q.variant_id,
               v.gene, v.alternate, q.stopped_at, q.answer
        FROM questions q JOIN accounts a USING (account_id) LEFT JOIN variants v USING (variant_id)
        WHERE q.project_id = %s ORDER BY q.asked_at DESC LIMIT %s
        """,
        (project_id, limit),
    ).fetchall()
    for row in rows:
        if row["answer"]:
            nonce, text = row["answer"][:aead.NONCE_LEN], row["answer"][aead.NONCE_LEN:]
            row["answer"] = json.loads(aead.decrypt(_answer_key(), nonce, text, _label(row["question_id"])))
    return rows
