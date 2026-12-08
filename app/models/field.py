"""
Field Model.

Defines question types, labels, order, and server-side validation rules
using PostgreSQL JSONB within a form version.
"""
import uuid
import enum
from typing import Optional, List, Dict, Any, TYPE_CHECKING
from sqlalchemy import String, Text, Boolean, Integer, ForeignKey, UniqueConstraint, Index, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base_model import BaseUUIDModel

if TYPE_CHECKING:
    from app.models.form_version import FormVersion
    from app.models.field_option import FieldOption
    from app.models.conditional_rule import ConditionalRule
    from app.models.response_value import ResponseValue


class FieldType(str, enum.Enum):
    """
    Standard field types supported by the Dynamic Form Schema Engine.
    """
    TEXT = "text"
    NUMBER = "number"
    EMAIL = "email"
    DROPDOWN = "dropdown"
    MULTI_CHECKBOX = "multi_checkbox"
    DATE = "date"
    FILE_UPLOAD = "file_upload"
    RATING = "rating"


class Field(BaseUUIDModel):
    """
    Field entity representing a structured question in a form schema snapshot.
    Stores per-field validation constraints inside PostgreSQL JSONB.
    """
    __tablename__ = "fields"

    form_version_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("form_versions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="Associated form version ID"
    )
    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="Programmatic field identifier / key in JSON payloads (e.g. 'applicant_age')"
    )
    label: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="Question prompt displayed to the respondent"
    )
    field_type: Mapped[str] = mapped_column(
        String(50),
        index=True,
        nullable=False,
        comment="Field type: text, number, email, dropdown, multi_checkbox, date, file_upload, rating"
    )
    placeholder: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        comment="Input placeholder text"
    )
    help_text: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        comment="Sub-label instructions or field guidance"
    )
    is_required: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Whether completing this field is mandatory"
    )
    is_hidden: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Default visibility state before conditional logic evaluation"
    )
    order_index: Mapped[int] = mapped_column(
        Integer,
        default=0,
        index=True,
        nullable=False,
        comment="Display position within the form"
    )
    validation_config: Mapped[Dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
        comment="PostgreSQL JSONB validation constraints (min/max length, ranges, mime types)"
    )

    @property
    def display_order(self) -> int:
        """Specification alias for order_index."""
        return self.order_index

    @display_order.setter
    def display_order(self, value: int) -> None:
        self.order_index = value

    def __init__(self, **kwargs):
        if "display_order" in kwargs and "order_index" not in kwargs:
            kwargs["order_index"] = kwargs.pop("display_order")
        kwargs.setdefault("is_required", False)
        kwargs.setdefault("is_hidden", False)
        kwargs.setdefault("order_index", 0)
        kwargs.setdefault("validation_config", {})
        super().__init__(**kwargs)

    __table_args__ = (
        UniqueConstraint("form_version_id", "name", name="uq_form_version_field_name"),
        Index("ix_fields_form_version_order", "form_version_id", "order_index"),
    )

    # Relationships
    form_version: Mapped["FormVersion"] = relationship(
        "FormVersion",
        back_populates="fields"
    )
    options: Mapped[List["FieldOption"]] = relationship(
        "FieldOption",
        back_populates="field",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="FieldOption.order_index"
    )
    response_values: Mapped[List["ResponseValue"]] = relationship(
        "ResponseValue",
        back_populates="field",
        cascade="all, delete-orphan",
        passive_deletes=True
    )
    trigger_rules: Mapped[List["ConditionalRule"]] = relationship(
        "ConditionalRule",
        foreign_keys="ConditionalRule.trigger_field_id",
        back_populates="trigger_field",
        cascade="all, delete-orphan",
        passive_deletes=True
    )
    target_rules: Mapped[List["ConditionalRule"]] = relationship(
        "ConditionalRule",
        foreign_keys="ConditionalRule.target_field_id",
        back_populates="target_field",
        cascade="all, delete-orphan",
        passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"<Field(name='{self.name}', type='{self.field_type}', id={self.id})>"
