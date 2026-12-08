"""
Authentication and User Service.

Handles business logic for user registration, credential verification,
session generation, and user lifecycle queries.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional, Tuple, Union
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password, create_access_token
from app.models.user import User
from app.schemas.user import UserCreate, UserLogin


class AuthService:
    """Service layer managing user accounts and authentication sessions."""

    @staticmethod
    def get_user_by_email(db: Session, email: str) -> Optional[User]:
        """Query a user by their lowercase email address."""
        normalized_email = email.strip().lower()
        statement = select(User).where(User.email == normalized_email)
        return db.execute(statement).scalar_one_or_none()

    @staticmethod
    def get_user_by_id(db: Session, user_id: Union[str, uuid.UUID]) -> Optional[User]:
        """Query a user by their unique primary key UUID."""
        if isinstance(user_id, str):
            try:
                user_id = uuid.UUID(user_id)
            except ValueError:
                return None
        statement = select(User).where(User.id == user_id)
        return db.execute(statement).scalar_one_or_none()

    @staticmethod
    def signup(db: Session, user_in: UserCreate) -> User:
        """
        Register a new user account.
        
        Validates email uniqueness, hashes the raw password using Bcrypt,
        and persists the user record in PostgreSQL.
        """
        normalized_email = user_in.email.strip().lower()
        existing = AuthService.get_user_by_email(db, normalized_email)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A user with this email address is already registered."
            )

        hashed_pwd = hash_password(user_in.password)
        db_user = User(
            email=normalized_email,
            hashed_password=hashed_pwd,
            full_name=user_in.full_name.strip() if user_in.full_name else None,
            is_active=True,
            is_admin=False
        )
        db.add(db_user)
        db.commit()
        db.refresh(db_user)
        return db_user

    @staticmethod
    def signin(db: Session, credentials: UserLogin) -> Tuple[str, User]:
        """
        Authenticate user credentials and issue a signed JWT access token.
        
        Updates last_login timestamp upon successful verification.
        """
        normalized_email = credentials.email.strip().lower()
        user = AuthService.get_user_by_email(db, normalized_email)
        
        if not user or not verify_password(credentials.password, user.hashed_password):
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

        # Update last login timestamp
        user.last_login = datetime.now(timezone.utc)
        db.commit()
        db.refresh(user)

        # Issue access token
        access_token = create_access_token(subject=str(user.id))
        return access_token, user


# Singleton instance for service injection
auth_service = AuthService()
