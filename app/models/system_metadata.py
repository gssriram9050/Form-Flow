"""
System Metadata Model.

Initial concrete model for the Dynamic Workflow Automation System.
Stores system configuration, state variables, and workflow engine metadata.
Inherits auto-managed integer PK and audit timestamps from TimeStampedModel.
"""
from typing import Optional
from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base_model import TimeStampedModel


class SystemMetadata(TimeStampedModel):
    """
    Concrete entity storing key-value system configuration and workflow metadata.
    """
    __tablename__ = "system_metadata"

    key: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        index=True,
        nullable=False,
        comment="Unique identifier for configuration or metadata entry"
    )
    value: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="Configuration value or serialized payload"
    )
    description: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        comment="Human-readable description of metadata purpose"
    )

    def __repr__(self) -> str:
        return f"<SystemMetadata(key='{self.key}', id={self.id})>"
