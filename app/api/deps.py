"""
API Dependencies and Helpers for Cloudflare D1 & JWT Authentication.
"""
from types import SimpleNamespace
from typing import Optional
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.core.security import decode_access_token
from app.db.d1 import D1Database
from app.services.auth_service import auth_service

security_scheme = HTTPBearer(auto_error=False)


async def get_db(request: Request) -> D1Database:
    """Resolve the Cloudflare D1 database binding from the current request scope."""
    env = request.scope.get("env")
    if env is None or getattr(env, "DB", None) is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="D1 database binding 'DB' is unavailable."
        )
    return D1Database(env.DB)


DatabaseSession = Depends(get_db)


async def get_current_user(
    db: D1Database = DatabaseSession,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme)
) -> SimpleNamespace:
    """Verify bearer JWT token and resolve the authenticated user."""
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"}
        )

    payload = decode_access_token(credentials.credentials)
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials: token is invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"}
        )

    user = await auth_service.get_user_by_id(db, payload["sub"])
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


async def get_current_active_user(
    current_user: SimpleNamespace = Depends(get_current_user)
) -> SimpleNamespace:
    return current_user


async def get_optional_current_user(
    db: D1Database = DatabaseSession,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme)
) -> Optional[SimpleNamespace]:
    if not credentials or not credentials.credentials:
        return None
    payload = decode_access_token(credentials.credentials)
    if not payload or "sub" not in payload:
        return None
    return await auth_service.get_user_by_id(db, payload["sub"])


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
