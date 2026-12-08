"""
Field Option Model.

Stores allowable choices for select-type fields (dropdown, multi_checkbox).
"""
import uuid
from typing import TYPE_CHECKING
from sqlalchemy import String, Boolean, Integer, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base_model import BaseUUIDModel

if TYPE_CHECKING:
    from app.models.field import Field


class FieldOption(BaseUUIDModel):
    """
    Field option choice entity for dropdown, single-select, and multi-checkbox fields.
    """
    __tablename__ = "field_options"

    field_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("fields.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="Associated parent field ID"
    )
    label: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="Human-readable option label displayed to respondent"
    )
    value: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        comment="Stored machine value submitted when this option is selected"
    )
    order_index: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
        comment="Display sequence order within the option list"
    )
    is_default: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
        comment="Whether this option is pre-selected by default"
    )

    @property
    def option_label(self) -> str:
        """Specification alias for label."""
        return self.label

    @option_label.setter
    def option_label(self, val: str) -> None:
        self.label = val

    @property
    def option_value(self) -> str:
        """Specification alias for value."""
        return self.value

    @option_value.setter
    def option_value(self, val: str) -> None:
        self.value = val

    @property
    def display_order(self) -> int:
        """Specification alias for order_index."""
        return self.order_index

    @display_order.setter
    def display_order(self, val: int) -> None:
        self.order_index = val

    def __init__(self, **kwargs):
        if "option_label" in kwargs and "label" not in kwargs:
            kwargs["label"] = kwargs.pop("option_label")
        if "option_value" in kwargs and "value" not in kwargs:
            kwargs["value"] = kwargs.pop("option_value")
        if "display_order" in kwargs and "order_index" not in kwargs:
            kwargs["order_index"] = kwargs.pop("display_order")
        if "Field_id" in kwargs and "field_id" not in kwargs:
            kwargs["field_id"] = kwargs.pop("Field_id")
        kwargs.setdefault("order_index", 0)
        kwargs.setdefault("is_default", False)
        super().__init__(**kwargs)

    __table_args__ = (
        UniqueConstraint("field_id", "value", name="uq_field_option_value"),
        Index("ix_field_options_field_order", "field_id", "order_index"),
    )

    # Relationships
    field: Mapped["Field"] = relationship(
        "Field",
        back_populates="options"
    )

    def __repr__(self) -> str:
        return f"<FieldOption(label='{self.label}', value='{self.value}', field_id={self.field_id})>"
