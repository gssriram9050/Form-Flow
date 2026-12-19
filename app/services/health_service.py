"""Health and Diagnostics Service (Neon PostgreSQL async implementation)."""
import time
from typing import Tuple
from app.core.config import settings
from app.db.postgres import PostgresDatabase
from app.schemas.health import DatabaseHealthResponse


class HealthService:
    """Service layer for health and PostgreSQL connectivity checks."""

    @staticmethod
    async def check_database_connectivity(db: PostgresDatabase) -> Tuple[bool, DatabaseHealthResponse]:
        start_time = time.perf_counter()
        try:
            row = await db.fetch_one("SELECT 1 AS ok")
            if not row or row.get("ok") != 1:
                raise ValueError("Unexpected query result during PostgreSQL ping check.")

            try:
                ver_row = await db.fetch_one("SELECT version() AS version")
                raw_ver = ver_row.get("version") if ver_row else None
                server_version = str(raw_ver).split(",")[0] if raw_ver else "Neon PostgreSQL"
            except Exception:
                server_version = "Neon PostgreSQL"

            latency = round((time.perf_counter() - start_time) * 1000, 2)
            return True, DatabaseHealthResponse(
                status="connected",
                database_type="postgresql",
                database_name=settings.DATABASE_NAME,
                server_version=server_version,
                latency_ms=latency,
                details={"engine": "Neon PostgreSQL"},
                error=None,
            )
        except Exception:
            latency = round((time.perf_counter() - start_time) * 1000, 2)
            return False, DatabaseHealthResponse(
                status="disconnected",
                database_type="postgresql",
                database_name=settings.DATABASE_NAME,
                server_version=None,
                latency_ms=latency,
                details={"engine": "Neon PostgreSQL"},
                error="Database connectivity check failed.",
            )
