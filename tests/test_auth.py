"""
User Authentication Integration Tests.

Validates signup, signin, JWT issuance, profile retrieval, and security protections.
"""
import uuid
from fastapi.testclient import TestClient


def test_auth_signup_successful(live_client: TestClient):
    """Test user registration with valid details."""
    unique_email = f"user_{uuid.uuid4().hex[:8]}@example.com"
    payload = {
        "email": unique_email,
        "password": "SecurePassword123!",
        "full_name": "Test Engineer"
    }
    response = live_client.post("/api/v1/auth/signup", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == unique_email
    assert data["full_name"] == "Test Engineer"
    assert data["is_active"] is True
    assert "password" not in data
    assert "hashed_password" not in data
    assert "id" in data


def test_auth_signup_duplicate_email_rejected(live_client: TestClient):
    """Test registering an existing email returns HTTP 400."""
    email = f"dup_{uuid.uuid4().hex[:8]}@example.com"
    payload = {
        "email": email,
        "password": "Password123!",
        "full_name": "Duplicate User"
    }
    # First registration
    res1 = live_client.post("/api/v1/auth/signup", json=payload)
    assert res1.status_code == 201

    # Second registration with identical email
    res2 = live_client.post("/api/v1/auth/signup", json=payload)
    assert res2.status_code == 400
    assert "already registered" in res2.json()["detail"]


def test_auth_signin_successful_and_get_me(live_client: TestClient):
    """Test signin returns valid token and /auth/me returns current user."""
    email = f"signin_{uuid.uuid4().hex[:8]}@example.com"
    password = "MyComplexPassword99!"
    # Register
    signup_res = live_client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": password, "full_name": "Login Test"}
    )
    assert signup_res.status_code == 201

    # Signin
    signin_res = live_client.post(
        "/api/v1/auth/signin",
        json={"email": email, "password": password}
    )
    assert signin_res.status_code == 200
    token_data = signin_res.json()
    assert "access_token" in token_data
    assert token_data["token_type"] == "bearer"
    assert token_data["user"]["email"] == email

    # Profile verification via /auth/me
    token = token_data["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    me_res = live_client.get("/api/v1/auth/me", headers=headers)
    assert me_res.status_code == 200
    me_data = me_res.json()
    assert me_data["email"] == email
    assert me_data["full_name"] == "Login Test"


def test_auth_signin_wrong_password_rejected(live_client: TestClient):
    """Test signin with wrong password returns HTTP 401."""
    email = f"wrong_{uuid.uuid4().hex[:8]}@example.com"
    live_client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": "CorrectPassword123!"}
    )

    res = live_client.post(
        "/api/v1/auth/signin",
        json={"email": email, "password": "WrongPassword456!"}
    )
    assert res.status_code == 401
    assert "Invalid email or password" in res.json()["detail"]


def test_auth_me_unauthorized_without_token(live_client: TestClient):
    """Test /auth/me without token returns HTTP 401."""
    res = live_client.get("/api/v1/auth/me")
    assert res.status_code == 401
