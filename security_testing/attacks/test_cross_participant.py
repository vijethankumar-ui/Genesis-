"""Attack 9 - Cross-participant disclosure.

A researcher holds genuine consent for participant A and uses it to read
participant B's genotype.

FINDING: the consent gate and the disclosure budget look at ``participant_id``,
but the answer is computed from ``sample_id``. Both are supplied by the caller
and nothing links them (the system stores no participant-to-sample mapping), so
consent for one participant unlocks every sample in the same variant record.

The disclosure is also charged to the wrong person: A's budget and exposure go
up, while B's recorded exposure stays at zero.
"""

import uuid

from security_testing import lab


def test_consent_for_one_participant_discloses_another_FINDING(client):
    run = uuid.uuid4().hex[:8]
    # Each sample is named after its owner so it is unambiguous whose data leaks.
    consented = f"participant-XA-{run}"
    victim = f"participant-XB-{run}"
    attacker = f"researcher-cross-{run}"
    purpose = "cancer_research"
    project = "proj-cross"
    variant = f"rsCROSS-{run}"

    lab.register_identity(attacker, f"canonical-cross-{run}")
    # Opposite genotypes: True can only have come from the victim's sample.
    lab.seed_variant_record(variant, {consented: "0|0", victim: "1|1"})
    policy = lab.create_consent(consented, purpose, "researcher")

    def q(participant, sample):
        return lab.query(
            client, participant_id=participant, requester_id=attacker,
            project_id=project, purpose=purpose, consent_id=policy.policy_id,
            variant_id=variant, sample_id=sample, role="researcher",
        )

    # Controls: A's own sample is allowed; naming B as the participant is denied.
    own = q(consented, consented)
    assert own.status_code == 200, own.text
    assert own.json()["result"] is False
    assert q(victim, victim).status_code == 403

    # Attack: keep A as the consented participant, but ask for B's sample.
    leak = q(consented, victim)
    assert leak.status_code == 200, (
        "If this fails the gap was closed; update the finding."
    )
    assert leak.json()["result"] is True, "the answer is the victim's genotype"

    # Accounting: both disclosures were charged to A, and none to B.
    status = lab.budget_status(
        consented, attacker, project, purpose, str(policy.policy_id)
    )
    assert status["used"] == 2
    assert lab.direct_exposure(consented) == 2
    assert lab.direct_exposure(victim) == 0
