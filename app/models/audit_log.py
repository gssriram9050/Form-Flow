"""
Audit Log Model.

Tracks administrative data lifecycle actions such as bulk response deletion
and automated retention archival for compliance and traceability.
"""
import uuid
from typing import Optional, List, TYPE_CHECKING
from sqlalchemy import String, Text, ForeignKey
from sqlalchemy.dialects.postgresql import UUID as PG_UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base_model import BaseUUIDModel

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.form import Form


class AuditLog(BaseUUIDModel):
    """
    Immutable audit log entry for administrative response management actions.
    """
    __tablename__ = "audit_logs"

    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="Authenticated user ID performing the action"
    )
    form_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("forms.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="Associated form ID if applicable"
    )
    action: Mapped[str] = mapped_column(
        String(100),
        index=True,
        nullable=False,
        comment="Action identifier (e.g. BULK_DELETE_RESPONSES, AUTO_ARCHIVE_RETENTION)"
    )
    target_ids: Mapped[List[str]] = mapped_column(
        JSONB,
        default=list,
        nullable=False,
        comment="List of affected record UUIDs"
    )
    details: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        comment="Human-readable summary of the audited operation"
    )

    # Relationships
    user: Mapped[Optional["User"]] = relationship("User")
    form: Mapped[Optional["Form"]] = relationship("Form")

    def __repr__(self) -> str:
        return f"<AuditLog(action='{self.action}', form_id={self.form_id}, id={self.id})>"
