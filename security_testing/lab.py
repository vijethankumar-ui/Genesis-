"""A throwaway GENESIS full of made-up people, for the tests and the attacks.

Importing this module points the app at its own database (``genesis_test``) and a
temporary folder, so nothing here can touch your real data. Import it before ``app``.
"""

import atexit
import gzip
import json
import os
import random
import shutil
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(tempfile.mkdtemp(prefix="genesis-test-"))
atexit.register(shutil.rmtree, DATA, ignore_errors=True)
os.environ.update(
    DB_NAME="genesis_test",
    GENESIS_DATA_DIR=str(DATA),
    JWT_SECRET_KEY="only-used-by-the-tests-" + uuid.uuid4().hex,
    GENESIS_VAULT_DIR=str(DATA / "vault"),
    GENESIS_MASTER_KEY_FILE=str(DATA / "keys" / "master.key"),
    GENESIS_SIGNING_KEY_FILE=str(DATA / "keys" / "ed25519-private.pem"),
    GENESIS_TRUSTED_PUBLIC_KEY_FILE=str(DATA / "keys" / "ed25519-public.pem"),
)

import jwt  # noqa: E402
import psycopg  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from jwt.algorithms import ECAlgorithm  # noqa: E402

from app.core import config, security  # noqa: E402
from app.db.database import _settings, create_database, get_connection  # noqa: E402
from app.main import app  # noqa: E402
from app.services import dataset_service as dataset  # noqa: E402
from app.services import question_service  # noqa: E402
from genesis_plugin.crypto_vault.keys import generate_dev_keys  # noqa: E402

SITE = "http://testserver"
PASSWORD = "a long test password"
CANCER, ORGANS, ANCESTRY = "cancer_research", "organ_health", "ancestry_research"
VARIANT, RARE = "rs738409", "rs1065852"   # RARE is carried by exactly two people
PEOPLE, ENROLLED = 160, 80


class Browser:
    """Signs every request with its own key, as a real browser running GENESIS does."""

    def __init__(self):
        self.http = TestClient(app, base_url=SITE, raise_server_exceptions=False)
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.account: dict = {}

    def proof(self, method: str, path: str, *, key=None, issued: float = 0, **claims) -> str:
        key = key or self.key
        public = ECAlgorithm.to_jwk(key.public_key(), as_dict=True)
        return jwt.encode(
            {"htm": method, "htu": SITE + path.split("?")[0], "iat": int(time.time() + issued), "jti": uuid.uuid4().hex, **claims},
            key, algorithm="ES256",
            headers={"typ": "dpop+jwt", "jwk": {name: public[name] for name in ("kty", "crv", "x", "y")}},
        )

    def send(self, method: str, path: str, body=None, *, proof: str | None = None, token: str | None = None):
        headers = {"DPoP": proof or self.proof(method, path)}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return self.http.request(method, path, json=body, headers=headers)

    def get(self, path: str, **how):
        return self.send("GET", path, **how)

    def post(self, path: str, body=None, **how):
        return self.send("POST", path, body, **how)

    def sign_in(self, email: str, password: str = PASSWORD) -> "Browser":
        ok(self.post("/auth/login", {"email": email, "password": password}))
        self.account = ok(self.get("/auth/me"))
        return self

    @property
    def token(self) -> str:
        return self.http.cookies[security.COOKIE]


def ok(response):
    """The body of a reply that had to succeed."""
    assert response.status_code in (200, 201), f"{response.status_code}: {response.text}"
    return response.json()


# --------------------------------------------------------------------------- #
# The made-up world
# --------------------------------------------------------------------------- #
def _write_dataset(path: Path) -> None:
    """A small file in the same format as the real one."""
    chance = random.Random(4)
    samples = [f"HG{n:05d}" for n in range(1, PEOPLE + 1)]
    spread = [(16_100_000 + n * 1_000_000, f"rs{9000 + n}", "A", "G") for n in range(30)]
    known = [(44_324_727, VARIANT, "C", "G"), (42_526_694, RARE, "G", "A")]
    with gzip.open(path, "wt", encoding="ascii") as out:
        out.write("##fileformat=VCFv4.1\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t" + "\t".join(samples) + "\n")
        for position, name, reference, alternate in sorted(spread + known):
            carriers = set(samples[:2]) if name == RARE else {s for s in samples if chance.random() < 0.4}
            genotypes = ["0|1" if sample in carriers else "0|0" for sample in samples]
            out.write(f"22\t{position}\t{name}\t{reference}\t{alternate}\t100\tPASS\tAC=1;AF=0.3;AN=320\tGT\t" + "\t".join(genotypes) + "\n")


def build() -> None:
    """Start again from nothing: a new database, new keys and a small made-up dataset."""
    assert config.DB_NAME == "genesis_test" and config.DATA_DIR == DATA.resolve(), "Import security_testing.lab before app."
    with psycopg.connect(**_settings("postgres"), autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS genesis_test WITH (FORCE)")
    generate_dev_keys(config.KEY_DIR)
    create_database()
    path = DATA / "made-up.vcf.gz"
    _write_dataset(path)
    dataset.ENROLLED = ENROLLED
    with get_connection() as conn:
        dataset.load(conn, question_service.vault(), path, wanted=30, report=lambda message: None)


_admin: Browser | None = None


def admin() -> Browser:
    """The one account that can't be made through the app itself."""
    global _admin
    if _admin is None:
        with get_connection() as conn:
            conn.execute(
                "INSERT INTO accounts (account_id, email, name, role, status, password_hash) VALUES (%s, 'admin@test.example', 'Admin', 'admin', 'ACTIVE', %s)",
                (uuid.uuid4(), security.hash_password(PASSWORD)),
            )
        _admin = Browser().sign_in("admin@test.example")
    return _admin


def _email(name: str) -> str:
    return f"{name}-{uuid.uuid4().hex[:8]}@test.example"


def join_as_researcher(name: str = "researcher") -> str:
    """Ask for an account and return its email. It still needs approving."""
    email = _email(name)
    ok(Browser().post("/auth/join", {"role": "researcher", "name": name.title(), "email": email,
                                     "password": PASSWORD, "organisation": "Test University"}))
    return email


def researcher(name: str = "researcher") -> Browser:
    email = join_as_researcher(name)
    account = next(a for a in ok(admin().get("/admin/accounts")) if a["email"] == email)
    ok(admin().post(f"/admin/accounts/{account['account_id']}/status", {"status": "ACTIVE"}))
    return Browser().sign_in(email)


def participant(name: str = "participant") -> Browser:
    email, code = _email(name), ok(admin().post("/admin/participant-codes"))["code"]
    ok(Browser().post("/auth/join", {"role": "participant", "name": name.title(), "email": email, "password": PASSWORD, "code": code}))
    return Browser().sign_in(email)


def agree(person: Browser, purpose: str = CANCER) -> str:
    """The participant gives permission. Returns its policy_id."""
    until = datetime.now(timezone.utc) + timedelta(days=30)
    return ok(person.post("/consents", {"approved_purpose": purpose, "expiry_date": until.isoformat()}))["policy_id"]


def project(owner: Browser, purpose: str = CANCER, team: tuple[Browser, ...] = ()) -> str:
    """An approved project, with any colleagues added to it."""
    project_id = ok(owner.post("/projects", {"title": "Test project", "summary": "Something to ask about.", "purpose": purpose}))["project_id"]
    ok(admin().post(f"/projects/{project_id}/decision", {"decision": "APPROVED"}))
    for colleague in team:
        ok(owner.post(f"/projects/{project_id}/members", {"email": colleague.account["email"]}))
    return project_id


def ask(asker: Browser, project_id: str, person: Browser | str | None = None, *, variant: str = VARIANT, token=None, proof=None, **extra):
    """Ask about one person, or about the group if there is no person."""
    body = {"project_id": project_id, "variant_id": variant, "query_type": "variant_presence" if person else "variant_count", **extra}
    if person:
        body["participant_id"] = person if isinstance(person, str) else person.account["participant_id"]
    return asker.post("/query", body, token=token, proof=proof)


def sample_of(participant_id: str) -> str:
    with get_connection() as conn:
        return conn.execute("SELECT sample_id FROM participants WHERE participant_id = %s", (participant_id,)).fetchone()["sample_id"]


def truth(participant_id: str, variant: str = VARIANT) -> bool:
    """The answer GENESIS should give, read straight from the vault."""
    record = question_service.vault().get_variant_records(variant)[0]
    return "1" in record["genotypes"][sample_of(participant_id)]


@contextmanager
def altered(variant: str):
    """Someone with access to the disk changes one character of an encrypted record."""
    repository = question_service.vault()
    with repository._connect() as index:
        (record_id,) = index.execute("SELECT record_id FROM variant_index WHERE variant_id = ?", (variant,)).fetchone()
    path = repository._vault._record_path(record_id)
    original = path.read_bytes()
    envelope = json.loads(original)
    text = envelope["ciphertext_b64"]
    envelope["ciphertext_b64"] = ("B" if text[0] == "A" else "A") + text[1:]
    path.write_text(json.dumps(envelope), encoding="utf-8")
    try:
        yield
    finally:
        path.write_bytes(original)


def audit(subject: str) -> list[str]:
    """What the log says happened to someone, oldest first."""
    with get_connection() as conn:
        rows = conn.execute("SELECT action, decision FROM governance_audit WHERE subject_id = %s ORDER BY id", (subject,)).fetchall()
    return [f"{row['action']} {row['decision']}" for row in rows]
