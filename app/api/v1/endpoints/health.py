"""
Health and Diagnostic Endpoints.

Provides REST endpoints to verify FastAPI application status and live PostgreSQL connectivity.
"""
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, status, Response
from sqlalchemy.orm import Session
from app.core.config import settings
from app.db.session import get_db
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
def get_application_health() -> HealthResponse:
    """
    Performs a lightweight liveness check to confirm the API is running and accepting HTTP requests.
    """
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
    description="Pings the PostgreSQL database by executing a test query and reporting latency."
)
def verify_database_health(
    response: Response,
    db: Session = Depends(get_db)
) -> DatabaseHealthResponse:
    """
    Actively checks PostgreSQL connection through the SQLAlchemy session.
    
    Returns:
        - HTTP 200 OK: PostgreSQL connection succeeded.
        - HTTP 503 Service Unavailable: PostgreSQL connection failed or timed out.
    """
    is_healthy, db_status = HealthService.check_database_connectivity(db)
    if not is_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return db_status
