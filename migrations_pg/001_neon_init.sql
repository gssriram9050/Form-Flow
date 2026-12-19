-- FormFlow Neon PostgreSQL Initial Schema Migration (001_neon_init)
-- Matches all 13 active tables and indexes with UUID columns stored as TEXT
-- so = ANY($N) with list[str] works uniformly in asyncpg alongside native BOOLEAN and TIMESTAMPTZ.

CREATE TABLE IF NOT EXISTS system_metadata (
    id SERIAL PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    value TEXT NOT NULL,
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_system_metadata_key ON system_metadata (key);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    hashed_password TEXT,
    full_name TEXT,
    google_sub TEXT,
    avatar_url TEXT,
    auth_provider TEXT NOT NULL DEFAULT 'email',
    email_verified BOOLEAN NOT NULL DEFAULT TRUE,
    session_version INTEGER NOT NULL DEFAULT 1,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    is_admin BOOLEAN NOT NULL DEFAULT FALSE,
    last_login TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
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
    last_sent_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_otp_email_purpose_created ON otp_verifications (email, purpose, created_at);

CREATE TABLE IF NOT EXISTS rate_limits (
    key TEXT PRIMARY KEY,
    count INTEGER NOT NULL DEFAULT 0,
    window_start TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS forms (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    owner_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    retention_days INTEGER DEFAULT 90,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_forms_title ON forms (title);
CREATE INDEX IF NOT EXISTS ix_forms_owner_id ON forms (owner_id);
CREATE INDEX IF NOT EXISTS ix_forms_status ON forms (status);
CREATE INDEX IF NOT EXISTS ix_forms_is_active ON forms (is_active);

CREATE TABLE IF NOT EXISTS form_versions (
    id TEXT PRIMARY KEY,
    form_id TEXT NOT NULL REFERENCES forms(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    shareable_slug TEXT NOT NULL UNIQUE,
    is_published BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    published_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (form_id, version_number)
);
CREATE INDEX IF NOT EXISTS ix_form_versions_form_id ON form_versions (form_id);
CREATE INDEX IF NOT EXISTS ix_form_versions_shareable_slug ON form_versions (shareable_slug);
CREATE INDEX IF NOT EXISTS ix_form_versions_is_published ON form_versions (is_published);
CREATE INDEX IF NOT EXISTS ix_form_versions_is_active ON form_versions (is_active);

CREATE TABLE IF NOT EXISTS fields (
    id TEXT PRIMARY KEY,
    form_version_id TEXT NOT NULL REFERENCES form_versions(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    label TEXT NOT NULL,
    field_type TEXT NOT NULL,
    placeholder TEXT,
    help_text TEXT,
    is_required BOOLEAN NOT NULL DEFAULT FALSE,
    is_hidden BOOLEAN NOT NULL DEFAULT FALSE,
    order_index INTEGER NOT NULL DEFAULT 0,
    validation_config TEXT NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (form_version_id, name)
);
CREATE INDEX IF NOT EXISTS ix_fields_form_version_id ON fields (form_version_id);
CREATE INDEX IF NOT EXISTS ix_fields_field_type ON fields (field_type);
CREATE INDEX IF NOT EXISTS ix_fields_order_index ON fields (order_index);
CREATE INDEX IF NOT EXISTS ix_fields_form_version_order ON fields (form_version_id, order_index);

CREATE TABLE IF NOT EXISTS field_options (
    id TEXT PRIMARY KEY,
    field_id TEXT NOT NULL REFERENCES fields(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    value TEXT NOT NULL,
    order_index INTEGER NOT NULL DEFAULT 0,
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (field_id, value)
);
CREATE INDEX IF NOT EXISTS ix_field_options_field_id ON field_options (field_id);
CREATE INDEX IF NOT EXISTS ix_field_options_field_order ON field_options (field_id, order_index);

CREATE TABLE IF NOT EXISTS conditional_rules (
    id TEXT PRIMARY KEY,
    form_version_id TEXT NOT NULL REFERENCES form_versions(id) ON DELETE CASCADE,
    name TEXT,
    trigger_field_id TEXT NOT NULL REFERENCES fields(id) ON DELETE CASCADE,
    operator TEXT NOT NULL,
    comparison_value TEXT,
    target_field_id TEXT NOT NULL REFERENCES fields(id) ON DELETE CASCADE,
    action TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_conditional_rules_form_version_id ON conditional_rules (form_version_id);
CREATE INDEX IF NOT EXISTS ix_conditional_rules_trigger_field_id ON conditional_rules (trigger_field_id);
CREATE INDEX IF NOT EXISTS ix_conditional_rules_target_field_id ON conditional_rules (target_field_id);

CREATE TABLE IF NOT EXISTS submissions (
    id TEXT PRIMARY KEY,
    form_version_id TEXT NOT NULL REFERENCES form_versions(id) ON DELETE CASCADE,
    submitted_by_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'submitted',
    respondent_ip TEXT,
    user_agent TEXT,
    started_at TIMESTAMPTZ,
    submitted_at TIMESTAMPTZ,
    completion_time_seconds INTEGER,
    response_id TEXT UNIQUE,
    is_archived BOOLEAN NOT NULL DEFAULT FALSE,
    archived_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_submissions_form_version_id ON submissions (form_version_id);
CREATE INDEX IF NOT EXISTS ix_submissions_submitted_by_id ON submissions (submitted_by_id);
CREATE INDEX IF NOT EXISTS ix_submissions_status ON submissions (status);
CREATE INDEX IF NOT EXISTS ix_submissions_started_at ON submissions (started_at);
CREATE INDEX IF NOT EXISTS ix_submissions_submitted_at ON submissions (submitted_at);
CREATE INDEX IF NOT EXISTS ix_submissions_response_id ON submissions (response_id);
CREATE INDEX IF NOT EXISTS ix_submissions_is_archived ON submissions (is_archived);
CREATE INDEX IF NOT EXISTS ix_submissions_version_date ON submissions (form_version_id, submitted_at);
CREATE INDEX IF NOT EXISTS ix_submissions_version_status ON submissions (form_version_id, status);

CREATE TABLE IF NOT EXISTS response_values (
    id TEXT PRIMARY KEY,
    submission_id TEXT NOT NULL REFERENCES submissions(id) ON DELETE CASCADE,
    field_id TEXT NOT NULL REFERENCES fields(id) ON DELETE CASCADE,
    value_text TEXT,
    value_number DOUBLE PRECISION,
    value_json TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    UNIQUE (submission_id, field_id)
);
CREATE INDEX IF NOT EXISTS ix_response_values_submission_id ON response_values (submission_id);
CREATE INDEX IF NOT EXISTS ix_response_values_field_id ON response_values (field_id);
CREATE INDEX IF NOT EXISTS ix_response_values_submission_field ON response_values (submission_id, field_id);
CREATE INDEX IF NOT EXISTS ix_response_values_value_number ON response_values (value_number);

CREATE TABLE IF NOT EXISTS uploaded_files (
    id TEXT PRIMARY KEY,
    original_name TEXT NOT NULL,
    stored_name TEXT NOT NULL UNIQUE,
    file_path TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    mime_type TEXT,
    uploaded_at TIMESTAMPTZ NOT NULL,
    uploaded_by_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    form_id TEXT REFERENCES forms(id) ON DELETE SET NULL,
    submission_id TEXT REFERENCES submissions(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_uploaded_files_stored_name ON uploaded_files (stored_name);
CREATE INDEX IF NOT EXISTS ix_uploaded_files_uploaded_at ON uploaded_files (uploaded_at);
CREATE INDEX IF NOT EXISTS ix_uploaded_files_uploaded_by_id ON uploaded_files (uploaded_by_id);
CREATE INDEX IF NOT EXISTS ix_uploaded_files_form_id ON uploaded_files (form_id);
CREATE INDEX IF NOT EXISTS ix_uploaded_files_submission_id ON uploaded_files (submission_id);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    form_id TEXT REFERENCES forms(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    target_ids TEXT NOT NULL DEFAULT '[]',
    details TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_audit_logs_user_id ON audit_logs (user_id);
CREATE INDEX IF NOT EXISTS ix_audit_logs_form_id ON audit_logs (form_id);
CREATE INDEX IF NOT EXISTS ix_audit_logs_action ON audit_logs (action);
