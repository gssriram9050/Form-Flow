-- FormFlow D1 SQLite Migration (0002_auth_otp_google_security)
-- Preserves existing users rows while enabling nullable password_hash for Google-only accounts,
-- adding OAuth/session versioning columns, OTP verifications, and durable rate limiting.

PRAGMA defer_foreign_keys = ON;

CREATE TABLE users_new (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    hashed_password TEXT,
    full_name TEXT,
    google_sub TEXT,
    avatar_url TEXT,
    auth_provider TEXT NOT NULL DEFAULT 'email',
    email_verified INTEGER NOT NULL DEFAULT 1,
    session_version INTEGER NOT NULL DEFAULT 1,
    is_active INTEGER NOT NULL DEFAULT 1,
    is_admin INTEGER NOT NULL DEFAULT 0,
    last_login TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

INSERT INTO users_new (
    id,
    email,
    hashed_password,
    full_name,
    google_sub,
    avatar_url,
    auth_provider,
    email_verified,
    session_version,
    is_active,
    is_admin,
    last_login,
    created_at,
    updated_at
)
SELECT
    id,
    email,
    hashed_password,
    full_name,
    NULL,
    NULL,
    'email',
    1,
    1,
    is_active,
    is_admin,
    last_login,
    created_at,
    updated_at
FROM users;

DROP TABLE users;
ALTER TABLE users_new RENAME TO users;

CREATE INDEX IF NOT EXISTS ix_users_email ON users (email);
CREATE UNIQUE INDEX IF NOT EXISTS ix_users_google_sub ON users (google_sub) WHERE google_sub IS NOT NULL;

CREATE TABLE IF NOT EXISTS otp_verifications (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    purpose TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    payload_json TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    resend_count INTEGER NOT NULL DEFAULT 0,
    last_sent_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_otp_email_purpose_created ON otp_verifications (email, purpose, created_at);

CREATE TABLE IF NOT EXISTS rate_limits (
    key TEXT PRIMARY KEY,
    count INTEGER NOT NULL DEFAULT 0,
    window_start TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
