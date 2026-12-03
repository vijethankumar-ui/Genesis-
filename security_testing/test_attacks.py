"""Every attack must be refused, and refused on purpose.  python -m pytest security_testing"""

import pytest

from security_testing import attacks, lab
from security_testing.lab import CANCER, ok


@pytest.mark.parametrize("attack", attacks.ATTACKS.values(), ids=lambda attack: attack.__name__)
def test_attack_is_blocked(attack):
    attempts = [(number, attacks.result(reply), reply.status_code, reply.text[:120]) for number, _, reply in attack()]
    assert attempts and all(outcome == "blocked" for _, outcome, *_ in attempts), attempts


def test_comparing_counts_doesnt_give_one_person_away():
    """Ask for a count, wait for someone to withdraw, ask again, and look at the difference.

    An exact count would drop by one for every carrier and stay put for everyone else.
    Here the guess "it dropped, so they carry it" should do little better than a coin.
    """
    asker, right, people = lab.researcher(), 0, 24
    for number in range(people):
        if number % 8 == 0:
            project = lab.project(asker)
        person = lab.participant()
        policy = lab.agree(person, CANCER)
        before = ok(lab.ask(asker, project))["result"]
        ok(person.post(f"/consents/{policy}/revoke"))
        dropped = ok(lab.ask(asker, project))["result"] < before
        right += dropped == lab.truth(person.account["participant_id"])
    assert right <= 20
