"""
Conditional Rule Model.

Defines dynamic dependency rules: evaluates a trigger field's value against an operator
and applies an action (show, hide, require) to a target field.
"""
import uuid
import enum
from typing import Optional, TYPE_CHECKING
from sqlalchemy import String, Text, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base_model import BaseUUIDModel

if TYPE_CHECKING:
    from app.models.form_version import FormVersion
    from app.models.field import Field


class ConditionOperator(str, enum.Enum):
    """
    Comparison operators supported by the conditional logic evaluator.
    """
    EQUALS = "equals"
    NOT_EQUALS = "not_equals"
    CONTAINS = "contains"
    GREATER_THAN = "greater_than"
    LESS_THAN = "less_than"
    IS_EMPTY = "is_empty"
    IS_NOT_EMPTY = "is_not_empty"


class RuleAction(str, enum.Enum):
    """
    Action applied to the target field when condition evaluates to true.
    """
    SHOW = "show"
    HIDE = "hide"
    REQUIRE = "require"


class ConditionalRule(BaseUUIDModel):
    """
    Conditional logic entity governing dynamic form behavior.
    Enforced on the frontend for rendering and on the server during submission validation.
    """
    __tablename__ = "conditional_rules"

    form_version_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("form_versions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="Associated form version snapshot ID"
    )
    name: Mapped[Optional[str]] = mapped_column(
        String(150),
        nullable=True,
        comment="Optional human-friendly rule label or explanation"
    )
    trigger_field_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("fields.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="Field whose value is evaluated"
    )
    operator: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        comment="Comparison operator: equals, not_equals, contains, greater_than, less_than, is_empty, is_not_empty"
    )
    comparison_value: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        comment="Static value to compare against; NULL for unary operators like is_empty"
    )
    target_field_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("fields.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
        comment="Field affected when the condition evaluates to true"
    )
    action: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        comment="Action to execute on target field: show, hide, require"
    )

    __table_args__ = (
        Index("ix_conditional_rules_version", "form_version_id"),
        Index("ix_conditional_rules_trigger", "trigger_field_id"),
        Index("ix_conditional_rules_target", "target_field_id"),
    )

    # Relationships
    form_version: Mapped["FormVersion"] = relationship(
        "FormVersion",
        back_populates="conditional_rules"
    )
    trigger_field: Mapped["Field"] = relationship(
        "Field",
        foreign_keys=[trigger_field_id],
        back_populates="trigger_rules"
    )
    target_field: Mapped["Field"] = relationship(
        "Field",
        foreign_keys=[target_field_id],
        back_populates="target_rules"
    )

    def __repr__(self) -> str:
        return f"<ConditionalRule(trigger={self.trigger_field_id}, op='{self.operator}', action='{self.action}', target={self.target_field_id})>"
