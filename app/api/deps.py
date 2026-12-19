"""
API Dependencies and Helpers for Neon PostgreSQL & Cookie/Bearer JWT Authentication.
"""
from types import SimpleNamespace
from typing import Optional
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.core.config import settings
from app.core.security import decode_access_token
from app.db.postgres import PostgresDatabase
from app.services.auth_service import auth_service

security_scheme = HTTPBearer(auto_error=False)


def _extract_session_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials],
) -> Optional[str]:
    if credentials and credentials.credentials:
        return credentials.credentials
    cookie_token = request.cookies.get(settings.SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token
    return None


async def get_db(request: Request) -> PostgresDatabase:
    """Resolve the Neon PostgreSQL connection pool from FastAPI app state."""
    pool = getattr(request.app.state, "db_pool", None)
    if pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection pool is unavailable.",
        )
    return PostgresDatabase(pool)


DatabaseSession = Depends(get_db)


async def get_current_user(
    request: Request,
    db: PostgresDatabase = DatabaseSession,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> SimpleNamespace:
    """Verify session cookie or bearer JWT token, including session_version."""
    token = _extract_session_token(request, credentials)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session is invalid or has expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await auth_service.get_user_by_id(db, payload["sub"])
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User associated with this session no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_sv = payload.get("sv")
    if token_sv is None or int(token_sv) != int(getattr(user, "session_version", 1)):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session has been invalidated. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This user account is deactivated.",
        )

    return user


async def get_current_active_user(
    current_user: SimpleNamespace = Depends(get_current_user),
) -> SimpleNamespace:
    return current_user


async def get_optional_current_user(
    request: Request,
    db: PostgresDatabase = DatabaseSession,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> Optional[SimpleNamespace]:
    token = _extract_session_token(request, credentials)
    if not token:
        return None
    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        return None
    user = await auth_service.get_user_by_id(db, payload["sub"])
    if not user or not user.is_active:
        return None
    token_sv = payload.get("sv")
    if token_sv is None or int(token_sv) != int(getattr(user, "session_version", 1)):
        return None
    return user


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
