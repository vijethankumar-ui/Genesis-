"""Joining, signing in, roles, and the requests that must be refused."""

import uuid

import pytest

from app.core import config, security
from app.db.database import get_connection
from security_testing import lab
from security_testing.lab import Browser, ok


def test_a_researcher_can_do_nothing_until_approved():
    newcomer = Browser().sign_in(lab.join_as_researcher())
    assert newcomer.account["status"] == "PENDING"
    assert newcomer.get("/projects").status_code == 403
    assert newcomer.get("/variants").status_code == 403

    account_id = newcomer.account["account_id"]
    ok(lab.admin().post(f"/admin/accounts/{account_id}/status", {"status": "ACTIVE"}))
    assert ok(newcomer.get("/projects")) == []


def test_a_joining_code_works_once():
    code = ok(lab.admin().post("/admin/participant-codes"))["code"]
    details = {"role": "participant", "name": "Ana", "password": lab.PASSWORD, "code": code.lower().replace("-", " ")}
    assert ok(Browser().post("/auth/join", {**details, "email": "ana@test.example"}))["status"] == "ACTIVE"
    again = Browser().post("/auth/join", {**details, "email": "ben@test.example"})
    assert again.status_code == 400


def test_a_failed_join_doesnt_use_up_the_code():
    code = ok(lab.admin().post("/admin/participant-codes"))["code"]
    taken = lab.join_as_researcher()
    details = {"role": "participant", "name": "Cai", "password": lab.PASSWORD, "code": code}
    assert Browser().post("/auth/join", {**details, "email": taken.upper()}).status_code == 409
    ok(Browser().post("/auth/join", {**details, "email": "cai@test.example"}))


@pytest.mark.parametrize("change, message", [
    ({"password": "short"}, "password"),
    ({"email": "not an email"}, "email"),
    ({"name": "   "}, "Please enter your name."),
    ({"organisation": ""}, "Please enter where you work."),
    ({"role": "admin"}, "role"),
    ({"role": "participant"}, "Please enter your joining code."),
])
def test_joining_explains_what_is_wrong_without_repeating_it(change, message):
    details = {"role": "researcher", "name": "Dee", "email": "dee@test.example", "password": "my secret phrase", "organisation": "Lab"}
    reply = Browser().post("/auth/join", {**details, **change})
    assert reply.status_code == 422
    assert message in reply.json()["detail"]
    assert "my secret phrase" not in reply.text


def test_five_wrong_passwords_lock_the_account_for_a_while():
    email = lab.join_as_researcher()
    browser = Browser()
    for _ in range(config.MAX_FAILED_LOGINS):
        assert browser.post("/auth/login", {"email": email, "password": "wrong"}).status_code == 401
    assert browser.post("/auth/login", {"email": email, "password": lab.PASSWORD}).status_code == 429
    with get_connection() as conn:
        conn.execute("UPDATE accounts SET locked_until = CURRENT_TIMESTAMP - interval '1 second' WHERE email = %s", (email,))
    browser.sign_in(email)


def test_unknown_emails_and_wrong_passwords_look_the_same():
    wrong = Browser().post("/auth/login", {"email": lab.join_as_researcher(), "password": "wrong"})
    unknown = Browser().post("/auth/login", {"email": "nobody@test.example", "password": "wrong"})
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json())


def test_signing_out_ends_the_session_even_if_the_token_was_kept():
    person = lab.researcher()
    token = person.token
    ok(person.post("/auth/logout"))
    assert person.get("/auth/me", token=token).status_code == 401


def test_changing_a_password_signs_out_every_other_browser():
    here = lab.researcher()
    elsewhere = Browser().sign_in(here.account["email"])
    assert here.post("/auth/password", {"current": "wrong", "new": "another long one"}).status_code == 400
    ok(here.post("/auth/password", {"current": lab.PASSWORD, "new": "another long one"}))
    assert here.get("/auth/me").status_code == 200
    assert elsewhere.get("/auth/me").status_code == 401
    Browser().sign_in(here.account["email"], "another long one")


def test_a_reset_code_sets_a_new_password_once_and_only_for_that_person():
    person, other = lab.researcher(), lab.researcher()
    code = ok(lab.admin().post(f"/admin/accounts/{person.account['account_id']}/reset-code"))["code"]
    reset = {"code": code, "new": "a brand new phrase"}
    assert Browser().post("/auth/reset", {**reset, "email": other.account["email"]}).status_code == 400
    ok(Browser().post("/auth/reset", {**reset, "email": person.account["email"]}))
    assert Browser().post("/auth/reset", {**reset, "email": person.account["email"]}).status_code == 400
    assert person.get("/auth/me").status_code == 401
    Browser().sign_in(person.account["email"], "a brand new phrase")


def test_disabling_an_account_takes_effect_at_once():
    person = lab.researcher()
    ok(lab.admin().post(f"/admin/accounts/{person.account['account_id']}/status", {"status": "DISABLED"}))
    assert person.get("/projects").status_code == 401
    assert Browser().post("/auth/login", {"email": person.account["email"], "password": lab.PASSWORD}).status_code == 401


def test_sessions_end_after_a_while_without_use():
    person = lab.researcher()
    with get_connection() as conn:
        conn.execute("UPDATE sessions SET last_seen_at = CURRENT_TIMESTAMP - interval '31 minutes' WHERE account_id = %s",
                     (person.account["account_id"],))
    assert person.get("/auth/me").status_code == 401


# --------------------------------------------------------------------------- #
# Signed requests
# --------------------------------------------------------------------------- #
def test_a_request_must_be_signed_by_the_browser_that_signed_in():
    person, thief = lab.researcher(), Browser()
    assert thief.get("/auth/me", token=person.token).status_code == 401
    assert person.http.get("/auth/me").status_code == 401  # the cookie alone


@pytest.mark.parametrize("bad", [
    dict(method="POST", path="/auth/me"),
    dict(method="GET", path="/projects"),
    dict(method="GET", path="/auth/me", issued=-200),
    dict(method="GET", path="/auth/me", issued=200),
])
def test_a_signature_only_fits_one_recent_request(bad):
    person = lab.researcher()
    proof = person.proof(bad["method"], bad["path"], issued=bad.get("issued", 0))
    assert person.get("/auth/me", proof=proof).status_code == 401


def test_a_signature_works_once():
    person = lab.researcher()
    proof = person.proof("GET", "/auth/me")
    assert person.get("/auth/me", proof=proof).status_code == 200
    assert person.get("/auth/me", proof=proof).status_code == 401


@pytest.mark.parametrize("proof", ["", "rubbish", "a.b.c", "é"])
def test_broken_signatures_are_refused_not_crashed_on(proof):
    person = lab.researcher()
    headers = {"DPoP": proof.encode("latin-1")}
    assert person.http.get("/auth/me", headers=headers).status_code == 401


# --------------------------------------------------------------------------- #
# Who can open what
# --------------------------------------------------------------------------- #
_ANY = str(uuid.uuid4())
PAGES = [
    ("GET", "/consents", "participant"), ("POST", "/consents", "participant"), ("GET", "/consents/questions", "participant"),
    ("POST", f"/consents/{_ANY}/revoke", "participant admin"),
    ("GET", "/projects", "researcher admin"), ("POST", "/projects", "researcher"),
    ("POST", f"/projects/{_ANY}/decision", "admin"), ("POST", f"/projects/{_ANY}/members", "researcher"),
    ("GET", f"/projects/{_ANY}/participants", "researcher"), ("GET", f"/projects/{_ANY}/participants/P-0001/budget", "researcher"),
    ("GET", f"/projects/{_ANY}/questions", "researcher"), ("GET", f"/projects/{_ANY}/questions.csv", "researcher"),
    ("GET", "/variants", "researcher"), ("POST", "/query", "researcher"),
    ("GET", "/admin/overview", "admin"), ("GET", "/admin/accounts", "admin"), ("POST", f"/admin/accounts/{_ANY}/status", "admin"),
    ("POST", f"/admin/accounts/{_ANY}/reset-code", "admin"), ("POST", "/admin/participant-codes", "admin"),
    ("GET", "/admin/audit", "admin"), ("POST", "/admin/audit/verify", "admin"),
]
OPEN = {"/auth/join", "/auth/login", "/auth/reset", "/auth/logout", "/auth/me", "/auth/password", "/health", "/purposes"}


@pytest.fixture(scope="module")
def everyone():
    return {"participant": lab.participant(), "researcher": lab.researcher(), "admin": lab.admin()}


@pytest.mark.parametrize("method, path, allowed", PAGES)
def test_each_page_is_only_for_its_own_roles(everyone, method, path, allowed):
    assert Browser().send(method, path, {}).status_code == 401
    for role, browser in everyone.items():
        if role not in allowed.split():
            # Valid bodies, so it is the role that gets refused and not the form.
            body = {"approved_purpose": lab.CANCER, "expiry_date": "2027-06-01T00:00:00Z", "title": "Title", "summary": "A long summary",
                    "purpose": lab.CANCER, "decision": "APPROVED", "email": "x@y.zz", "status": "ACTIVE",
                    "project_id": _ANY, "query_type": "variant_count", "variant_id": lab.VARIANT}
            assert browser.send(method, path, body).status_code == 403, role


def test_every_page_is_in_the_list_above():
    """A new endpoint has to be given a role, or be open on purpose."""
    listed = {(method, path.replace(_ANY, "{}").replace("P-0001", "{}")) for method, path, _ in PAGES}
    found = set()
    for path, methods in lab.app.openapi()["paths"].items():
        parts = "/".join("{}" if part.startswith("{") else part for part in path.split("/"))
        found |= {(method.upper(), parts) for method in methods if path not in OPEN}
    assert found == listed


def test_the_page_only_runs_its_own_scripts():
    page = Browser().http.get("/")
    rules = page.headers["content-security-policy"]
    assert "default-src 'self'" in rules and "unsafe" not in rules
    assert "style=" not in page.text and "onclick" not in page.text
    assert Browser().http.get("/static/js/main.js").headers["content-type"].startswith("text/javascript")


def test_other_names_for_the_server_are_refused():
    """Otherwise another site could point its own name at this server and read the replies."""
    assert Browser().http.get("/health", headers={"Host": "evil.example"}).status_code == 400


def test_passwords_are_stored_as_slow_salted_hashes():
    first, second = security.hash_password("same"), security.hash_password("same")
    assert first != second and first.startswith("scrypt$") and "same" not in first
    assert security.check_password("same", first) and not security.check_password("other", first)
