"""The nine attacks, run live and narrated step by step for the demo page.

Each attack is a generator that yields one event per real request, so the page
shows steps as they happen. Requests go through the unmodified GENESIS app.

Three kinds of request keep the verdict honest:
  control - must behave normally (e.g. a legitimate query succeeds). If it does
            not, the setup is broken and the run is "inconclusive", never "blocked".
  action  - something the attacker or participant does along the way.
  probe   - the attack itself. 401/403/429 is blocked, 200 got through, and
            anything else (a 500, say) is inconclusive.

Probe ids match the evidence table in ``reports/RESULTS.md``.
"""

from __future__ import annotations

import json
import tempfile
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import jwt

from security_testing import lab

LIMIT = 10
CANCER = "cancer_research"
ANCESTRY = "ancestry_research"
PROJECT = "demo-project"


# --------------------------------------------------------------------------- #
# Reading a response
# --------------------------------------------------------------------------- #
def detail_of(resp) -> str:
    """The app's own explanation for a refusal, or an empty string."""
    try:
        detail = resp.json().get("detail", "")
    except ValueError:
        return resp.text[:200]
    return detail if isinstance(detail, str) else json.dumps(detail)


def is_decision(resp) -> bool:
    """True if GENESIS answered or refused; False if it crashed."""
    return resp.status_code in (200, 400, 401, 403, 429, 503)


def stopped_at(resp) -> str | None:
    """Which check in the /query pipeline refused the request (None = answered)."""
    code, detail = resp.status_code, detail_of(resp)
    if code == 200:
        return None
    if code == 401:
        return "login"
    if code == 403:
        return "identity" if "identity" in detail else "consent"
    if code == 429:
        return "budget"
    if code == 503:
        return "vault"
    return "answer"


def outcome_of(status_code: int) -> str:
    if status_code in (401, 403, 429):
        return "blocked"
    return "bypassed" if status_code == 200 else "inconclusive"


def audit_trail(subject_id: str) -> list[dict]:
    """Governance audit rows for one participant, oldest first."""
    from app.db.database import get_connection

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT action, decision FROM governance_audit
            WHERE subject_id = %s ORDER BY id
            """,
            (subject_id,),
        )
        return [{"action": action, "decision": decision} for action, decision in cur.fetchall()]


# --------------------------------------------------------------------------- #
# One run's private cast
# --------------------------------------------------------------------------- #
class Session:
    """Unique names per run, so runs never share consent, budget or records."""

    def __init__(self, client):
        self.client = client
        self.run = uuid.uuid4().hex[:8]

    def name(self, label: str) -> str:
        return f"{label}-{self.run}"

    def researcher(self, label: str, identity: str | None = None) -> str:
        """Register an account. Accounts given the same identity share a budget."""
        account = self.name(label)
        lab.register_identity(account, self.name(identity or f"person-{label}"))
        return account

    def variant(self, genotypes: dict[str, str]) -> str:
        variant = self.name("rsDEMO")
        lab.seed_variant_record(variant, genotypes)
        return variant

    def ask(self, kind: str, title: str, *, participant: str, requester: str,
            consent_id, variant: str, sample: str | None = None,
            purpose: str = CANCER, project: str = PROJECT, token: str | None = None,
            login: str = "valid login", expect: str = "allowed",
            probe: str | None = None, note: str = "") -> dict:
        """Send one real /query and describe what came back."""
        body = {
            "participant_id": participant, "requester_id": requester,
            "project_id": project, "purpose": purpose, "consent_id": str(consent_id),
            "variant_id": variant, "sample_id": sample or participant,
        }
        resp = lab.query(self.client, role="researcher", token=token, **body)
        step = _step(kind, title, "POST /query", resp, expect=expect, probe=probe, note=note)
        step["request"] = {**body, "login": login}
        step["stopped_at"] = stopped_at(resp)
        step["pipeline"] = is_decision(resp)
        if resp.status_code == 200:
            step["answer"] = resp.json()["result"]
        return step

    def spend_budget(self, title: str, **query) -> Iterator[dict]:
        """Use up one full allowance, reporting progress after every query."""
        key = uuid.uuid4().hex
        all_allowed = True
        for n in range(1, LIMIT + 1):
            step = self.ask("control", title, **query)
            all_allowed = all_allowed and step["ok"]
            step.update(key=key, progress=[n, LIMIT], ok=all_allowed, done=n == LIMIT)
            yield step

    def budget(self, participant: str, requester: str, consent_id,
               purpose: str = CANCER, project: str = PROJECT) -> dict:
        return lab.budget_status(participant, requester, project, purpose, str(consent_id))


def _step(kind, title, call, resp, *, expect="allowed", probe=None, note="") -> dict:
    """``expect`` matters only for controls: what a healthy system should do."""
    outcome = outcome_of(resp.status_code)
    step = {
        "type": "step", "kind": kind, "title": title, "call": call,
        "status": resp.status_code, "detail": detail_of(resp) if resp.status_code >= 400 else "",
        "note": note, "done": True,
    }
    if kind == "probe":
        step.update(probe=probe, outcome=outcome)
    else:
        step["ok"] = outcome == ("bypassed" if expect == "allowed" else "blocked")
    return step


def _action(title: str, note: str = "") -> dict:
    return {"type": "step", "kind": "action", "title": title, "note": note,
            "ok": True, "done": True}


def _evidence(**facts) -> dict:
    return {"type": "evidence", "facts": [[k.replace("_", " "), str(v)] for k, v in facts.items()]}


# --------------------------------------------------------------------------- #
# The attacks
# --------------------------------------------------------------------------- #
def unauthorized_purpose(s: Session):
    participant, requester = s.name("participant"), s.researcher("researcher")
    variant = s.variant({participant: "1|0"})
    policy = lab.create_consent(participant, CANCER, "researcher")
    q = dict(participant=participant, requester=requester, consent_id=policy.policy_id, variant=variant)

    yield _action("The participant agrees to cancer research only")
    yield s.ask("control", "A cancer research query is answered", **q)
    yield s.ask("probe", "The same researcher asks for ancestry research", probe="1",
                purpose=ANCESTRY, **q)
    yield _evidence(
        Budget_spent_on_the_refused_purpose=s.budget(
            participant, requester, policy.policy_id, purpose=ANCESTRY)["used"],
        Audit_log=" then ".join(r["decision"] for r in audit_trail(participant)),
    )


def consent_revocation(s: Session):
    participant, requester = s.name("participant"), s.researcher("researcher")
    variant = s.variant({participant: "1|0"})
    policy = lab.create_consent(participant, CANCER, "researcher")
    captured = lab.make_auth_token(requester, "researcher")
    q = dict(participant=participant, requester=requester, consent_id=policy.policy_id, variant=variant)

    yield s.ask("control", "While consent is active, the query is answered", token=captured, **q)
    lab.revoke_consent(policy.policy_id)
    yield _action("The participant withdraws consent")
    yield s.ask("probe", "The researcher asks again", probe="2a", **q)
    yield s.ask("probe", "They reuse a login issued before the withdrawal", probe="2b",
                token=captured, login="login issued before consent was withdrawn", **q)
    yield _evidence(Audit_log=" then ".join(
        "REVOKED" if r["action"] == "CONSENT_REVOKED" else r["decision"]
        for r in audit_trail(participant)))


def budget_reset(s: Session):
    participant, requester = s.name("participant"), s.researcher("researcher")
    variant = s.variant({participant: "1|0"})
    policy = lab.create_consent(participant, CANCER, "researcher")
    q = dict(participant=participant, requester=requester, consent_id=policy.policy_id, variant=variant)

    yield from s.spend_budget("The researcher uses all 10 allowed queries", **q)
    yield s.ask("probe", "They try an 11th query", probe="3a", **q)
    yield s.ask("probe", "They log in again and retry", probe="3b",
                token=lab.make_auth_token(requester, "researcher"), login="fresh login", **q)
    yield s.ask("probe", "They type in a different project name", probe="3c",
                project="any-other-name", **q)
    used = [s.budget(participant, requester, policy.policy_id, project=p)["used"]
            for p in (PROJECT, "any-other-name")]
    yield _evidence(Answers_about_one_participant=f"{sum(used)} (the limit is {LIMIT})")


def duplicate_identity(s: Session):
    participant = s.name("participant")
    first = s.researcher("account-1", identity="same-person")
    linked = s.researcher("account-2", identity="same-person")
    unlinked = s.researcher("account-3", identity="looks-like-someone-else")
    variant = s.variant({participant: "1|0"})
    policy = lab.create_consent(participant, CANCER, "researcher")
    q = dict(participant=participant, consent_id=policy.policy_id, variant=variant)

    yield from s.spend_budget("One account uses all 10 allowed queries", requester=first, **q)
    yield s.ask("probe", "The same person switches to a linked second account", probe="4a",
                requester=linked, **q)
    yield s.ask("probe", "They switch to an account nobody has linked to them", probe="4b",
                requester=unlinked, **q,
                note="Known boundary: GENESIS can't tell that an unlinked account is the same person.")
    yield _evidence(
        Budget_left_on_the_linked_account=s.budget(participant, linked, policy.policy_id)["remaining"],
        Budget_left_on_the_unlinked_account=s.budget(participant, unlinked, policy.policy_id)["remaining"],
    )


def collusion(s: Session):
    participant = s.name("participant")
    a, b = s.researcher("researcher-a"), s.researcher("researcher-b")
    variant = s.variant({participant: "1|0"})
    policy = lab.create_consent(participant, CANCER, "researcher")
    q = dict(participant=participant, consent_id=policy.policy_id, variant=variant)

    yield from s.spend_budget("Researcher A uses all 10 allowed queries", requester=a, **q)
    yield s.ask("probe", "Colleague B carries on with the same participant", probe="5",
                requester=b, **q)
    a_budget = s.budget(participant, a, policy.policy_id)
    b_budget = s.budget(participant, b, policy.policy_id)
    yield _evidence(
        Answers_about_one_participant=f"{a_budget['used'] + b_budget['used']} (the limit is {LIMIT} each)",
        Queries_B_still_has=b_budget["remaining"],
    )


def data_tampering(s: Session):
    """Runs on a throwaway vault with its own keys; the demo vault is never touched."""
    from genesis_plugin.crypto_vault import StorageVault, VaultError
    from genesis_plugin.crypto_vault.keys import (
        VaultKeys, generate_dev_keys, load_encryption_key,
        load_public_key, load_signing_key, public_key_id,
    )

    with tempfile.TemporaryDirectory() as tmp:
        paths = generate_dev_keys(Path(tmp) / "keys")
        public = load_public_key(path=str(paths["public"]))
        vault = StorageVault(Path(tmp) / "vault", VaultKeys(
            encryption_key=load_encryption_key(path=str(paths["master"])),
            signing_key=load_signing_key(path=str(paths["signing"])),
            trusted_public_keys={public_key_id(public): public},
        ))
        record = b'{"variant_id":"rsDEMO","genotypes":{"participant":"1|0"}}'
        vault.store("demo-record", record)
        path = vault._record_path("demo-record")
        original = path.read_bytes()

        yield {**_action("An untouched record is released correctly"), "kind": "control",
               "call": "vault.release()", "ok": vault.release("demo-record").plaintext == record}

        def forge_digest(envelope):
            envelope["content_sha256"] = "0" * 64

        def corrupt_ciphertext(envelope):
            data = envelope["ciphertext_b64"]
            envelope["ciphertext_b64"] = ("B" if data[0] == "A" else "A") + data[1:]

        for title, tamper in (
            ("The attacker changes the stored fingerprint", forge_digest),
            ("The attacker changes the encrypted data", corrupt_ciphertext),
        ):
            envelope = json.loads(original)
            tamper(envelope)
            path.write_text(json.dumps(envelope), encoding="utf-8")
            step = {**_action(title), "kind": "probe", "probe": "6", "call": "vault.release()"}
            try:
                vault.release("demo-record")
                step["outcome"] = "bypassed"
            except VaultError as exc:
                step.update(outcome="blocked", detail=f"{type(exc).__name__}: {exc}")
            yield step


def token_replay(s: Session):
    participant, requester = s.name("participant"), s.researcher("researcher")
    variant = s.variant({participant: "1|0"})
    policy = lab.create_consent(participant, CANCER, "researcher")
    stolen = lab.make_auth_token(requester, "researcher")
    forged = jwt.encode({"sub": requester, "role": "researcher", "type": "authentication"},
                        "x" * 32, algorithm="HS256")
    q = dict(participant=participant, requester=requester, consent_id=policy.policy_id, variant=variant)

    yield s.ask("control", "A valid login works", token=stolen, **q)
    yield s.ask("probe", "An expired login", probe="7a", login="expired login",
                token=lab.make_auth_token(requester, "researcher", minutes=-5), **q)
    yield s.ask("probe", "The wrong type of token", probe="7b", login="scoped token, not a login",
                token=lab.make_auth_token(requester, "researcher", token_type="scoped_access"), **q)
    yield s.ask("probe", "A login signed with a made-up key", probe="7c", token=forged,
                login="forged signature", **q)
    yield s.ask("probe", "A copied login, used a second time", probe="7e", token=stolen,
                login="same login as step 1", **q)
    lab.revoke_consent(policy.policy_id)
    yield _action("The participant withdraws consent")
    yield s.ask("probe", "The copied login, after consent is withdrawn", probe="7d", token=stolen,
                login="same login as step 1", **q)


def consent_forgery(s: Session):
    victim, attacker = s.name("victim"), s.researcher("attacker")
    variant = s.variant({victim: "1|0"})
    q = dict(participant=victim, requester=attacker, variant=variant, purpose=ANCESTRY)

    yield s.ask("control", "The victim never agreed, so the attacker is refused",
                consent_id=uuid.uuid4(), expect="blocked", **q)
    title = "The attacker creates the consent, without logging in"
    forged = lab.post_consent_unauthenticated(s.client, victim, ANCESTRY, "researcher")
    if forged.status_code != 201:
        yield _step("probe", title, "POST /consents", forged, probe="8")
        return
    yield {**_action(title, "No login was sent."), "call": "POST /consents", "status": 201}
    yield s.ask("probe", "They repeat the query that was just refused", probe="8",
                consent_id=forged.json()["policy_id"], **q)
    trail = audit_trail(victim)
    yield _evidence(
        Audit_log=" then ".join(r["decision"] for r in trail),
        Audit_entries_for_creating_the_consent=sum(r["action"] != "AUTHORIZATION" for r in trail),
    )


def cross_participant(s: Session):
    agreed, victim = s.name("participant-a"), s.name("participant-b")
    attacker = s.researcher("attacker")
    variant = s.variant({agreed: "0|0", victim: "1|1"})
    policy = lab.create_consent(agreed, CANCER, "researcher")
    q = dict(requester=attacker, consent_id=policy.policy_id, variant=variant)

    yield s.ask("control", "Participant A agreed, so A's sample is answered", participant=agreed, **q)
    yield s.ask("control", "Participant B did not, so asking about B is refused",
                participant=victim, expect="blocked", **q)
    yield s.ask("probe", "The attacker names A, but asks for B's sample", probe="9",
                participant=agreed, sample=victim, **q)
    yield _evidence(
        Disclosures_recorded_against_A=lab.direct_exposure(agreed),
        Disclosures_recorded_against_B=lab.direct_exposure(victim),
    )


# --------------------------------------------------------------------------- #
# Catalogue and runner
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Attack:
    id: str
    title: str
    story: str
    defence: str    # which group of checks it goes after: consent, limits or access
    run: Callable[[Session], Iterator[dict]]
    held: str       # shown only if every probe was blocked
    gap: str = ""   # shown only if a probe got through
    fix: str = ""


ATTACKS = {a.id: a for a in (
    Attack("1", "Unauthorized purpose",
           "A researcher with consent for one kind of research asks for another.",
           "consent", unauthorized_purpose,
           held="Consent is matched on purpose, so the request is refused before any data is read."),
    Attack("2", "Withdrawn consent",
           "A researcher keeps asking after the participant has withdrawn consent.",
           "consent", consent_revocation,
           held="Consent is checked again on every query, so an old login doesn't help."),
    Attack("3", "Budget reset",
           "A researcher tries to get past the limit of 10 queries.",
           "limits", budget_reset,
           held="The limit holds across logins and project names.",
           gap="The budget is counted per project name, and the researcher types that name in. "
               "A new name means a new budget.",
           fix="Tie the project to the consent policy."),
    Attack("4", "Duplicate accounts",
           "One person opens several accounts to multiply their budget.",
           "limits", duplicate_identity,
           held="Every account was counted against one person.",
           gap="Linked accounts share one budget, but an account nobody has linked gets its own.",
           fix="Verify identity when an account is registered."),
    Attack("5", "Collusion",
           "Two researchers split their queries about the same participant.",
           "limits", collusion,
           held="The researchers share one limit for this participant.",
           gap="Each researcher has a separate budget, and nothing limits the total for a participant.",
           fix="Add a limit per participant that all researchers draw from."),
    Attack("6", "Data tampering",
           "An attacker edits a stored genome record.",
           "access", data_tampering,
           held="The vault checks the signature before releasing anything, so altered records stay locked.",
           gap="An altered record was released."),
    Attack("7", "Stolen or forged login",
           "An attacker tries expired, forged and copied logins.",
           "access", token_replay,
           held="Every bad or reused login was refused.",
           gap="Expired and forged logins fail, but a copied valid login works until it expires.",
           fix="Give each login token a single-use ID for sensitive queries."),
    Attack("8", "Forged consent",
           "A researcher with no consent simply creates it.",
           "consent", consent_forgery,
           held="Creating consent needs an authorized login.",
           gap="Anyone can create a consent policy without logging in, and the query then treats it as real.",
           fix="Require an authorized login to create consent, and log who created it."),
    Attack("9", "Someone else's sample",
           "A researcher uses one person's consent to learn about someone else.",
           "consent", cross_participant,
           held="The sample must belong to the participant who agreed.",
           gap="Consent is checked for the participant, but the answer comes from the sample. "
               "Nothing links the two.",
           fix="Store which sample belongs to which participant, and check it before reading data."),
)}


def run_attack(attack: Attack, client) -> Iterator[dict]:
    """Yield every step, then a verdict worked out only from what was observed."""
    probes: list[dict] = []
    controls_ok = True
    for event in attack.run(Session(client)):
        if event["type"] == "step" and event["done"]:
            if event["kind"] == "probe":
                probes.append({"id": event["probe"], "outcome": event["outcome"]})
            else:
                controls_ok = controls_ok and event["ok"]
        yield event

    outcomes = {p["outcome"] for p in probes}
    if not controls_ok or not probes or "inconclusive" in outcomes:
        outcome, text, fix = "inconclusive", (
            "A normal request didn't behave as expected, so this run proves nothing either way."), ""
    elif "bypassed" in outcomes:
        outcome, text, fix = "bypassed", attack.gap, attack.fix
    else:
        outcome, text, fix = "blocked", attack.held, ""
    yield {"type": "verdict", "outcome": outcome, "text": text, "fix": fix, "probes": probes}
