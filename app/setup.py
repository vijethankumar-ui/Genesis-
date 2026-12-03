"""Set GENESIS up on this computer:  python -m app.setup

Creates the secret keys, the database, the first admin and, unless told not to,
loads the real genome data. Run it again at any time: it only adds what is missing.
"""

import argparse
import secrets
import sys
import urllib.request
from uuid import uuid4

from app.core import config, security
from app.db.database import create_database, get_connection
from app.services import audit_service as audit
from app.services import dataset_service as dataset
from app.services import question_service

SIGN_IN_FILE = config.DATA_DIR / "sign-in.txt"


def prepare_secrets() -> None:
    from genesis_plugin.crypto_vault.keys import generate_dev_keys

    if not (config.KEY_DIR / "master.key").exists():
        generate_dev_keys(config.KEY_DIR)
        print(f"Made new vault keys in {config.KEY_DIR}. Without them the vault can't be opened, so back them up.")
    if not config.JWT_SECRET_KEY:
        config.JWT_SECRET_KEY = secrets.token_hex(32)
        with (config.ROOT / ".env").open("a", encoding="utf-8") as env:
            env.write(f"\nJWT_SECRET_KEY={config.JWT_SECRET_KEY}\n")
        print("Added a new JWT_SECRET_KEY to .env.")


def add_account(conn, role: str, name: str, email: str, **extra) -> str | None:
    """Create an approved account and return its password, or None if it already exists."""
    if conn.execute("SELECT 1 FROM accounts WHERE email = %s", (email,)).fetchone():
        return None
    password, account_id = security.new_code().lower(), uuid4()
    conn.execute(
        """
        INSERT INTO accounts (account_id, email, name, role, status, organisation, participant_id, password_hash)
        VALUES (%s, %s, %s, %s, 'ACTIVE', %s, %s, %s)
        """,
        (account_id, email, name, role, extra.get("organisation"), extra.get("participant_id"), security.hash_password(password)),
    )
    audit.record(conn, "ACCOUNT_CREATED", actor="setup", subject=account_id, role=role)
    with SIGN_IN_FILE.open("a", encoding="utf-8") as out:
        out.write(f"{role:12} {email:28} {password}\n")
    return password


def add_example_people(conn) -> None:
    """One researcher with an approved project, and one participant, to try things with."""
    if add_account(conn, "researcher", "Maya Rao", "researcher@example.com", organisation="Riverside Kidney Study") is None:
        return
    owner = conn.execute("SELECT account_id FROM accounts WHERE email = 'researcher@example.com'").fetchone()["account_id"]
    project_id = uuid4()
    conn.execute(
        "INSERT INTO projects (project_id, title, summary, purpose, owner_id, status) VALUES (%s, %s, %s, 'organ_health', %s, 'APPROVED')",
        (project_id, "Kidney health in later life",
         "Are people who carry the two APOL1 changes more likely to need kidney care?", owner),
    )
    conn.execute("INSERT INTO project_members VALUES (%s, %s)", (project_id, owner))
    audit.record(conn, "PROJECT_APPROVED", actor="setup", subject=project_id, reason="Example project.")
    place = conn.execute("SELECT participant_id FROM participants WHERE NOT simulated ORDER BY participant_id LIMIT 1").fetchone()
    if place:
        add_account(conn, "participant", "Sam Okafor", "participant@example.com", participant_id=place["participant_id"])


def get_dataset():
    path = config.RAW_DIR / dataset.VCF_NAME
    if not path.exists():
        print(f"Downloading the 1000 Genomes data for chromosome 22 (214 MB) from\n  {dataset.VCF_URL}")
        config.RAW_DIR.mkdir(parents=True, exist_ok=True)
        unfinished = path.with_suffix(".part")
        urllib.request.urlretrieve(dataset.VCF_URL, unfinished)
        unfinished.rename(path)
    if path.stat().st_size != dataset.VCF_BYTES:
        sys.exit(f"{path} isn't the right size, so it may be incomplete. Delete it and run this again.")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.setup", description=__doc__)
    parser.add_argument("--admin", default="admin@example.com", help="email for the first admin account")
    parser.add_argument("--variants", type=int, default=5000, help="how many variants to load (0 for none)")
    parser.add_argument("--examples", action="store_true", help="also add an example researcher, project and participant")
    args = parser.parse_args()

    if not config.DB_PASSWORD:
        sys.exit("Copy .env.example to .env and fill in DB_PASSWORD first.")
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    prepare_secrets()
    create_database()
    print(f"Database {config.DB_NAME} is ready.")

    if args.variants:
        path = get_dataset()
        print("Loading variants into the encrypted vault. This takes a few minutes.")
        with get_connection() as conn:
            added = dataset.load(conn, question_service.vault(), path, args.variants)
        print(f"Added {added} variants.")

    with get_connection() as conn:
        created = add_account(conn, "admin", "Admin", args.admin.lower())
        if args.examples:
            add_example_people(conn)
    if created:
        print(f"Sign-in details are in {SIGN_IN_FILE}. Change the passwords, then delete that file.")
    print("Start GENESIS with:  python -m app")


if __name__ == "__main__":
    main()
