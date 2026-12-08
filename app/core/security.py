"""
Security and Cryptography Utilities.

Provides password hashing via Bcrypt and JSON Web Token (JWT) encode/decode
routines for stateless authentication sessions.
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Union
import bcrypt
import jwt
from app.core.config import settings


def hash_password(password: str) -> str:
    """
    Generate a secure bcrypt hash for a plain-text password.
    
    Args:
        password: Raw user password string.
        
    Returns:
        Salted and hashed password string.
    """
    # Bcrypt requires bytes; encode UTF-8
    pwd_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(pwd_bytes, salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verify whether a plain-text password matches an existing bcrypt hash.
    
    Args:
        plain_password: User-entered raw password.
        hashed_password: Stored bcrypt hash from the database.
        
    Returns:
        True if matching, False otherwise.
    """
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8")
        )
    except Exception:
        return False


def create_access_token(
    subject: Union[str, Any],
    expires_delta: Optional[timedelta] = None
) -> str:
    """
    Generate a signed JWT access token for an authenticated user subject.
    
    Args:
        subject: Unique identifier of the authenticated user (e.g. UUID string).
        expires_delta: Optional custom duration before token expires.
        
    Returns:
        Signed JWT string.
    """
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        
    payload: Dict[str, Any] = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "type": "access_token"
    }
    
    encoded_jwt = jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM
    )
    return encoded_jwt


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    """
    Decode and validate a signed JWT access token.
    
    Args:
        token: Raw JWT bearer string.
        
    Returns:
        Decoded payload dictionary if valid; None if expired or malformed.
    """
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM]
        )
        return payload
    except jwt.PyJWTError:
        return None


def create_file_download_token(file_id: Union[str, Any], expires_minutes: int = 10) -> str:
    """
    Generate a short-lived signed JWT token for secure temporary file downloads.
    
    Args:
        file_id: UUID or identifier of the uploaded file.
        expires_minutes: Token validity duration (default 10 minutes per spec).
        
    Returns:
        Signed JWT string.
    """
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=expires_minutes)
    payload: Dict[str, Any] = {
        "sub": "file_download",
        "file_id": str(file_id),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "type": "file_download_token"
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_file_download_token(token: str) -> Optional[Dict[str, Any]]:
    """
    Decode and validate a temporary file download token.
    
    Args:
        token: Signed download token.
        
    Returns:
        Decoded payload containing 'file_id' if valid and unexpired; None otherwise.
    """
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") == "file_download_token" and "file_id" in payload:
            return payload
        return None
    except jwt.PyJWTError:
        return None
