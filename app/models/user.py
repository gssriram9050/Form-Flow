"""
User Model.

Represents form creators, administrators, and authenticated users in the system.
"""
from typing import Optional, List, TYPE_CHECKING
from datetime import datetime
from sqlalchemy import String, Boolean, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base_model import BaseUUIDModel

if TYPE_CHECKING:
    from app.models.form import Form
    from app.models.submission import Submission


class User(BaseUUIDModel):
    """
    User entity representing form owners, system administrators, and registered respondents.
    """
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False,
        comment="Unique user login email address"
    )
    hashed_password: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="Bcrypt-hashed account password"
    )
    full_name: Mapped[Optional[str]] = mapped_column(
        String(150),
        nullable=True,
        comment="Display name of the user"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False,
        comment="Whether the user account is active"
    )
    is_admin: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Whether the user holds administrative privileges"
    )
    last_login: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Timestamp of most recent successful sign-in"
    )

    @property
    def password_hash(self) -> str:
        """Alias for hashed_password to align with project specification naming."""
        return self.hashed_password

    @password_hash.setter
    def password_hash(self, value: str) -> None:
        self.hashed_password = value

    def __init__(self, **kwargs):
        if "password_hash" in kwargs and "hashed_password" not in kwargs:
            kwargs["hashed_password"] = kwargs.pop("password_hash")
        kwargs.setdefault("is_active", True)
        kwargs.setdefault("is_admin", False)
        super().__init__(**kwargs)

    # Relationships
    forms: Mapped[List["Form"]] = relationship(
        "Form",
        back_populates="owner",
        cascade="all, delete-orphan",
        passive_deletes=True
    )
    submissions: Mapped[List["Submission"]] = relationship(
        "Submission",
        back_populates="submitted_by"
    )

    def __repr__(self) -> str:
        return f"<User(email='{self.email}', id={self.id})>"
