"""
Submission Model.

Represents a single respondent session and form completion record.
Tracks completion timestamps, analytics duration metadata, and response state.
"""
import uuid
import enum
from datetime import datetime, timezone
from typing import Optional, List, TYPE_CHECKING
from sqlalchemy import String, Text, Integer, Boolean, DateTime, ForeignKey, Index, text as sa_text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base_model import BaseUUIDModel

if TYPE_CHECKING:
    from app.models.form_version import FormVersion
    from app.models.user import User
    from app.models.response_value import ResponseValue


class SubmissionStatus(str, enum.Enum):
    """
    Lifecycle status of a respondent form submission.
    """
    IN_PROGRESS = "in_progress"
    INCOMPLETE = "incomplete"
    STARTED = "started"
    SUBMITTED = "submitted"
    ARCHIVED = "archived"
    FLAGGED = "flagged"


class Submission(BaseUUIDModel):
    """
    Submission entity representing an individual respondent instance of a form version.
    """
    __tablename__ = "submissions"

    form_version_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("form_versions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="Associated form version snapshot ID"
    )
    submitted_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="Authenticated user ID if respondent logged in; NULL for anonymous public responses"
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default=SubmissionStatus.SUBMITTED.value,
        index=True,
        nullable=False,
        comment="Submission state: in_progress, submitted, archived, flagged"
    )
    respondent_ip: Mapped[Optional[str]] = mapped_column(
        String(45),
        nullable=True,
        comment="Client IP address for fraud detection and rate limiting"
    )
    user_agent: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        comment="Respondent device / browser user-agent string"
    )
    started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=True,
        comment="Timestamp when respondent opened/began filling the form (used for completion time metrics)"
    )
    submitted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        index=True,
        nullable=True,
        comment="Timestamp when final submission was validated and saved (NULL while incomplete)"
    )
    completion_time_seconds: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        comment="Completion duration in seconds (computed from started_at to submitted_at)"
    )
    response_id: Mapped[Optional[str]] = mapped_column(
        String(50),
        unique=True,
        index=True,
        nullable=True,
        comment="Human-readable response ID (e.g. RESP-A82K91)"
    )
    is_archived: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=sa_text("false"),
        index=True,
        nullable=False,
        comment="Whether this response has been archived by retention policy"
    )
    archived_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="UTC timestamp when this response was archived"
    )

    def __init__(self, **kwargs):
        kwargs.setdefault("status", SubmissionStatus.SUBMITTED.value)
        kwargs.setdefault("is_archived", False)
        if "submitted_at" not in kwargs and kwargs.get("status") == SubmissionStatus.SUBMITTED.value:
            kwargs["submitted_at"] = datetime.now(timezone.utc)
        super().__init__(**kwargs)

    __table_args__ = (
        Index("ix_submissions_version_status", "form_version_id", "status"),
        Index("ix_submissions_version_date", "form_version_id", "submitted_at"),
    )

    # Relationships
    form_version: Mapped["FormVersion"] = relationship(
        "FormVersion",
        back_populates="submissions"
    )
    submitted_by: Mapped[Optional["User"]] = relationship(
        "User",
        back_populates="submissions"
    )
    response_values: Mapped[List["ResponseValue"]] = relationship(
        "ResponseValue",
        back_populates="submission",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"<Submission(id={self.id}, version={self.form_version_id}, status='{self.status}')>"
