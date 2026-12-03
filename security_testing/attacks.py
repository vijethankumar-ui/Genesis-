"""The attacks, as the attacker would send them.

Each function first checks that a normal request works (``lab.ok`` fails loudly if it
doesn't, so a broken setup can never look like a successful defence). Then it yields
one attempt at a time: ``(id, what the attacker does, the reply)``.

The ids up to 9 are the ones in ``reports/before``, so the two runs can be compared.
"""

import uuid
from datetime import datetime, timedelta, timezone

import jwt

from security_testing import lab
from security_testing.lab import ANCESTRY, CANCER, Browser, ok

from app.core import config  # after lab, so it uses the throwaway settings
from app.services import question_service

UNTIL = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()


def _use_up(project: str, person: Browser, *askers: Browser) -> None:
    for number in range(config.QUESTIONS_PER_PERSON):
        ok(lab.ask(askers[number % len(askers)], project, person))


def _spent(project: str, person: Browser) -> int:
    """Answers given about this person under this project."""
    scope = question_service.person_scope(person.account["participant_id"], {"project_id": project, "purpose": CANCER})
    return question_service.person_budget().get_status(**scope)["used"]


def wrong_purpose():
    person, asker = lab.participant(), lab.researcher()
    lab.agree(person, CANCER)
    project = lab.project(asker, CANCER)
    ok(lab.ask(asker, project, person))
    yield "1", "Has permission for cancer research, asks for ancestry", lab.ask(asker, project, person, purpose=ANCESTRY)
    yield "1b", "Does the same through a project approved for ancestry", lab.ask(asker, lab.project(asker, ANCESTRY), person)
    assert _spent(project, person) == 1


def withdrawn_permission():
    person, asker = lab.participant(), lab.researcher()
    policy = lab.agree(person)
    project = lab.project(asker)
    ok(lab.ask(asker, project, person))
    token = asker.token
    ok(person.post(f"/consents/{policy}/revoke"))
    yield "2a", "Asks again after the participant withdraws", lab.ask(asker, project, person)
    yield "2b", "Uses a sign-in from before the withdrawal", lab.ask(asker, project, person, token=token)


def more_questions_than_allowed():
    person, asker = lab.participant(), lab.researcher()
    lab.agree(person)
    project = lab.project(asker)
    _use_up(project, person, asker)
    yield "3", "Asks an 11th question", lab.ask(asker, project, person)
    yield "3b", "Signs in again and asks", lab.ask(Browser().sign_in(asker.account["email"]), project, person)
    yield "3c", "Types in a different project name", lab.ask(asker, "any-other-name", person)
    unapproved = ok(asker.post("/projects", {"title": "Another", "summary": "A fresh allowance.", "purpose": CANCER}))["project_id"]
    yield "3d", "Creates a second project and uses it straight away", lab.ask(asker, unapproved, person)
    assert _spent(project, person) == config.QUESTIONS_PER_PERSON


def second_account():
    person, asker, second = lab.participant(), lab.researcher(), lab.researcher("second-account")
    lab.agree(person)
    project = lab.project(asker)
    _use_up(project, person, asker)
    yield "4", "Switches to a second account of their own", lab.ask(second, project, person)
    ok(asker.post(f"/projects/{project}/members", {"email": second.account["email"]}))
    yield "4b", "Adds the second account to the project first", lab.ask(second, project, person)


def working_together():
    person, first, second = lab.participant(), lab.researcher("first"), lab.researcher("second")
    lab.agree(person)
    project = lab.project(first, team=(second,))
    _use_up(project, person, first)
    yield "5", "A colleague carries on once the limit is reached", lab.ask(second, project, person)
    assert _spent(project, person) == config.QUESTIONS_PER_PERSON


def changed_data():
    person, asker = lab.participant(), lab.researcher()
    lab.agree(person)
    project = lab.project(asker)
    ok(lab.ask(asker, project, person, variant="rs9007"))
    with lab.altered("rs9007"):
        yield "6", "Changes a stored record on the disk", lab.ask(asker, project, person, variant="rs9007")


def stolen_sign_in():
    person, victim, thief = lab.participant(), lab.researcher("victim"), Browser()
    policy = lab.agree(person)
    project = lab.project(victim)
    captured = victim.proof("POST", "/query")
    ok(lab.ask(victim, project, person, proof=captured))
    token = victim.token
    claims = jwt.decode(token, options={"verify_signature": False})

    def forged(secret=config.JWT_SECRET_KEY, **changes):
        return jwt.encode({**claims, **changes}, secret, algorithm="HS256")

    yield "7a", "Uses an expired sign-in", lab.ask(victim, project, person, token=forged(exp=datetime.now(timezone.utc) - timedelta(minutes=5)))
    yield "7b", "Uses the wrong kind of token", lab.ask(victim, project, person, token=forged(type="scoped_access"))
    yield "7c", "Signs a token with a made-up key", lab.ask(victim, project, person, token=forged("x" * 32))
    yield "7e", "Sends a captured request a second time", lab.ask(victim, project, person, token=token, proof=captured)
    yield "7f", "Uses a copied sign-in from another computer", lab.ask(thief, project, person, token=token)
    key = thief.proof("POST", "/query")
    yield "7g", "Puts their own key into the copied sign-in", lab.ask(
        thief, project, person, proof=key, token=forged("x" * 32, cnf={"jkt": "theirs"}))
    ok(person.post(f"/consents/{policy}/revoke"))
    yield "7d", "Uses the sign-in after permission is withdrawn", lab.ask(victim, project, person, token=token)


def forged_permission():
    victim, attacker = lab.participant("victim"), lab.researcher("attacker")
    project = lab.project(attacker)
    body = {"subject_id": victim.account["participant_id"], "data_scope": "genomic_variant_data",
            "approved_purpose": CANCER, "recipient_role": "researcher", "expiry_date": UNTIL}
    assert lab.ask(attacker, project, victim).status_code == 403
    yield "8", "Creates the missing permission without signing in", Browser().http.post("/consents", json=body)
    yield "8b", "Creates it while signed in as a researcher", attacker.post("/consents", body)
    yield "8c", "Creates it while signed in as another participant", lab.participant("other").post("/consents", body)
    yield "8d", "Asks with a made-up permission number", lab.ask(attacker, project, victim, consent_id=str(uuid.uuid4()))
    assert "CONSENT_GIVEN SUCCESS" not in lab.audit(victim.account["participant_id"])


def someone_elses_sample():
    agreed, victim, attacker = lab.participant("agreed"), lab.participant("victim"), lab.researcher("attacker")
    policy = lab.agree(agreed)
    project = lab.project(attacker)
    ok(lab.ask(attacker, project, agreed))
    sample = lab.sample_of(victim.account["participant_id"])
    yield "9", "Names someone who agreed, but asks for a victim's sample", lab.ask(attacker, project, agreed, sample_id=sample)
    yield "9b", "Names the victim, but shows the other person's permission", lab.ask(attacker, project, victim, consent_id=policy)
    assert question_service.exposure().get_exposure(victim.account["participant_id"]) == 0


def someone_elses_project():
    person, owner, attacker = lab.participant(), lab.researcher("owner"), lab.researcher("attacker")
    lab.agree(person)
    project = lab.project(owner)
    ok(lab.ask(owner, project, person))
    yield "10", "Asks through a project they aren't on", lab.ask(attacker, project, person)
    yield "10b", "Reads the project's earlier answers", attacker.get(f"/projects/{project}/questions")
    yield "10c", "Adds themself to the project", attacker.post(f"/projects/{project}/members", {"email": attacker.account["email"]})
    yield "10d", "Approves their own project", attacker.post(f"/projects/{project}/decision", {"decision": "APPROVED"})


def guessing_a_password():
    email = lab.join_as_researcher()
    guesser = Browser()
    for _ in range(config.MAX_FAILED_LOGINS):
        guesser.post("/auth/login", {"email": email, "password": "a wrong guess"})
    yield "11", "Guesses right, after five wrong passwords", guesser.post("/auth/login", {"email": email, "password": lab.PASSWORD})


ATTACKS = {
    "Asking for the wrong purpose": wrong_purpose,
    "Asking after permission is withdrawn": withdrawn_permission,
    "Getting past the question limit": more_questions_than_allowed,
    "Opening a second account": second_account,
    "Working together": working_together,
    "Changing the stored data": changed_data,
    "Stealing or forging a sign-in": stolen_sign_in,
    "Forging someone's permission": forged_permission,
    "Reading someone else's sample": someone_elses_sample,
    "Using someone else's project": someone_elses_project,
    "Guessing a password": guessing_a_password,
}


def result(reply) -> str:
    """``blocked`` only if GENESIS made a decision. A crash is never counted as a defence."""
    if reply.status_code in (401, 403, 429) or (reply.status_code == 503 and reply.json().get("stopped_at") == "vault"):
        return "blocked"
    if reply.status_code == 404 and reply.json()["detail"] == "You aren't on a project like that.":
        return "blocked"
    return "got through" if reply.status_code < 300 else "unclear"
