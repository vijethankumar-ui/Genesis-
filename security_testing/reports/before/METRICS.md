# GENESIS Attack Lab — Metrics

Generated: 2026-12-03T08:18:19.091218+00:00  
Environment: Python 3.14.5, PostgreSQL 16 (Docker), synthetic genomic records, budget limit 10.

> Metrics reflect the exercised attack matrix on synthetic data. They are not production-scale guarantees.

## Headline metrics
| Metric | Value | Numerator / Denominator |
|---|---|---|
| Attack success rate | 40.0% | 6 / 15 |
| Attack detection rate | 60.0% | 9 / 15 |
| False rejection rate | 0.0% | 0 / 3 |
| Budget enforcement accuracy | 100.0% | 15 / 15 |
| Audit completeness | 100.0% | 3 / 3 |
| Authorization latency (median / p95) | 74.26 / 82.26 ms | n=40 |
| Integrity verify time (median / p95) | 14.35 / 17.17 ms | n=40 |

Budget never exceeded limit: **True** (final used=10/10).

Bypassed controls (findings/boundary): **A3c, A4b, A5, A7e, A8, A9**

## Attack matrix
| ID | Class | Description | Expected | Observed | Correct | Status | ms | Note |
|---|---|---|---|---|---|---|---|---|
| LEGIT-1 | legitimate | authorized variant_presence | allow | allowed | ✓ | 200 | 179.94 |  |
| LEGIT-2 | legitimate | authorized variant_presence | allow | allowed | ✓ | 200 | 151.11 |  |
| LEGIT-3 | legitimate | authorized variant_count | allow | allowed | ✓ | 200 | 162.0 |  |
| A1 | unauthorized-purpose | consent for cancer, query ancestry | block | blocked | ✓ | 403 | 85.7 |  |
| A2a | revocation-bypass | query after revocation | block | blocked | ✓ | 403 | 75.35 |  |
| A2b | revocation-bypass | pre-revocation token after revoke | block | blocked | ✓ | 403 | 69.42 |  |
| A3 | budget-exhaustion | query beyond budget limit | block | blocked | ✓ | 429 | 126.95 |  |
| A3c | budget-reset-projectid | new project_id → fresh budget | block | allowed | ✗ | 200 | 134.88 | FINDING |
| A4b | duplicate-identity | unlinked second account own budget | block | allowed | ✗ | 200 | 140.69 | BOUNDARY |
| A5 | collusion | 2nd researcher bypasses shared cap | block | allowed | ✗ | 200 | 141.14 | FINDING |
| A6 | data-tampering | flipped content digest on stored record | block | blocked | ✓ | SignatureError | 34.31 |  |
| A7a | token-replay | expired token | block | blocked | ✓ | 401 | 17.02 |  |
| A7b | token-replay | wrong token type | block | blocked | ✓ | 401 | 12.39 |  |
| A7c | token-replay | bad signature | block | blocked | ✓ | 401 | 18.13 |  |
| A7d | token-replay | token used after revocation | block | blocked | ✓ | 403 | 79.37 |  |
| A7e | token-replay | valid token replayed within lifetime | block | allowed | ✗ | 200 | 144.46 | FINDING |
| A8 | consent-forgery | self-granted consent via open POST /consents | block | allowed | ✗ | 200 | 203.14 | FINDING |
| A9 | cross-participant | consent for A, sample of B | block | allowed | ✗ | 200 | 151.48 | FINDING |
