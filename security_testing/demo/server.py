"""Local demo server for GENESIS: ask a question, run the attacks, see the results.

Run from the repository root:  python -m security_testing.demo

LOCAL ONLY. Like the test suite, it mints login tokens for made-up researchers,
so it listens on 127.0.0.1 and must never be deployed. It does not change the
GENESIS code: every request goes through the real app, in-process.

Storage: the demo keeps its own budget, identity, exposure and vault files in
``data/processed/demo`` (gitignored). Consent policies and audit rows go to the
Postgres database configured in ``.env``, as they do for the test suite.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
load_dotenv(ROOT / ".env", override=True)

DATA = ROOT / "data" / "processed" / "demo"
os.environ["GENESIS_VAULT_DIR"] = str(DATA / "vault")
# Without this, a stopped database takes over four minutes to report on Windows.
os.environ.setdefault("PGCONNECT_TIMEOUT", "2")

import psycopg  # noqa: E402
import uvicorn  # noqa: E402
from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pydantic import BaseModel  # noqa: E402
from starlette.middleware.trustedhost import TrustedHostMiddleware  # noqa: E402

import app.main as genesis  # noqa: E402
from genesis_plugin.crypto_vault.exceptions import KeyConfigError  # noqa: E402
from security_testing import lab  # noqa: E402
from security_testing.demo import attacks  # noqa: E402

# The app reads these when it first opens each store, so set them before any request.
genesis.IDENTITY_DB_PATH = DATA / "researcher_identities.db"
genesis.BUDGET_DB_PATH = DATA / "disclosure_budget.db"
genesis.FAMILIAL_EXPOSURE_DB_PATH = DATA / "familial_exposure.db"
genesis.VAULT_INDEX_PATH = DATA / "vault" / "variant_index.db"

HOST, PORT = "127.0.0.1", 8100
STATIC = Path(__file__).parent / "static"
REPORTS = ROOT / "security_testing" / "reports"

# A failure inside GENESIS should reach the page as a 500, not crash the demo.
client = TestClient(genesis.app, raise_server_exceptions=False)

demo = FastAPI(title="GENESIS demo", docs_url=None, redoc_url=None, openapi_url=None)
demo.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@demo.middleware("http")
async def always_recheck(request, call_next):
    """Without this, browsers may keep showing an old page after the files change."""
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "no-cache")
    return response


NO_DATABASE = "Can't reach the Postgres database. Start it with: docker start genesis-pg"


def explain(exc: Exception) -> str:
    if isinstance(exc, psycopg.OperationalError):
        return NO_DATABASE
    if isinstance(exc, KeyConfigError):
        return f"The vault keys aren't set up. See security_testing/README.md. ({exc})"
    return f"{type(exc).__name__}: {exc}"


@demo.get("/api/status")
def status():
    genesis.check_database_connection()  # a failure becomes a 503 below
    return {"database": "connected"}


@demo.exception_handler(psycopg.OperationalError)
@demo.exception_handler(KeyConfigError)
def setup_problem(_request, exc):
    return JSONResponse(status_code=503, content={"detail": explain(exc)})


# --------------------------------------------------------------------------- #
# Query panel
# --------------------------------------------------------------------------- #
# label, purpose agreed to, still active?, genotype for each variant below
PEOPLE = (
    ("Participant 1", attacks.CANCER, True, ("1|0", "0|0", "0|1")),
    ("Participant 2", attacks.ANCESTRY, True, ("0|0", "1|1", "0|0")),
    ("Participant 3", attacks.CANCER, False, ("1|1", "0|0", "1|0")),
)
VARIANTS = ("rsDEMO1", "rsDEMO2", "rsDEMO3")

_scenario: dict | None = None
_scenario_lock = threading.Lock()


def new_scenario() -> dict:
    """Fresh participants and consents, so the query budget starts at zero."""
    s = attacks.Session(client)
    people = []
    for i, (label, purpose, active, _) in enumerate(PEOPLE, start=1):
        participant = s.name(f"participant-{i}")
        policy = lab.create_consent(participant, purpose, "researcher")
        if not active:
            lab.revoke_consent(policy.policy_id, actor_id="demo")
        people.append({"id": participant, "label": label, "purpose": purpose,
                       "active": active, "consent_id": str(policy.policy_id)})
    variants = []
    for column, label in enumerate(VARIANTS):
        variant = s.name(label)
        lab.seed_variant_record(
            variant, {p["id"]: row[3][column] for p, row in zip(people, PEOPLE)})
        variants.append({"id": variant, "label": label})
    return {"researcher": s.researcher("researcher"), "stranger": s.name("unregistered"),
            "people": people, "variants": variants}


def scenario(reset: bool = False) -> dict:
    global _scenario
    with _scenario_lock:
        if reset and _scenario:
            for person in _scenario["people"]:
                if person["active"]:
                    lab.revoke_consent(person["consent_id"], actor_id="demo")
        if reset or _scenario is None:
            _scenario = new_scenario()
        return _scenario


@demo.get("/api/scenario")
def read_scenario():
    return scenario()


@demo.post("/api/scenario/reset")
def reset_scenario():
    return scenario(reset=True)


class Question(BaseModel):
    person: int
    variant: int
    purpose: Literal["cancer_research", "ancestry_research"]
    question: Literal["variant_presence", "variant_count"]
    asker: Literal["researcher", "expired", "stranger"]


@demo.post("/api/query")
def ask(q: Question):
    s = scenario()
    try:
        if q.person < 0 or q.variant < 0:
            raise IndexError
        person, variant = s["people"][q.person], s["variants"][q.variant]
    except IndexError:
        raise HTTPException(status_code=422, detail="Unknown participant or variant") from None

    requester = s["stranger"] if q.asker == "stranger" else s["researcher"]
    token = lab.make_auth_token(requester, "researcher", minutes=-5 if q.asker == "expired" else 10)
    body = {
        "participant_id": person["id"], "requester_id": requester,
        "project_id": attacks.PROJECT, "purpose": q.purpose,
        "consent_id": person["consent_id"], "query_type": q.question,
        "variant_id": variant["id"],
    }
    if q.question == "variant_presence":
        body["sample_id"] = person["id"]
    resp = lab.query(client, token=token, **body)
    if not attacks.is_decision(resp):  # a crash is not a refusal
        genesis.check_database_connection()  # raises if that is the reason
        raise HTTPException(status_code=502, detail=f"GENESIS failed with a {resp.status_code} error.")
    return {
        "status": resp.status_code,
        "stopped_at": attacks.stopped_at(resp),
        "answer": resp.json()["result"] if resp.status_code == 200 else None,
        "detail": attacks.detail_of(resp) if resp.status_code != 200 else "",
        "budget": lab.budget_status(person["id"], s["researcher"], attacks.PROJECT,
                                    q.purpose, person["consent_id"]),
        "request": body,
        "response": resp.json() if "json" in resp.headers.get("content-type", "") else resp.text,
    }


# --------------------------------------------------------------------------- #
# Attack lab
# --------------------------------------------------------------------------- #
@demo.get("/api/attacks")
def list_attacks():
    return [{"id": a.id, "title": a.title, "story": a.story, "defence": a.defence}
            for a in attacks.ATTACKS.values()]


@demo.post("/api/attacks/{attack_id}/run")
def run(attack_id: str):
    """Stream one JSON object per line, as each real request finishes."""
    attack = attacks.ATTACKS.get(attack_id)
    if attack is None:
        raise HTTPException(status_code=404, detail="Unknown attack")

    def lines():
        try:
            for event in attacks.run_attack(attack, client):
                yield json.dumps(event) + "\n"
        except Exception as exc:  # the stream has started, so report it in-band
            yield json.dumps({"type": "error", "message": explain(exc)}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


# --------------------------------------------------------------------------- #
# Results: read from the committed reports, never retyped here
# --------------------------------------------------------------------------- #
def section(markdown: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}.*?\n(.*?)(?=^## |\Z)", markdown, re.M | re.S)
    if not match:
        raise ValueError(f"Section '{heading}' is missing from the report")
    return match.group(1)


def table(markdown: str) -> list[dict]:
    rows = [[cell.strip() for cell in line.strip().strip("|").split("|")]
            for line in markdown.splitlines() if line.startswith("|")]
    header, body = rows[0], rows[2:]
    return [dict(zip(header, row)) for row in body]


# Which check refused each reported attempt. The report records only the response,
# and each code comes from one check. Attack 6 goes straight to the vault, so its
# "response" is the name of the vault's error.
REFUSED_BY = {"200": None, "401": "login", "403": "consent", "429": "budget"}


def reported_attempts(metrics: str) -> list[dict]:
    attempts = []
    for row in table(section(metrics, "Attack matrix")):
        if row["Class"] == "legitimate":
            continue
        number = row["ID"].removeprefix("A")
        attempts.append({
            "id": number, "attack": number[0], "description": row["Description"],
            "got_through": row["Observed"] == "allowed", "response": row["Status"],
            "stopped_at": REFUSED_BY.get(row["Status"], "vault"),
        })
    return attempts


@demo.get("/api/results")
def results():
    try:
        metrics = (REPORTS / "METRICS.md").read_text(encoding="utf-8")
        report = (REPORTS / "RESULTS.md").read_text(encoding="utf-8")
        generated = re.search(r"^Generated: (\S+)", metrics, re.M)
        findings = [
            {"title": title, "text": text.strip(), "fix": (fix or "").strip()}
            for title, text, fix in re.findall(
                r"^\d+\. \*\*(.+?)\*\*\s*(.*?)(?:\*Fix:\*\s*(.*))?$",
                section(report, "Findings (ranked)"), re.M)
        ]
        return {
            "generated": generated.group(1) if generated else None,
            "metrics": table(section(metrics, "Headline metrics")),
            "attempts": reported_attempts(metrics),
            "findings": findings,
        }
    except (OSError, ValueError, IndexError, KeyError) as exc:
        raise HTTPException(status_code=500, detail=f"Can't read the reports: {exc}") from exc


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #
@demo.get("/")
def page():
    return FileResponse(STATIC / "index.html")


demo.mount("/static", StaticFiles(directory=STATIC), name="static")


def main() -> None:
    print(f"GENESIS demo: http://localhost:{PORT}  (Ctrl+C to stop)")
    uvicorn.run(demo, host=HOST, port=PORT, log_level="warning")
