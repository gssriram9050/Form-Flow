"""
Authentication and User Service (Cloudflare D1 async implementation).
"""
import uuid
from types import SimpleNamespace
from typing import Optional, Tuple, Union
from fastapi import HTTPException, status

from app.core.security import hash_password, verify_password, create_access_token
from app.db.d1 import D1Database, user_from_row, utcnow_iso
from app.schemas.user import UserCreate, UserLogin


class AuthService:
    """Service layer managing user accounts and authentication sessions."""

    @staticmethod
    async def get_user_by_email(db: D1Database, email: str) -> Optional[SimpleNamespace]:
        normalized_email = email.strip().lower()
        row = await db.fetch_one(
            "SELECT * FROM users WHERE email = ? LIMIT 1",
            normalized_email,
        )
        return user_from_row(row) if row else None

    @staticmethod
    async def get_user_by_id(db: D1Database, user_id: Union[str, uuid.UUID]) -> Optional[SimpleNamespace]:
        if isinstance(user_id, str):
            try:
                user_id = uuid.UUID(user_id)
            except ValueError:
                return None
        row = await db.fetch_one(
            "SELECT * FROM users WHERE id = ? LIMIT 1",
            str(user_id),
        )
        return user_from_row(row) if row else None

    @staticmethod
    async def signup(db: D1Database, user_in: UserCreate) -> SimpleNamespace:
        normalized_email = user_in.email.strip().lower()
        existing = await AuthService.get_user_by_email(db, normalized_email)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A user with this email address is already registered."
            )

        user_id = str(uuid.uuid4())
        now_iso = utcnow_iso()
        hashed_pwd = await hash_password(user_in.password)
        full_name = user_in.full_name.strip() if user_in.full_name else None

        await db.execute(
            """
            INSERT INTO users (id, email, hashed_password, full_name, is_active, is_admin, last_login, created_at, updated_at)
            VALUES (?, ?, ?, ?, 1, 0, NULL, ?, ?)
            """,
            user_id,
            normalized_email,
            hashed_pwd,
            full_name,
            now_iso,
            now_iso,
        )
        created = await AuthService.get_user_by_id(db, user_id)
        assert created is not None
        return created

    @staticmethod
    async def signin(db: D1Database, credentials: UserLogin) -> Tuple[str, SimpleNamespace]:
        normalized_email = credentials.email.strip().lower()
        user = await AuthService.get_user_by_email(db, normalized_email)

        if not user or not await verify_password(credentials.password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
                headers={"WWW-Authenticate": "Bearer"}
            )

        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User account is deactivated. Please contact support."
            )

        now_iso = utcnow_iso()
        await db.execute(
            "UPDATE users SET last_login = ?, updated_at = ? WHERE id = ?",
            now_iso,
            now_iso,
            str(user.id),
        )
        updated_user = await AuthService.get_user_by_id(db, user.id)
        access_token = create_access_token(subject=str(user.id))
        return access_token, (updated_user or user)


auth_service = AuthService()
