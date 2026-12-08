"""
Form Version Model.

Represents an immutable or draft schema snapshot of a form.
Guarantees historical submission consistency and provides unique shareable slugs.
"""
import uuid
from datetime import datetime
from typing import Optional, List, TYPE_CHECKING
from sqlalchemy import String, Text, Boolean, Integer, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base_model import BaseUUIDModel

if TYPE_CHECKING:
    from app.models.form import Form
    from app.models.field import Field
    from app.models.conditional_rule import ConditionalRule
    from app.models.submission import Submission


def generate_shareable_slug() -> str:
    """Generate a clean URL-safe random slug for public form sharing."""
    return uuid.uuid4().hex[:12]


class FormVersion(BaseUUIDModel):
    """
    Immutable versioned snapshot of a form schema and rule graph.
    Submissions are tied to the specific version active at the time of submission.
    """
    __tablename__ = "form_versions"

    form_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("forms.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="Parent form container ID"
    )
    version_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        comment="Sequential version index (1, 2, 3...)"
    )
    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="Snapshot of form title at this version"
    )
    description: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        comment="Snapshot of form description at this version"
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default="DRAFT",
        nullable=False,
        comment="Version status: DRAFT, PUBLISHED, or ARCHIVED"
    )
    shareable_slug: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        index=True,
        nullable=False,
        default=generate_shareable_slug,
        comment="Unique public access link identifier"
    )
    is_published: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        index=True,
        nullable=False,
        comment="Whether this version is published and accepting submissions"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        index=True,
        nullable=False,
        comment="Whether this version is the active form snapshot"
    )
    published_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Timestamp when this version was published"
    )

    def __init__(self, **kwargs):
        if "is_active" in kwargs and "is_published" not in kwargs:
            kwargs["is_published"] = kwargs["is_active"]
        elif "is_published" in kwargs and "is_active" not in kwargs:
            kwargs["is_active"] = kwargs["is_published"]
        kwargs.setdefault("is_active", False)
        kwargs.setdefault("is_published", False)
        if "shareable_slug" not in kwargs or kwargs["shareable_slug"] is None:
            kwargs["shareable_slug"] = generate_shareable_slug()
        super().__init__(**kwargs)

    __table_args__ = (
        UniqueConstraint("form_id", "version_number", name="uq_form_version_number"),
    )

    # Relationships
    form: Mapped["Form"] = relationship(
        "Form",
        back_populates="versions"
    )
    fields: Mapped[List["Field"]] = relationship(
        "Field",
        back_populates="form_version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Field.order_index"
    )
    conditional_rules: Mapped[List["ConditionalRule"]] = relationship(
        "ConditionalRule",
        back_populates="form_version",
        cascade="all, delete-orphan",
        passive_deletes=True
    )
    submissions: Mapped[List["Submission"]] = relationship(
        "Submission",
        back_populates="form_version",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"<FormVersion(form_id={self.form_id}, v={self.version_number}, slug='{self.shareable_slug}')>"
