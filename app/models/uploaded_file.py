"""
Uploaded File Model.

Represents an uploaded document or attachment (PDF, DOC, DOCX, JPG, PNG)
submitted by respondents or form builders. Stores file metadata, original
and unique stored filenames, file size, and upload timestamp.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, Integer, DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base_model import BaseUUIDModel


class UploadedFile(BaseUUIDModel):
    """
    Uploaded file metadata record.
    """
    __tablename__ = "uploaded_files"

    original_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="Original client-side filename"
    )
    stored_name: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False,
        comment="Unique obfuscated disk filename (e.g. a82k91_resume.pdf)"
    )
    file_path: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        comment="Relative local storage path (e.g. uploads/a82k91_resume.pdf)"
    )
    file_size: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        comment="File size in bytes (max 5MB = 5242880 bytes)"
    )
    mime_type: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
        comment="MIME content type (e.g. application/pdf, image/png)"
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
        nullable=False,
        comment="UTC timestamp when file was uploaded"
    )
    uploaded_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Uploader user ID if authenticated"
    )
    form_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("forms.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Associated form ID"
    )
    submission_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("submissions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Associated submission ID once form is submitted"
    )

    def __repr__(self) -> str:
        return f"<UploadedFile(id={self.id}, stored_name='{self.stored_name}', size={self.file_size})>"
