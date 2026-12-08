"""
Pytest Configuration and Test Fixtures.

Isolates all test runs into a dedicated test database (`workflow_automation_test_db`)
so that live PostgreSQL data (user accounts, forms, versions, and responses)
in `workflow_automation_db` remains 100% untouched and permanently persistent.
"""
import os
import pytest
from unittest.mock import MagicMock
import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

# Isolate tests into a dedicated database before app modules load
TEST_DB_NAME = "workflow_automation_test_db"
os.environ["POSTGRES_DB"] = TEST_DB_NAME
os.environ["APP_ENV"] = "testing"

# Ensure the test database exists in PostgreSQL
try:
    admin_conn = psycopg2.connect(
        dbname="postgres",
        user=os.environ.get("POSTGRES_USER", "postgres"),
        password=os.environ.get("POSTGRES_PASSWORD", "postgres"),
        host=os.environ.get("POSTGRES_SERVER", "127.0.0.1"),
        port=int(os.environ.get("POSTGRES_PORT", 5432)),
    )
    admin_conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    with admin_conn.cursor() as cur:
        cur.execute(f"SELECT 1 FROM pg_database WHERE datname='{TEST_DB_NAME}';")
        if not cur.fetchone():
            cur.execute(f"CREATE DATABASE {TEST_DB_NAME};")
    admin_conn.close()
except Exception:
    pass

from sqlalchemy.orm import Session
from sqlalchemy import text
from app.db.base import Base
from app.db.session import engine, get_db
from app.main import app
from fastapi.testclient import TestClient

# Ensure test database schema has all tables created and synced
Base.metadata.create_all(bind=engine)
try:
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE submissions ALTER COLUMN submitted_at DROP NOT NULL;"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_submissions_started_at ON submissions (started_at);"))
        conn.execute(text("ALTER TABLE forms ADD COLUMN IF NOT EXISTS retention_days INTEGER DEFAULT 90;"))
        conn.execute(text("ALTER TABLE submissions ADD COLUMN IF NOT EXISTS is_archived BOOLEAN NOT NULL DEFAULT false;"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_submissions_is_archived ON submissions (is_archived);"))
        conn.execute(text("ALTER TABLE submissions ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;"))
except Exception:
    pass


@pytest.fixture(scope="session", autouse=True)
def clean_test_database_lifecycle():
    """
    Cleans tables in the dedicated test database before and after the test session.
    Never affects or touches the live production database.
    """
    uploads_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
    uploads_before = set(os.listdir(uploads_dir)) if os.path.exists(uploads_dir) else set()

    try:
        with engine.begin() as conn:
            conn.execute(text("TRUNCATE TABLE audit_logs, uploaded_files, response_values, submissions, conditional_rules, field_options, fields, form_versions, forms, users CASCADE;"))
    except Exception:
        pass

    yield

    if os.path.exists(uploads_dir):
        for fname in set(os.listdir(uploads_dir)) - uploads_before:
            fpath = os.path.join(uploads_dir, fname)
            if os.path.isfile(fpath):
                try:
                    os.remove(fpath)
                except OSError:
                    pass

    try:
        with engine.begin() as conn:
            conn.execute(text("TRUNCATE TABLE audit_logs, uploaded_files, response_values, submissions, conditional_rules, field_options, fields, form_versions, forms, users CASCADE;"))
    except Exception:
        pass


@pytest.fixture(scope="function")
def mock_db_session():
    """
    Provides a mocked PostgreSQL database session for unit testing.
    Configures scalar returns for health queries.
    """
    session = MagicMock(spec=Session)

    def mock_execute(statement, *args, **kwargs):
        mock_result = MagicMock()
        stmt_str = str(statement)
        if "SELECT 1" in stmt_str:
            mock_result.scalar.return_value = 1
        elif "version" in stmt_str:
            mock_result.scalar.return_value = "PostgreSQL 17.11 on x86_64-pc-windows-msvc"
        else:
            mock_result.scalar.return_value = 1
        mock_result.scalar_one_or_none.return_value = None
        mock_result.all.return_value = []
        return mock_result

    session.execute.side_effect = mock_execute
    session.bind = MagicMock()
    session.bind.dialect.name = "postgresql"
    return session


@pytest.fixture(scope="function")
def live_client():
    """
    TestClient connecting to the isolated PostgreSQL test database.
    """
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="function")
def client(mock_db_session):
    """
    TestClient with get_db overridden to use our mocked database session.
    """
    def override_get_db():
        yield mock_db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
