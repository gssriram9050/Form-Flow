"""
Form Model.

Top-level entity representing a dynamic data collection form container.
Tracks lifecycle state, metadata, and owner associations.
"""
import uuid
from typing import Optional, List, TYPE_CHECKING
from sqlalchemy import String, Text, Boolean, Integer, ForeignKey
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base_model import BaseUUIDModel

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.form_version import FormVersion


class Form(BaseUUIDModel):
    """
    Form container entity representing a portfolio item managed by an administrator.
    Maintains multiple snapshots through versioning.
    """
    __tablename__ = "forms"

    title: Mapped[str] = mapped_column(
        String(255),
        index=True,
        nullable=False,
        comment="Human-readable title of the form"
    )
    description: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        comment="Detailed overview or instructions for the form"
    )
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="ID of the user who owns/created this form"
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default="DRAFT",
        index=True,
        nullable=False,
        comment="Lifecycle status: DRAFT, PUBLISHED, or ARCHIVED"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        index=True,
        nullable=False,
        comment="Soft-deletion / activity flag"
    )
    retention_days: Mapped[Optional[int]] = mapped_column(
        Integer,
        default=90,
        server_default="90",
        nullable=True,
        comment="Number of days before responses are eligible for retention auto-archive"
    )

    @property
    def created_by(self) -> Optional[uuid.UUID]:
        """Specification alias for owner_id."""
        return self.owner_id

    @created_by.setter
    def created_by(self, value: Optional[uuid.UUID]) -> None:
        self.owner_id = value

    def __init__(self, **kwargs):
        if "created_by" in kwargs and "owner_id" not in kwargs:
            kwargs["owner_id"] = kwargs.pop("created_by")
        kwargs.setdefault("status", "draft")
        kwargs.setdefault("is_active", True)
        kwargs.setdefault("retention_days", 90)
        super().__init__(**kwargs)

    # Relationships
    owner: Mapped[Optional["User"]] = relationship(
        "User",
        back_populates="forms"
    )
    versions: Mapped[List["FormVersion"]] = relationship(
        "FormVersion",
        back_populates="form",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="FormVersion.version_number"
    )

    def __repr__(self) -> str:
        return f"<Form(title='{self.title}', status='{self.status}', id={self.id})>"
