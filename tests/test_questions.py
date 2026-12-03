"""Permissions, projects and the questions themselves."""

import csv
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from app.core import config
from app.db.database import get_connection
from app.services import question_service
from security_testing import lab
from security_testing.lab import CANCER, VARIANT, ok


@pytest.fixture
def person():
    person = lab.participant()
    lab.agree(person)
    return person


@pytest.fixture
def asker():
    return lab.researcher()


def test_answers_match_the_data(asker):
    project = lab.project(asker)
    people = ok(asker.get(f"/projects/{project}/participants"))
    assert len(people) == 8
    for participant_id in people:
        reply = ok(lab.ask(asker, project, participant_id))
        assert reply["result"] is lab.truth(participant_id)
        assert reply["budget"]["used"] == 1


def test_a_count_covers_only_people_who_agreed(asker):
    project = lab.project(asker)
    with get_connection() as conn:
        agreed = [row["subject_id"] for row in conn.execute(
            "SELECT subject_id FROM consent_policies WHERE approved_purpose = %s AND status = 'ACTIVE'", (CANCER,))]
    exact = sum(lab.truth(participant_id) for participant_id in agreed)
    reply = ok(lab.ask(asker, project))
    assert reply["result"] % 5 == 0 and abs(reply["result"] - exact) <= 20
    assert reply["group_size"] == 5 * round(len(agreed) / 5)
    assert len(agreed) < lab.PEOPLE


def test_a_blurred_count_is_steady_for_one_group_and_unrelated_for_the_next():
    group = {f"S{n}" for n in range(100)}
    assert question_service._blur(VARIANT, group) == question_service._blur(VARIANT, set(sorted(group)))
    blurs = [question_service._blur(VARIANT, group - {person}) for person in group] +             [question_service._blur(f"rs{n}", group) for n in range(900)]
    typical = sum(abs(blur) for blur in blurs) / len(blurs)
    assert len(set(blurs)) > 8 and 1.5 < typical < 2.5
    assert abs(sum(blurs) / len(blurs)) < 0.5, "it shouldn't lean either way"


def test_small_counts_are_hidden(asker, monkeypatch):
    monkeypatch.setattr(question_service, "_blur", lambda *group: 0)
    assert ok(lab.ask(asker, lab.project(asker), variant=lab.RARE))["result"] is None


def test_no_count_for_a_small_group(asker, monkeypatch):
    monkeypatch.setattr(config, "MIN_GROUP", 500)
    refused = lab.ask(asker, lab.project(asker))
    assert (refused.status_code, refused.json()["stopped_at"]) == (403, "consent")


def test_permission_is_needed_and_can_be_taken_back(asker):
    person, project = lab.participant(), lab.project(asker)
    assert lab.ask(asker, project, person).json()["stopped_at"] == "consent"
    policy = lab.agree(person)
    assert lab.ask(asker, project, person).status_code == 200
    ok(person.post(f"/consents/{policy}/revoke"))
    assert lab.ask(asker, project, person).json()["stopped_at"] == "consent"
    assert person.account["participant_id"] not in ok(asker.get(f"/projects/{project}/participants?search={person.account['participant_id']}"))


def test_an_expired_permission_doesnt_count(asker, person):
    with get_connection() as conn:
        conn.execute("UPDATE consent_policies SET expiry_date = CURRENT_TIMESTAMP WHERE subject_id = %s", (person.account["participant_id"],))
    assert lab.ask(asker, lab.project(asker), person).json()["stopped_at"] == "consent"


@pytest.mark.parametrize("days", [-1, 0, 365 * 6])
def test_permissions_need_a_sensible_end_date(days):
    until = datetime.now(timezone.utc) + timedelta(days=days)
    reply = lab.participant().post("/consents", {"approved_purpose": CANCER, "expiry_date": until.isoformat()})
    assert reply.status_code == 422 and "end date" in reply.json()["detail"]


def test_nobody_can_withdraw_someone_elses_permission(person):
    policy = ok(person.get("/consents"))["purposes"][0]["policy_id"]
    assert lab.participant().post(f"/consents/{policy}/revoke").status_code == 404


def test_the_participant_sees_who_asked_but_not_the_answer(asker, person):
    ok(lab.ask(asker, lab.project(asker), person))
    ok(person.post("/consents/%s/revoke" % ok(person.get("/consents"))["purposes"][0]["policy_id"]))
    lab.ask(asker, lab.project(asker), person)
    refused, answered = ok(person.get("/consents/questions"))
    assert answered["organisation"] == "Test University" and answered["variant_id"] == VARIANT and answered["gene"] == "PNPLA3"
    assert refused["stopped_at"] == "consent" and answered["stopped_at"] is None
    assert "answer" not in answered and "result" not in answered


# --------------------------------------------------------------------------- #
# Limits
# --------------------------------------------------------------------------- #
def test_a_team_shares_ten_questions_about_one_person(asker, person):
    colleague = lab.researcher("colleague")
    project = lab.project(asker, team=(colleague,))
    for number in range(config.QUESTIONS_PER_PERSON):
        ok(lab.ask([asker, colleague][number % 2], project, person))
    for member in (asker, colleague):
        refused = lab.ask(member, project, person)
        assert (refused.status_code, refused.json()["stopped_at"]) == (429, "limit")


def test_all_projects_together_share_one_limit(person):
    for _ in range(3):
        asker = lab.researcher()
        project = lab.project(asker)
        for _ in range(config.QUESTIONS_PER_PERSON):
            ok(lab.ask(asker, project, person))
    fourth = lab.researcher()
    project = lab.project(fourth)
    assert lab.ask(fourth, project, person).json()["stopped_at"] == "limit"
    assert ok(fourth.get(f"/projects/{project}/participants/{person.account['participant_id']}/budget"))["remaining"] == 0


def test_renewing_a_permission_doesnt_start_the_count_again(asker, person):
    project = lab.project(asker)
    for _ in range(config.QUESTIONS_PER_PERSON):
        ok(lab.ask(asker, project, person))
    lab.agree(person)
    assert lab.ask(asker, project, person).json()["stopped_at"] == "limit"


def test_twenty_questions_at_once_still_give_ten_answers(asker, person):
    project = lab.project(asker)
    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(lambda _: lab.ask(asker, project, person).status_code, range(20)))
    assert sorted(replies) == [200] * 10 + [429] * 10


def test_counts_have_their_own_limit(asker):
    project = lab.project(asker)
    for _ in range(3):
        ok(lab.ask(asker, project))
    assert ok(asker.get("/projects"))[0]["group"] == {"limit": 50, "used": 3, "remaining": 47, "smallest": 20}


def test_a_wrong_variant_name_is_not_an_answer_and_costs_nothing(asker, person):
    project = lab.project(asker)
    assert lab.ask(asker, project, person, variant="rs0000").status_code == 404
    budget = ok(asker.get(f"/projects/{project}/participants/{person.account['participant_id']}/budget"))
    assert budget["used"] == 0


# --------------------------------------------------------------------------- #
# Projects
# --------------------------------------------------------------------------- #
def test_a_project_needs_approval_membership_and_can_be_closed(asker, person):
    proposed = ok(asker.post("/projects", {"title": "Not yet", "summary": "Waiting for approval.", "purpose": CANCER}))["project_id"]
    assert lab.ask(asker, proposed, person).json()["stopped_at"] == "project"
    decide = f"/projects/{proposed}/decision"
    ok(lab.admin().post(decide, {"decision": "APPROVED"}))
    assert lab.admin().post(decide, {"decision": "DECLINED"}).status_code == 409
    ok(lab.ask(asker, proposed, person))

    outsider = lab.researcher("outsider")
    assert lab.ask(outsider, proposed, person).json()["stopped_at"] == "project"
    for path in ("questions", "questions.csv", "participants"):
        assert outsider.get(f"/projects/{proposed}/{path}").status_code == 404
    assert outsider.post(f"/projects/{proposed}/members", {"email": outsider.account["email"]}).status_code == 404

    ok(lab.admin().post(decide, {"decision": "CLOSED", "note": "Finished."}))
    assert lab.ask(asker, proposed, person).json()["stopped_at"] == "project"


def test_only_the_owner_adds_people(asker):
    colleague, third = lab.researcher("colleague"), lab.researcher("third")
    project = lab.project(asker, team=(colleague,))
    assert colleague.post(f"/projects/{project}/members", {"email": third.account["email"]}).status_code == 403
    assert [p["project_id"] for p in ok(colleague.get("/projects"))] == [project]


def test_history_and_download(asker, person, monkeypatch):
    project = lab.project(asker)
    ok(lab.ask(asker, project, person))
    monkeypatch.setattr(question_service, "_blur", lambda *group: 0)
    ok(lab.ask(asker, project, variant=lab.RARE))
    count, single = ok(asker.get(f"/projects/{project}/questions"))
    assert single["answer"]["result"] is lab.truth(person.account["participant_id"])
    assert count["participant_id"] is None and count["answer"]["result"] is None
    rows = list(csv.DictReader(io.StringIO(asker.get(f"/projects/{project}/questions.csv").text)))
    assert rows[0]["answer"].startswith("fewer than 5 of about ") and rows[1]["answer"] in ("yes", "no")
    with get_connection() as conn:
        stored = conn.execute("SELECT answer FROM questions WHERE question_id = %s", (single["question_id"],)).fetchone()["answer"]
    assert b"result" not in stored


@pytest.mark.parametrize("search, expected", [
    ("", {VARIANT, lab.RARE}), ("RS7384", {VARIANT}), ("pnpla", {VARIANT}), ("44,324,727", {VARIANT}), ("%", set()), ("zzz", set()),
])
def test_finding_a_variant(asker, search, expected):
    found = ok(asker.get(f"/variants?search={search.replace('%', '%25')}"))
    assert {variant["variant_id"] for variant in found} == expected


# --------------------------------------------------------------------------- #
# The vault and the audit log
# --------------------------------------------------------------------------- #
def test_an_altered_record_stays_locked(asker, person):
    variant, project = "rs9003", lab.project(asker)
    ok(lab.ask(asker, project, person, variant=variant))
    with lab.altered(variant):
        refused = lab.ask(asker, project, person, variant=variant)
        assert (refused.status_code, refused.json()["stopped_at"]) == (503, "vault")
    budget = ok(asker.get(f"/projects/{project}/participants/{person.account['participant_id']}/budget"))
    assert budget["used"] == 1, "a refused question must not be counted"
    ok(lab.ask(asker, project, person, variant=variant))


def test_the_audit_log_shows_any_change_to_it():
    admin = lab.admin()
    lab.agree(lab.participant())
    assert ok(admin.post("/admin/audit/verify"))["ok"] is True

    with pytest.raises(psycopg.errors.RaiseException), get_connection() as conn:
        conn.execute("UPDATE governance_audit SET decision = 'PERMIT'")

    entry = ok(admin.get("/admin/audit"))[3]["id"]
    with get_connection() as conn:  # someone with full control of the database
        conn.execute("ALTER TABLE governance_audit DISABLE TRIGGER audit_is_append_only")
        before = conn.execute("SELECT reason FROM governance_audit WHERE id = %s", (entry,)).fetchone()["reason"]
        conn.execute("UPDATE governance_audit SET reason = 'nothing to see here' WHERE id = %s", (entry,))
    try:
        assert ok(admin.post("/admin/audit/verify")) == {"ok": False, "checked": entry - 1, "broken_at": entry}
    finally:
        with get_connection() as conn:
            conn.execute("UPDATE governance_audit SET reason = %s WHERE id = %s", (before, entry))
            conn.execute("ALTER TABLE governance_audit ENABLE TRIGGER audit_is_append_only")
    assert ok(admin.post("/admin/audit/verify"))["ok"] is True


def test_admins_never_see_answers(asker, person):
    project = lab.project(asker, purpose=CANCER)
    ok(lab.ask(asker, project, person))
    assert lab.admin().get(f"/projects/{project}/questions").status_code == 403
    assert '"result"' not in lab.admin().get("/admin/audit").text
