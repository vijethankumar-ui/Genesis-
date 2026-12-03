"""Settings, read from environment variables or the .env file next to this project."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

# PostgreSQL
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "genesis_app")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD")

# Keys, the encrypted vault, the question budgets and the raw dataset. Keep this
# outside any folder that syncs to the cloud.
DATA_DIR = Path(os.getenv("GENESIS_DATA_DIR", ROOT / "data")).resolve()
KEY_DIR = DATA_DIR / "keys"
RAW_DIR = DATA_DIR / "raw"
VAULT_INDEX_PATH = DATA_DIR / "vault" / "variant_index.db"
BUDGET_DB_PATH = DATA_DIR / "budgets" / "disclosure_budget.db"
EXPOSURE_DB_PATH = DATA_DIR / "budgets" / "familial_exposure.db"

# The vault module reads these itself.
os.environ.setdefault("GENESIS_VAULT_DIR", str(DATA_DIR / "vault"))
os.environ.setdefault("GENESIS_MASTER_KEY_FILE", str(KEY_DIR / "master.key"))
os.environ.setdefault("GENESIS_SIGNING_KEY_FILE", str(KEY_DIR / "ed25519-private.pem"))
os.environ.setdefault("GENESIS_TRUSTED_PUBLIC_KEY_FILE", str(KEY_DIR / "ed25519-public.pem"))

# Signing in
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")
JWT_ALGORITHM = "HS256"
SESSION_HOURS = 8          # sign in again after this long, whatever happens
SESSION_IDLE_MINUTES = 30  # or after this long without doing anything
PROOF_SECONDS = 60         # how old a signed request may be
MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 5

# The names this server answers to. Add your own when it sits behind a domain.
ALLOWED_HOSTS = os.getenv("GENESIS_HOSTS", "localhost,127.0.0.1,testserver").split(",")

# What people can agree to, and what a project can be approved for.
PURPOSES = {
    "cancer_research": "Cancer research",
    "medicine_response": "How people respond to medicines",
    "organ_health": "Liver and kidney health",
    "ancestry_research": "Ancestry and human history",
}

# Disclosure limits
QUESTIONS_PER_PERSON = 10      # one project, one person: shared by the whole team
QUESTIONS_PER_PURPOSE = 30     # one person, one purpose: all projects together, for good
GROUP_QUESTIONS = 50           # one project's questions about the whole group
MIN_GROUP = 20                 # smallest group a count is given for
COUNT_STEP = 5                 # counts are rounded to this, and hidden below it
COUNT_PRIVACY = 0.5            # how much a count is blurred first: lower is blurrier
