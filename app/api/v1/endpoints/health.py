"""
Health and Diagnostic Endpoints.
"""
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, status, Response
from app.core.config import settings
from app.api.deps import get_db
from app.db.postgres import PostgresDatabase
from app.schemas.health import HealthResponse, DatabaseHealthResponse
from app.services.health_service import HealthService

router = APIRouter()


@router.get(
    "/health",
    response_model=HealthResponse,
    status_code=status.HTTP_200_OK,
    summary="Application Health Probe",
    description="Returns basic application status, environment, and current server time."
)
async def get_application_health() -> HealthResponse:
    return HealthResponse(
        status="healthy",
        app_name=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.APP_ENV,
        timestamp=datetime.now(timezone.utc)
    )


@router.get(
    "/health/db",
    response_model=DatabaseHealthResponse,
    summary="Database Connectivity Verification",
    description="Pings the Neon PostgreSQL database by executing a test query and reporting latency."
)
async def verify_database_health(
    response: Response,
    db: PostgresDatabase = Depends(get_db)
) -> DatabaseHealthResponse:
    is_healthy, db_status = await HealthService.check_database_connectivity(db)
    if not is_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return db_status
