"""
Developer Database Viewer Tests.

Verifies localhost security enforcement, schema introspection, table data reading,
and read-only SQL query validation.
"""
from fastapi.testclient import TestClient


def test_dev_overview_endpoint(client: TestClient):
    """Test /api/v1/dev/overview returns connected status and table listing."""
    response = client.get("/api/v1/dev/overview")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "connected"
    assert "tables" in data
    assert isinstance(data["tables"], list)


def test_dev_table_records_valid(client: TestClient):
    """Test /api/v1/dev/table/{table_name} for a valid table."""
    response = client.get("/api/v1/dev/table/forms")
    assert response.status_code == 200
    data = response.json()
    assert data["table_name"] == "forms"
    assert "columns" in data
    assert "rows" in data


def test_dev_table_records_invalid_table(client: TestClient):
    """Test /api/v1/dev/table/{table_name} with nonexistent table returns 404."""
    response = client.get("/api/v1/dev/table/nonexistent_table_xyz")
    assert response.status_code == 404


def test_dev_safe_query_select(client: TestClient):
    """Test /api/v1/dev/query with a valid read-only SELECT query."""
    response = client.post(
        "/api/v1/dev/query",
        json={"query": "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public';"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert "columns" in data


def test_dev_safe_query_rejects_delete(client: TestClient):
    """Test /api/v1/dev/query rejects destructive DELETE query with HTTP 400."""
    response = client.post(
        "/api/v1/dev/query",
        json={"query": "DELETE FROM users;"}
    )
    assert response.status_code == 400
    data = response.json()
    assert "Forbidden" in data["detail"]


def test_dev_safe_query_rejects_drop(client: TestClient):
    """Test /api/v1/dev/query rejects destructive DROP TABLE query with HTTP 400."""
    response = client.post(
        "/api/v1/dev/query",
        json={"query": "DROP TABLE forms;"}
    )
    assert response.status_code == 400
    data = response.json()
    assert "Forbidden" in data["detail"]
