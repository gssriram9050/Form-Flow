"""
User Pydantic Schemas.

Defines request/response data contracts for user registration, authentication,
profile retrieval, and administrative updates.
"""
import uuid
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, EmailStr, Field, ConfigDict


class UserBase(BaseModel):
    """Base user attributes shared across requests and responses."""
    email: EmailStr = Field(..., description="Unique email address for user login")
    full_name: Optional[str] = Field(None, max_length=150, description="Full name or display name")


class UserCreate(UserBase):
    """Schema for new user registration (Sign Up)."""
    password: str = Field(
        ...,
        min_length=6,
        max_length=100,
        description="Plain text password (minimum 6 characters)"
    )


class UserLogin(BaseModel):
    """Schema for user credentials authentication (Sign In)."""
    email: EmailStr = Field(..., description="Registered account email")
    password: str = Field(..., description="Account password")


class UserUpdate(BaseModel):
    """Schema for user profile modifications."""
    full_name: Optional[str] = Field(None, max_length=150)
    password: Optional[str] = Field(None, min_length=6, max_length=100)
    is_active: Optional[bool] = None


class UserResponse(UserBase):
    """Schema for serialized user data returned to clients."""
    id: uuid.UUID
    avatar_url: Optional[str] = None
    auth_provider: str = "email"
    email_verified: bool = True
    is_active: bool
    is_admin: bool
    last_login: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
