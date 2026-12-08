"""
Health & Diagnostics Service.

Encapsulates business logic for validating the health of the application
and performing active diagnostic checks on external dependencies like PostgreSQL.
"""
import time
from typing import Tuple
from sqlalchemy import text
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError
from app.core.config import settings
from app.schemas.health import DatabaseHealthResponse


class HealthService:
    """Service layer for health and connectivity operations."""

    @staticmethod
    def check_database_connectivity(db: Session) -> Tuple[bool, DatabaseHealthResponse]:
        """
        Executes a diagnostic ping query against PostgreSQL and calculates response latency.

        Args:
            db (Session): SQLAlchemy database session.

        Returns:
            Tuple[bool, DatabaseHealthResponse]: (is_healthy, response_model)
        """
        start_time = time.perf_counter()
        try:
            # Execute diagnostic ping query
            result = db.execute(text("SELECT 1")).scalar()
            if result != 1:
                raise ValueError("Unexpected query result during database ping check.")

            # Attempt to fetch server version details
            try:
                version_raw = db.execute(text("SELECT version();")).scalar()
                server_version = str(version_raw).split(",")[0] if version_raw else "Unknown"
            except Exception:
                server_version = "PostgreSQL (version query skipped)"

            latency = round((time.perf_counter() - start_time) * 1000, 2)

            response = DatabaseHealthResponse(
                status="connected",
                database_type=db.bind.dialect.name if db.bind else "unknown",
                database_name=settings.POSTGRES_DB,
                server_version=server_version,
                latency_ms=latency,
                details={
                    "host": settings.POSTGRES_SERVER,
                    "port": settings.POSTGRES_PORT,
                    "pool_size": settings.DB_POOL_SIZE,
                    "max_overflow": settings.DB_MAX_OVERFLOW,
                },
                error=None
            )
            return True, response

        except (SQLAlchemyError, Exception) as exc:
            latency = round((time.perf_counter() - start_time) * 1000, 2)
            response = DatabaseHealthResponse(
                status="disconnected",
                database_type="postgresql",
                database_name=settings.POSTGRES_DB,
                server_version=None,
                latency_ms=latency,
                details={
                    "host": settings.POSTGRES_SERVER,
                    "port": settings.POSTGRES_PORT,
                },
                error=str(exc)
            )
            return False, response
