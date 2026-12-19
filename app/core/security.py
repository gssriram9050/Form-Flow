"""
Security and Cryptography Utilities.

Provides password hashing via WebCrypto/stdlib PBKDF2-SHA256 (100,000 iterations),
OTP SHA-256 hashing, PKCE S256 generation, and signed JWT session/reset tokens.
"""
import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple, Union
import jwt
from fastapi import Response
from app.core.config import settings

PBKDF2_ITERATIONS = 100000


async def _derive_pbkdf2_sha256(password_bytes: bytes, salt: bytes, iterations: int) -> bytes:
    """Derive 32-byte PBKDF2-HMAC-SHA256 using native WebCrypto in Pyodide or hashlib in CPython."""
    try:
        import js
        from pyodide.ffi import to_js

        subtle = getattr(getattr(js, "crypto", None), "subtle", None)
        if subtle is not None:
            pw_arr = js.Uint8Array.new(to_js(list(password_bytes)))
            salt_arr = js.Uint8Array.new(to_js(list(salt)))
            key = await subtle.importKey(
                "raw",
                pw_arr,
                to_js({"name": "PBKDF2"}, dict_converter=js.Object.fromEntries),
                False,
                to_js(["deriveBits"]),
            )
            bits = await subtle.deriveBits(
                to_js(
                    {"name": "PBKDF2", "salt": salt_arr, "iterations": iterations, "hash": "SHA-256"},
                    dict_converter=js.Object.fromEntries,
                ),
                key,
                256,
            )
            return bytes(js.Uint8Array.new(bits).to_py())
    except ImportError:
        pass

    return hashlib.pbkdf2_hmac("sha256", password_bytes, salt, iterations)


async def hash_password(password: str) -> str:
    """Generate a salted PBKDF2-SHA256 hash for a plain-text password (100,000 iterations)."""
    salt = os.urandom(16)
    dk = await _derive_pbkdf2_sha256(password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


async def verify_password(plain_password: str, hashed_password: Optional[str]) -> bool:
    """Verify whether a plain-text password matches a stored PBKDF2-SHA256 hash."""
    if not plain_password or not hashed_password:
        return False
    try:
        parts = hashed_password.split("$")
        if len(parts) != 4 or parts[0] != "pbkdf2_sha256":
            return False
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected_hex = parts[3]
        dk = await _derive_pbkdf2_sha256(plain_password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def validate_password_strength(password: str) -> Optional[str]:
    """Enforce minimum 8 characters with uppercase, lowercase, and digit."""
    if not password or len(password) < 8:
        return "Password must be at least 8 characters long."
    if len(password) > 100:
        return "Password must be 100 characters or fewer."
    if not any(c.isupper() for c in password):
        return "Password must include at least one uppercase letter."
    if not any(c.islower() for c in password):
        return "Password must include at least one lowercase letter."
    if not any(c.isdigit() for c in password):
        return "Password must include at least one number."
    return None


def hash_sha256_hex(value: str) -> str:
    """Compute SHA-256 hex digest (used for storing OTP hashes)."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def constant_time_compare(a: Optional[str], b: Optional[str]) -> bool:
    """Constant-time string comparison."""
    if a is None or b is None:
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def generate_otp_code() -> str:
    """Generate a cryptographically random 6-digit numeric verification code."""
    return f"{secrets.randbelow(1000000):06d}"


def generate_pkce_pair() -> Tuple[str, str]:
    """Generate (code_verifier, S256 code_challenge) for OAuth PKCE."""
    code_verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return code_verifier, code_challenge


def create_access_token(
    subject: Union[str, Any],
    expires_delta: Optional[timedelta] = None,
    session_version: int = 1,
) -> str:
    """Generate a signed JWT access token bound to the user's current session_version."""
    now = datetime.now(timezone.utc)
    expire = now + expires_delta if expires_delta else now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload: Dict[str, Any] = {
        "sub": str(subject),
        "sv": int(session_version),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "type": "access_token",
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    """Decode and validate a signed JWT access token (enforces type == 'access_token')."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") != "access_token" or "sub" not in payload:
            return None
        return payload
    except jwt.PyJWTError:
        return None


def create_reset_token(
    email: str,
    otp_id: str,
    session_version: int = 1,
    expires_minutes: int = 10,
) -> str:
    """Generate a short-lived single-use reset token after OTP verification."""
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=expires_minutes)
    payload: Dict[str, Any] = {
        "sub": email.strip().lower(),
        "otp_id": str(otp_id),
        "sv": int(session_version),
        "jti": secrets.token_urlsafe(12),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "type": "password_reset",
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_reset_token(token: str) -> Optional[Dict[str, Any]]:
    """Decode and validate a short-lived password reset token."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") == "password_reset" and payload.get("sub") and payload.get("otp_id"):
            return payload
        return None
    except jwt.PyJWTError:
        return None


def create_oauth_state_token(state: str, code_verifier: str, expires_minutes: int = 10) -> str:
    """Sign OAuth state + PKCE code_verifier into an HttpOnly cookie token."""
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=expires_minutes)
    payload: Dict[str, Any] = {
        "state": state,
        "code_verifier": code_verifier,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "type": "oauth_pkce_state",
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_oauth_state_token(token: str) -> Optional[Dict[str, Any]]:
    """Decode and validate the OAuth state + PKCE cookie token."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if (
            payload.get("type") == "oauth_pkce_state"
            and payload.get("state")
            and payload.get("code_verifier")
        ):
            return payload
        return None
    except jwt.PyJWTError:
        return None


def set_session_cookie(response: Response, token: str) -> None:
    """Attach HttpOnly, Secure, SameSite cookie for the authenticated session."""
    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    """Clear the session cookie."""
    response.delete_cookie(
        key=settings.SESSION_COOKIE_NAME,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        path="/",
    )


def set_oauth_cookie(response: Response, token: str) -> None:
    """Attach short-lived HttpOnly, SameSite=Lax OAuth state/PKCE cookie."""
    response.set_cookie(
        key=settings.OAUTH_COOKIE_NAME,
        value=token,
        max_age=600,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        path="/",
    )


def clear_oauth_cookie(response: Response) -> None:
    """Clear the temporary OAuth state/PKCE cookie."""
    response.delete_cookie(
        key=settings.OAUTH_COOKIE_NAME,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        path="/",
    )


def create_file_download_token(file_id: Union[str, Any], expires_minutes: int = 10) -> str:
    """Generate a short-lived signed JWT token for secure temporary file downloads."""
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=expires_minutes)
    payload: Dict[str, Any] = {
        "sub": "file_download",
        "file_id": str(file_id),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "type": "file_download_token",
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_file_download_token(token: str) -> Optional[Dict[str, Any]]:
    """Decode and validate a temporary file download token."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") == "file_download_token" and "file_id" in payload:
            return payload
        return None
    except jwt.PyJWTError:
        return None
