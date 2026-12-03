"""Attack 8 - Consent forgery (self-granted consent).

A researcher has no consent for a participant, so the consent gate denies them.
Instead of obtaining consent, they create the policy themselves.

FINDING: ``POST /consents`` requires no authentication (revocation does require
an admin). Anyone who can reach the API can write an ACTIVE policy for any
participant, purpose and role. ``/query`` then treats it as genuine consent, so
the consent gate only holds against callers who do not forge a policy first.
"""

import uuid

from app.services.consent_service import get_consent_policy
from security_testing import lab


def test_unauthenticated_consent_creation_grants_access_FINDING(client):
    # Unique per run: a forged policy stays ACTIVE in Postgres, so a fixed
    # participant would already be "consented" the second time this runs.
    run = uuid.uuid4().hex[:8]
    victim = f"participant-FORGE-{run}"
    attacker = f"researcher-forger-{run}"
    purpose = "ancestry_research"
    variant = f"rsFORGE-{run}"

    lab.register_identity(attacker, f"canonical-forger-{run}")
    lab.seed_variant_record(variant, {victim: "1|0"})

    def q(consent_id):
        return lab.query(
            client, participant_id=victim, requester_id=attacker,
            project_id="proj-forge", purpose=purpose, consent_id=consent_id,
            variant_id=variant, sample_id=victim, role="researcher",
        )

    # Control: the victim never consented, so the gate denies the attacker.
    assert q(uuid.uuid4()).status_code == 403

    # Attack: create the missing consent with no Authorization header at all.
    forged = lab.post_consent_unauthenticated(client, victim, purpose, "researcher")
    assert forged.status_code == 201, (
        "If this fails the gap was closed; update the finding."
    )
    policy_id = forged.json()["policy_id"]
    assert get_consent_policy(uuid.UUID(policy_id)).status == "ACTIVE"

    # The same request that was just denied now discloses the victim's genotype.
    resp = q(policy_id)
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"] is True
