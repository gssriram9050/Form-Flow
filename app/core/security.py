"""
Security and Cryptography Utilities.

Provides password hashing via stdlib PBKDF2-SHA256 and JSON Web Token (JWT)
encode/decode routines for stateless authentication sessions.
"""
import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Union
import jwt
from app.core.config import settings

PBKDF2_ITERATIONS = 15000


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
    """
    Generate a salted PBKDF2-SHA256 hash for a plain-text password.
    """
    salt = os.urandom(16)
    dk = await _derive_pbkdf2_sha256(password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


async def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verify whether a plain-text password matches a stored PBKDF2-SHA256 hash.
    """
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


def create_access_token(
    subject: Union[str, Any],
    expires_delta: Optional[timedelta] = None
) -> str:
    """
    Generate a signed JWT access token for an authenticated user subject.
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
    """
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") == "file_download_token" and "file_id" in payload:
            return payload
        return None
    except jwt.PyJWTError:
        return None
