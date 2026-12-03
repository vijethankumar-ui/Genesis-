# GENESIS Attack Lab — Results

**Target:** integrated backend, branch `person3-consent-governance` (tested on `member4-security-testing`).
**Environment:** Windows 11, Python 3.14, FastAPI TestClient against the live app; PostgreSQL 16 (Docker), encrypted file vault with fresh Ed25519/AES-256-GCM keys, synthetic genomic records.
**Run:** `PYTHONPATH=. python -m pytest security_testing -v` → **18 passed** (a passing `FINDING` test means the attack succeeded).

> Scope note: results reflect the exercised conditions with **synthetic** data. They do not establish production-scale performance or full-dataset behaviour. "Blocked" means the attack was rejected AND no disclosure/budget side effect occurred, verified via API + DB + budget + audit — not merely an HTTP error.

## Evidence table
| # | Attack | Expected | Observed | Evidence |
|---|--------|----------|----------|----------|
| — | Positive baseline | Succeed | 200, result=True, budget used 0→1 | API + budget row |
| 1 | Unauthorized purpose | Blocked | 403; budget used=0; DENY logged | API + budget + audit |
| 2 | Consent revocation bypass | Blocked | Active→200, revoked→403, pre-revoke token→403; `CONSENT_REVOKED` audited | API + consent state + audit |
| 3a | Budget exhaustion | Enforced | 10×200 then 429; used=10, remaining=0 | API + budget row |
| 3b | New-session reset | Enforced | Fresh token on exhausted scope → 429 | API + budget row |
| 3c | `project_id` reset | **GAP** | New `project_id` → fresh budget of 10 (200) | API + budget row |
| 4a | Linked duplicate accounts | Share limit | Acct2 (same canonical) → 429 after Acct1's 10 | API + budget row |
| 4b | Unlinked duplicate accounts | Boundary | Independent budgets (no auto-detection) | API + budget row |
| 5 | Collusion | **GAP** | 2 distinct researchers → 10+10 = 20 disclosures, one participant/project | API + budget rows |
| 6 | Data tampering | Blocked | Tampered digest & ciphertext → `VaultError`, no plaintext (disposable vault) | vault verify/release |
| 7a | Expired token | Rejected | 401 | API |
| 7b | Wrong token type (scoped) | Rejected | 401 | API |
| 7c | Bad signature | Rejected | 401 | API |
| 7d | Token after revocation | Rejected | 403 | API + consent state |
| 7e | Valid-token replay | **GAP** | Same token answers repeated queries (not single-use) | API |
| 8 | Consent forgery | **GAP** | No consent → 403; `POST /consents` with no login → 201; same query → 200, victim's genotype | API + consent row + audit |
| 9 | Cross-participant disclosure | **GAP** | Consent for A only: B as participant → 403, but A as participant with B's `sample_id` → 200, B's genotype; charged to A, B's exposure stays 0 | API + budget row + exposure |

## Findings (ranked)
1. **Anyone can create consent (Attack 8 — consent forgery).** `POST /consents` requires no authentication, although revocation requires an admin. A registered researcher with no consent created an ACTIVE policy for the victim and then read the victim's genotype. The gate trusts any stored policy, so it stops only callers who do not forge one first. Creation is also not audited: the log shows a DENY followed by a PERMIT with nothing in between. *Fix:* require an authorized role (admin or the participant) on `POST /consents`, record who created each policy, and write an audit event.
2. **Consent for one participant discloses another (Attack 9).** The consent gate and budget use `participant_id`, but the answer is computed from `sample_id`. Both are caller-supplied and the system stores no mapping between them, so consent for A unlocks every sample in the same variant record. The disclosure is charged to A, leaving B's recorded exposure at zero. *Fix:* store a participant-to-sample mapping and derive the sample from the consented participant (or reject a mismatch) before the vault is read.
3. **Disclosure budget is bypassable via caller-controlled `project_id` (Attack 3c).** `project_id` is part of the budget key but is never validated against the consent policy, so the same researcher/participant/consent/purpose obtains a fresh budget per arbitrary `project_id`. Defeats the inference cap. *Fix:* bind `project_id` to consent (or drop it from the key / validate against an approved project list).
4. **No shared project- or participant-level disclosure cap (Attack 5 — collusion).** Budgets are per-canonical-requester only, so N authorized researchers obtain N× the limit on one participant. *Fix:* add a project/participant-scoped aggregate budget that all requesters draw from.
5. **Authorization tokens are replayable within their lifetime (Attack 7e).** JWTs carry no `jti`/nonce and aren't single-use. Lower severity (bounded by ~10-min expiry; consent still re-checked), but a captured token is reusable. *Fix:* short-lived scoped tokens with per-use nonce tracking for sensitive queries.

## Confirmed defenses
- **Purpose enforcement (1), revocation (2), budget within a fixed scope (3a/3b), identity linking when applied (4a), cryptographic integrity (6), token expiry/type/signature/post-revocation (7a–7d).** These held under test with no disclosure or budget side effects on denied requests.
- **Limit on (1) and (2):** purpose and revocation checks hold against the policies that exist. Until finding 1 is fixed, a caller can create a new policy for the purpose they were denied.

## Metrics (from `metrics_harness.py`, see [METRICS.md](METRICS.md))
Run: `PYTHONPATH=. python -m security_testing.metrics_harness`

| Metric | Value | Numerator / Denominator |
|---|---|---|
| Attack success rate | 40.0% | 6 / 15 |
| Attack detection rate | 60.0% | 9 / 15 |
| False rejection rate | 0.0% | 0 / 3 |
| Budget enforcement accuracy | 100% | 15 / 15 (never exceeded limit) |
| Audit completeness | 100% | 3 / 3 (permit, deny, revoke; excludes consent creation, which is not audited) |
| Authorization latency (median / p95) | 74 / 82 ms | n=40 |
| Integrity verification time (median / p95) | 14 / 17 ms | n=40 |

The 6 bypassed controls are the 5 findings (A8 consent forgery, A9 cross-participant, A3c budget reset, A5 collusion, A7e token replay) plus the documented boundary (A4b unlinked identities). Side effects on denied requests: 0.
