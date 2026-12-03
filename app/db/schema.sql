-- Safe to run again: it only creates what is missing.

-- Links a research ID to a sample in the vault. Researchers only ever see the ID.
CREATE TABLE IF NOT EXISTS participants (
    participant_id TEXT PRIMARY KEY,
    sample_id TEXT NOT NULL UNIQUE,
    simulated BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS accounts (
    account_id UUID PRIMARY KEY,
    email TEXT NOT NULL UNIQUE CHECK (email = lower(email)),
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('participant', 'researcher', 'admin')),
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'ACTIVE', 'DISABLED')),
    organisation TEXT,
    participant_id TEXT UNIQUE REFERENCES participants,
    password_hash TEXT NOT NULL,
    failed_logins INTEGER NOT NULL DEFAULT 0,
    locked_until TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK ((role = 'participant') = (participant_id IS NOT NULL))
);

-- key_id is the fingerprint of a key that never leaves the person's browser.
CREATE TABLE IF NOT EXISTS sessions (
    session_id UUID PRIMARY KEY,
    account_id UUID NOT NULL REFERENCES accounts,
    key_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS sessions_by_account ON sessions (account_id);

-- Every signed request works once. Rows can go once the signature is too old anyway.
CREATE TABLE IF NOT EXISTS used_proofs (
    proof_id TEXT PRIMARY KEY,
    expires_at TIMESTAMPTZ NOT NULL
);

-- Codes an admin hands out: to join as a participant, or to set a new password.
CREATE TABLE IF NOT EXISTS one_time_codes (
    code_hash TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('JOIN', 'RESET')),
    participant_id TEXT REFERENCES participants,
    account_id UUID REFERENCES accounts,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS projects (
    project_id UUID PRIMARY KEY,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    purpose TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'APPROVED', 'DECLINED', 'CLOSED')),
    note TEXT,
    owner_id UUID NOT NULL REFERENCES accounts,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS project_members (
    project_id UUID NOT NULL REFERENCES projects,
    account_id UUID NOT NULL REFERENCES accounts,
    PRIMARY KEY (project_id, account_id)
);

CREATE TABLE IF NOT EXISTS consent_policies (
    policy_id UUID PRIMARY KEY,
    subject_id TEXT NOT NULL REFERENCES participants,
    data_scope TEXT NOT NULL,
    approved_purpose TEXT NOT NULL,
    recipient_role TEXT NOT NULL,
    expiry_date TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'REVOKED')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by TEXT NOT NULL,
    revoked_at TIMESTAMPTZ,
    revoked_by TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_consent
    ON consent_policies (subject_id, data_scope, approved_purpose, recipient_role)
    WHERE status = 'ACTIVE';
CREATE INDEX IF NOT EXISTS consent_by_purpose ON consent_policies (approved_purpose, status);

-- The catalogue researchers search. Genotypes are only ever in the vault.
CREATE TABLE IF NOT EXISTS variants (
    variant_id TEXT PRIMARY KEY,
    chromosome TEXT NOT NULL,
    position INTEGER NOT NULL,
    reference TEXT NOT NULL,
    alternate TEXT NOT NULL,
    gene TEXT,
    about TEXT
);

-- participant_id is empty for a question about the whole group.
-- answer is encrypted with the vault's key.
CREATE TABLE IF NOT EXISTS questions (
    question_id UUID PRIMARY KEY,
    asked_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    account_id UUID NOT NULL REFERENCES accounts,
    project_id UUID NOT NULL REFERENCES projects,
    participant_id TEXT,
    variant_id TEXT NOT NULL,
    stopped_at TEXT,
    answer BYTEA
);
CREATE INDEX IF NOT EXISTS questions_by_project ON questions (project_id, asked_at DESC);
CREATE INDEX IF NOT EXISTS questions_by_participant ON questions (participant_id, asked_at DESC);

CREATE TABLE IF NOT EXISTS governance_audit (
    id BIGSERIAL PRIMARY KEY,
    timestamp TEXT NOT NULL,
    actor_id TEXT,
    action TEXT NOT NULL,
    subject_id TEXT,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    details JSONB NOT NULL,
    previous_hash TEXT NOT NULL,
    event_hash TEXT NOT NULL
);

CREATE OR REPLACE FUNCTION refuse_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'The audit log can only be added to.';
END $$;
CREATE OR REPLACE TRIGGER audit_is_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON governance_audit
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_change();
