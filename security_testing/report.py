"""Run every attack and write the before-and-after report.

    python -m security_testing.report

"Before" is read from reports/before, the results for the code this app was built from.
"After" is measured now, against a throwaway GENESIS full of made-up people.
"""

import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from security_testing import attacks, lab
from security_testing.lab import ok

from app.core import config  # after lab, so it uses the throwaway settings
from app.db.database import get_connection
from app.services import question_service

REPORTS = Path(__file__).parent / "reports"


def before() -> dict[str, str]:
    """Attempt number -> what happened to it the first time."""
    table = (REPORTS / "before" / "METRICS.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| A(\w+) \| [^|]+ \| [^|]+ \| \w+ \| (\w+) \|", table, re.M)
    return {number: "blocked" if seen == "blocked" else "got through" for number, seen in rows}


def timed(action, times: int) -> list[float]:
    taken = []
    for _ in range(times):
        start = time.perf_counter()
        action()
        taken.append((time.perf_counter() - start) * 1000)
    return taken


def legitimate() -> tuple[int, int, list[float]]:
    """Ordinary questions that have to be answered, and answered correctly."""
    asker = lab.researcher()
    project = lab.project(asker)
    people = ok(asker.get(f"/projects/{project}/participants"))
    variants = [variant["variant_id"] for variant in ok(asker.get("/variants?search=rs"))][:5]
    right, total, taken = 0, 0, []
    for participant_id in people:
        for variant in variants:
            start = time.perf_counter()
            reply = lab.ask(asker, project, participant_id, variant=variant)
            taken.append((time.perf_counter() - start) * 1000)
            right += reply.status_code == 200 and reply.json()["result"] is lab.truth(participant_id, variant)
            total += 1
    return right, total, taken


def limit_decisions() -> tuple[int, int]:
    """Fifteen questions about one person: ten answers, then five refusals."""
    person, asker = lab.participant(), lab.researcher()
    lab.agree(person)
    project = lab.project(asker)
    replies = [lab.ask(asker, project, person).status_code for _ in range(15)]
    return sum(status == (200 if n < config.QUESTIONS_PER_PERSON else 429) for n, status in enumerate(replies)), len(replies)


def logged() -> tuple[int, int]:
    """Does everything that happens to one person end up in the audit log?"""
    person, asker = lab.participant(), lab.researcher()
    project = lab.project(asker)
    lab.ask(asker, project, person)                       # refused
    policy = lab.agree(person)                            # gave permission
    ok(lab.ask(asker, project, person))                   # allowed
    ok(person.post(f"/consents/{policy}/revoke"))         # withdrew it
    lab.ask(asker, project, person)                       # refused
    expected = ["AUTHORIZATION DENY", "CONSENT_GIVEN SUCCESS", "AUTHORIZATION PERMIT", "CONSENT_WITHDRAWN SUCCESS", "AUTHORIZATION DENY"]
    found = lab.audit(person.account["participant_id"])[-5:]
    return sum(a == b for a, b in zip(expected, found)), len(expected)


def main() -> int:
    lab.build()
    earlier, rows = before(), []
    for title, attack in attacks.ATTACKS.items():
        print(f"{title} ...")
        for number, what, reply in attack():
            body = reply.json()
            where = {"login": "Sign-in", "project": "Project", "consent": "Permission", "vault": "Vault", "limit": "Limit"}.get(body.get("stopped_at"))
            rows.append({"number": number, "attack": title, "what": what, "before": earlier.get(number, "not counted"),
                         "after": attacks.result(reply), "where": where or ("Sign-in" if reply.status_code == 401 else "Account rules"),
                         "status": reply.status_code, "said": body.get("detail", "")})

    missing = set(earlier) - {row["number"] for row in rows}
    assert not missing, f"These earlier attempts weren't repeated: {missing}"
    print("Ordinary questions, limits and the audit log ...")
    right, asked, taken = legitimate()
    correct, decisions = limit_decisions()
    found, events = logged()
    with get_connection() as conn:
        from app.services import audit_service
        chain = audit_service.verify(conn)
    sealed = timed(lambda: question_service.vault().get_variant_records(lab.VARIANT), 40)
    _write(rows, earlier, dict(right=right, asked=asked, taken=taken, correct=correct, decisions=decisions,
                               found=found, events=events, chain=chain, sealed=sealed))
    through = [row["number"] for row in rows if row["after"] != "blocked"]
    print(f"{len(rows) - len(through)} of {len(rows)} attempts blocked. Wrote {REPORTS / 'RESULTS.md'}")
    return 1 if through or right < asked or correct < decisions or found < events else 0


def _spread(values: list[float]) -> str:
    return f"{statistics.median(values):.0f} ms, {statistics.quantiles(values, n=20)[-1]:.0f} ms"


def _write(rows: list[dict], earlier: dict, m: dict) -> None:
    same = [row for row in rows if row["number"] in earlier]
    new = [row for row in rows if row["number"] not in earlier]
    got = lambda some, when: sum(row[when] != "blocked" for row in some)  # noqa: E731
    lines = [
        "# Attack results: before and after", "",
        f"Run on {datetime.now(timezone.utc):%d %B %Y, %H:%M} UTC with Python {sys.version.split()[0]} and PostgreSQL, "
        "against the whole app through its public API, with made-up genomes. Written by `python -m security_testing.report`.", "",
        "**Before** is the integrated code this app was built from (`reports/before`). **After** is this app. "
        "The first run counted 15 attempts. The ones marked “not counted” were added for this run.", "",
        "| | Before | After |", "|---|---|---|",
        f"| The same {len(same)} attempts: got through | {got(same, 'before')} of {len(same)} | {got(same, 'after')} of {len(same)} |",
        f"| {len(new)} further attempts: got through | not counted | {got(new, 'after')} of {len(new)} |",
        f"| Ordinary questions answered correctly | 3 of 3 | {m['right']} of {m['asked']} |",
        f"| Right decisions at the question limit | 15 of 15 | {m['correct']} of {m['decisions']} |",
        f"| Events that reached the audit log | 3 of 3 (giving permission wasn't logged) | {m['found']} of {m['events']} |",
        f"| Audit entries whose hash is correct | not checked | {m['chain']['checked']} of {m['chain']['checked']} |" if m["chain"]["ok"] else "| Audit log | | **BROKEN** |",
        f"| Time for one question (median, 95th percentile) | | {_spread(m['taken'])} |",
        f"| Time to open one record safely (median, 95th percentile) | | {_spread(m['sealed'])} |", "",
        "## What changed", "",
        "| Gap | How it was closed |", "|---|---|",
        "| Anyone could create someone's permission (8) | Only the person themself can, while signed in. Every change is logged. |",
        "| One person's permission opened another's sample (9) | GENESIS looks the sample up. If a request names a different one, it is refused. |",
        "| A new project name meant a new allowance (3c) | A project must be approved by an admin, and the person asking must be on it. |",
        "| A second account had its own allowance (4b), and so did a colleague (5) | The whole team shares ten questions for each person. All projects together share thirty for each person and purpose, for good. |",
        "| A copied sign-in worked until it ran out (7e) | Each request is signed by the browser that signed in, and each signature works once. |",
        "| Group counts included people who never agreed, and were exact (found while building this) | Counts cover only people who agreed. They are blurred and rounded, and small ones are hidden. |",
        "", "## Every attempt", "", "| No. | Attempt | Before | After | Stopped by | Reply |", "|---|---|---|---|---|---|",
    ]
    title = None
    for row in rows:
        if row["attack"] != title:
            title = row["attack"]
            lines.append(f"| | **{title}** | | | | |")
        lines.append(f"| {row['number']} | {row['what']} | {row['before']} | {row['after']} | {row['where']} | {row['status']}: {row['said']} |")
    lines += [
        "", "## What this doesn't show", "",
        "- These are the attacks we thought of. Passing them doesn't prove there are no others.",
        "- People who work together on **different** approved projects can still learn up to thirty answers about one person. The admin's approval is what stands in the way of that.",
        "- The blur makes it hard to learn about one person by comparing counts, but not impossible for someone with many projects and a lot of patience.",
        "- Someone with full control of the server and its keys can read everything. Nothing here protects against that.",
        "",
    ]
    (REPORTS / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    sys.exit(main())
