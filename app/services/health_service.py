"""Health and Diagnostics Service (Cloudflare D1 async implementation)."""
import time
from typing import Tuple
from app.core.config import settings
from app.db.d1 import D1Database
from app.schemas.health import DatabaseHealthResponse


class HealthService:
    """Service layer for health and D1 connectivity checks."""

    @staticmethod
    async def check_database_connectivity(db: D1Database) -> Tuple[bool, DatabaseHealthResponse]:
        start_time = time.perf_counter()
        try:
            row = await db.fetch_one("SELECT 1 AS ok")
            if not row or row.get("ok") != 1:
                raise ValueError("Unexpected query result during D1 ping check.")

            try:
                ver_row = await db.fetch_one("SELECT sqlite_version() AS version")
                server_version = f"SQLite {ver_row.get('version')}" if ver_row and ver_row.get("version") else "Cloudflare D1 (SQLite)"
            except Exception:
                server_version = "Cloudflare D1 (SQLite)"

            latency = round((time.perf_counter() - start_time) * 1000, 2)
            return True, DatabaseHealthResponse(
                status="connected",
                database_type="d1-sqlite",
                database_name=settings.DATABASE_NAME,
                server_version=server_version,
                latency_ms=latency,
                details={"engine": "Cloudflare D1"},
                error=None,
            )
        except Exception:
            latency = round((time.perf_counter() - start_time) * 1000, 2)
            return False, DatabaseHealthResponse(
                status="disconnected",
                database_type="d1-sqlite",
                database_name=settings.DATABASE_NAME,
                server_version=None,
                latency_ms=latency,
                details={"engine": "Cloudflare D1"},
                error="Database connectivity check failed.",
            )
