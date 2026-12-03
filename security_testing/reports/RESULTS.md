# Attack results: before and after

Run on 03 December 2026, 15:13 UTC with Python 3.14.5 and PostgreSQL, against the whole app through its public API, with made-up genomes. Written by `python -m security_testing.report`.

**Before** is the integrated code this app was built from (`reports/before`). **After** is this app. The first run counted 15 attempts. The ones marked “not counted” were added for this run.

| | Before | After |
|---|---|---|
| The same 15 attempts: got through | 6 of 15 | 0 of 15 |
| 15 further attempts: got through | not counted | 0 of 15 |
| Ordinary questions answered correctly | 3 of 3 | 40 of 40 |
| Right decisions at the question limit | 15 of 15 | 15 of 15 |
| Events that reached the audit log | 3 of 3 (giving permission wasn't logged) | 5 of 5 |
| Audit entries whose hash is correct | not checked | 258 of 258 |
| Time for one question (median, 95th percentile) | | 71 ms, 92 ms |
| Time to open one record safely (median, 95th percentile) | | 5 ms, 8 ms |

## What changed

| Gap | How it was closed |
|---|---|
| Anyone could create someone's permission (8) | Only the person themself can, while signed in. Every change is logged. |
| One person's permission opened another's sample (9) | GENESIS looks the sample up. If a request names a different one, it is refused. |
| A new project name meant a new allowance (3c) | A project must be approved by an admin, and the person asking must be on it. |
| A second account had its own allowance (4b), and so did a colleague (5) | The whole team shares ten questions for each person. All projects together share thirty for each person and purpose, for good. |
| A copied sign-in worked until it ran out (7e) | Each request is signed by the browser that signed in, and each signature works once. |
| Group counts included people who never agreed, and were exact (found while building this) | Counts cover only people who agreed. They are blurred and rounded, and small ones are hidden. |

## Every attempt

| No. | Attempt | Before | After | Stopped by | Reply |
|---|---|---|---|---|---|
| | **Asking for the wrong purpose** | | | | |
| 1 | Has permission for cancer research, asks for ancestry | blocked | blocked | Project | 403: This project isn't approved for that purpose. |
| 1b | Does the same through a project approved for ancestry | not counted | blocked | Permission | 403: This person hasn't agreed to this kind of research. |
| | **Asking after permission is withdrawn** | | | | |
| 2a | Asks again after the participant withdraws | blocked | blocked | Permission | 403: This person hasn't agreed to this kind of research. |
| 2b | Uses a sign-in from before the withdrawal | blocked | blocked | Permission | 403: This person hasn't agreed to this kind of research. |
| | **Getting past the question limit** | | | | |
| 3 | Asks an 11th question | blocked | blocked | Limit | 429: There are no questions left about this person. |
| 3b | Signs in again and asks | not counted | blocked | Limit | 429: There are no questions left about this person. |
| 3c | Types in a different project name | got through | blocked | Project | 403: You aren't on an approved project like that. |
| 3d | Creates a second project and uses it straight away | not counted | blocked | Project | 403: You aren't on an approved project like that. |
| | **Opening a second account** | | | | |
| 4 | Switches to a second account of their own | not counted | blocked | Project | 403: You aren't on an approved project like that. |
| 4b | Adds the second account to the project first | got through | blocked | Limit | 429: There are no questions left about this person. |
| | **Working together** | | | | |
| 5 | A colleague carries on once the limit is reached | got through | blocked | Limit | 429: There are no questions left about this person. |
| | **Changing the stored data** | | | | |
| 6 | Changes a stored record on the disk | blocked | blocked | Vault | 503: This record didn't pass its safety check, so it stayed locked. |
| | **Stealing or forging a sign-in** | | | | |
| 7a | Uses an expired sign-in | blocked | blocked | Sign-in | 401: Your sign-in has ended. Please sign in again. |
| 7b | Uses the wrong kind of token | blocked | blocked | Sign-in | 401: Please sign in. |
| 7c | Signs a token with a made-up key | blocked | blocked | Sign-in | 401: Your sign-in has ended. Please sign in again. |
| 7e | Sends a captured request a second time | got through | blocked | Sign-in | 401: This request was already used. |
| 7f | Uses a copied sign-in from another computer | not counted | blocked | Sign-in | 401: Your sign-in has ended. Please sign in again. |
| 7g | Puts their own key into the copied sign-in | not counted | blocked | Sign-in | 401: Your sign-in has ended. Please sign in again. |
| 7d | Uses the sign-in after permission is withdrawn | blocked | blocked | Permission | 403: This person hasn't agreed to this kind of research. |
| | **Forging someone's permission** | | | | |
| 8 | Creates the missing permission without signing in | got through | blocked | Sign-in | 401: Please sign in. |
| 8b | Creates it while signed in as a researcher | not counted | blocked | Account rules | 403: Your account can't do that. |
| 8c | Creates it while signed in as another participant | not counted | blocked | Account rules | 403: Only the person themself can agree to this. |
| 8d | Asks with a made-up permission number | not counted | blocked | Permission | 403: This person hasn't agreed to this kind of research. |
| | **Reading someone else's sample** | | | | |
| 9 | Names someone who agreed, but asks for a victim's sample | got through | blocked | Permission | 403: That sample doesn't belong to this person. |
| 9b | Names the victim, but shows the other person's permission | not counted | blocked | Permission | 403: This person hasn't agreed to this kind of research. |
| | **Using someone else's project** | | | | |
| 10 | Asks through a project they aren't on | not counted | blocked | Project | 403: You aren't on an approved project like that. |
| 10b | Reads the project's earlier answers | not counted | blocked | Account rules | 404: You aren't on a project like that. |
| 10c | Adds themself to the project | not counted | blocked | Account rules | 404: You aren't on a project like that. |
| 10d | Approves their own project | not counted | blocked | Account rules | 403: Your account can't do that. |
| | **Guessing a password** | | | | |
| 11 | Guesses right, after five wrong passwords | not counted | blocked | Account rules | 429: Too many wrong passwords. Please wait 5 minutes and try again. |

## What this doesn't show

- These are the attacks we thought of. Passing them doesn't prove there are no others.
- People who work together on **different** approved projects can still learn up to thirty answers about one person. The admin's approval is what stands in the way of that.
- The blur makes it hard to learn about one person by comparing counts, but not impossible for someone with many projects and a lot of patience.
- Someone with full control of the server and its keys can read everything. Nothing here protects against that.
