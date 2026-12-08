"""
API Dependencies and Helpers.

Provides reusable dependency injections for database sessions, JWT token
extraction, user authentication, and authorization guard checks.
"""
from typing import Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.user import User
from app.services.auth_service import auth_service

# Bearer token extractor scheme
security_scheme = HTTPBearer(auto_error=False)

# Reusable database session dependency
DatabaseSession = Depends(get_db)


def get_current_user(
    db: Session = DatabaseSession,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme)
) -> User:
    """
    Dependency verifying bearer JWT tokens and resolving the authenticated User model.
    Raises HTTP 401 Unauthorized if token is missing, invalid, or expired.
    """
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"}
        )

    token = credentials.credentials
    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials: token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"}
        )

    user_id = payload["sub"]
    user = auth_service.get_user_by_id(db, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User associated with this token no longer exists.",
            headers={"WWW-Authenticate": "Bearer"}
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Inactive user account."
        )

    return user


def get_current_active_user(
    current_user: User = Depends(get_current_user)
) -> User:
    """Convenience alias ensuring the resolved user is active."""
    return current_user


def get_optional_current_user(
    db: Session = DatabaseSession,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme)
) -> Optional[User]:
    """
    Optional user dependency. Returns authenticated User if valid Bearer token
    is supplied, otherwise returns None without throwing 401. Useful for endpoints
    that support both anonymous and authenticated usage.
    """
    if not credentials or not credentials.credentials:
        return None
    payload = decode_access_token(credentials.credentials)
    if not payload or "sub" not in payload:
        return None
    return auth_service.get_user_by_id(db, payload["sub"])


CurrentUser = Depends(get_current_user)
OptionalCurrentUser = Depends(get_optional_current_user)

__all__ = [
    "get_db",
    "DatabaseSession",
    "get_current_user",
    "get_current_active_user",
    "get_optional_current_user",
    "CurrentUser",
    "OptionalCurrentUser",
]
