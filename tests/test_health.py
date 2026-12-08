"""
Unit and Integration Tests for Application and Database Health Endpoints.
"""
from fastapi.testclient import TestClient
from unittest.mock import MagicMock
from app.db.session import get_db
from app.main import app
from app.core.config import Settings


def test_root_endpoint(client: TestClient):
    """Test the root welcome endpoint status code and response payload."""
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "online"
    assert "project" in data
    assert "version" in data
    assert "/docs" in data["documentation"]["swagger_ui"]
    assert "/api/v1/health" in data["health_checks"]["app_health"]


def test_app_health_endpoint(client: TestClient):
    """Test that the application health probe returns 200 OK and valid schema."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "app_name" in data
    assert "version" in data
    assert "timestamp" in data


def test_db_health_endpoint_healthy(client: TestClient):
    """Test that the database health check reports success when connected."""
    response = client.get("/api/v1/health/db")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "connected"
    assert data["latency_ms"] is not None
    assert data["latency_ms"] >= 0
    assert data["error"] is None


def test_db_health_endpoint_unhealthy():
    """Test that the database health check handles connectivity failures gracefully with 503."""
    mock_db = MagicMock()
    # Simulate database query failure
    mock_db.execute.side_effect = Exception("Simulated PostgreSQL connection timeout")

    def override_get_db_failing():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db_failing
    with TestClient(app) as local_client:
        response = local_client.get("/api/v1/health/db")
        assert response.status_code == 503
        data = response.json()
        assert data["status"] == "disconnected"
        assert "Simulated PostgreSQL connection timeout" in data["error"]
    app.dependency_overrides.clear()


def test_config_computed_uri():
    """Test that Settings correctly calculates the PostgreSQL connection string."""
    custom_settings = Settings(
        POSTGRES_SERVER="db.example.com",
        POSTGRES_PORT=5432,
        POSTGRES_USER="my_user",
        POSTGRES_PASSWORD="secret_password!@#",
        POSTGRES_DB="custom_db",
    )
    uri = custom_settings.SQLALCHEMY_DATABASE_URI
    assert uri.startswith("postgresql+psycopg2://")
    assert "my_user" in uri
    assert "secret_password%21%40%23" in uri  # URL-encoded special characters
    assert "db.example.com:5432/custom_db" in uri
