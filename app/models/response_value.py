"""
Response Value Model.

Stores polymorphic response data for each field submitted by a respondent.
Supports text, numbers, dates, and PostgreSQL JSONB for multi-select arrays or file metadata.
"""
import uuid
from decimal import Decimal
from typing import Optional, Any, TYPE_CHECKING
from sqlalchemy import Text, Numeric, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID as PG_UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base_model import BaseUUIDModel

if TYPE_CHECKING:
    from app.models.submission import Submission
    from app.models.field import Field


class ResponseValue(BaseUUIDModel):
    """
    Granular field-level response entity belonging to a submission.
    Normalized structure separating textual, numeric, and complex JSON responses.
    """
    __tablename__ = "response_values"

    submission_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("submissions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="Parent submission ID"
    )
    field_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("fields.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="Field definition ID answering this question"
    )
    value_text: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        comment="Textual answer (text, textarea, email, single dropdown, date string)"
    )
    value_number: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(18, 4),
        index=True,
        nullable=True,
        comment="Numeric answer (integer, decimal, rating, score for aggregation)"
    )
    value_json: Mapped[Optional[Any]] = mapped_column(
        JSONB,
        nullable=True,
        comment="Structured response (multi-checkbox arrays, file upload metadata with signed URL)"
    )

    @property
    def value(self) -> Optional[str]:
        """Specification unified string getter for response value."""
        if self.value_text is not None:
            return self.value_text
        if self.value_number is not None:
            return str(self.value_number)
        if self.value_json is not None:
            import json
            return json.dumps(self.value_json)
        return None

    __table_args__ = (
        UniqueConstraint("submission_id", "field_id", name="uq_submission_field_response"),
        Index("ix_response_values_submission_field", "submission_id", "field_id"),
    )

    # Relationships
    submission: Mapped["Submission"] = relationship(
        "Submission",
        back_populates="response_values"
    )
    field: Mapped["Field"] = relationship(
        "Field",
        back_populates="response_values"
    )

    def __repr__(self) -> str:
        return f"<ResponseValue(submission={self.submission_id}, field={self.field_id})>"
