"""
Conditional Rule Pydantic Schemas.

Data contracts for conditional rule management, validation, and serialization.
"""
import uuid
from typing import Optional
from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator


VALID_OPERATORS = {"equals", "not_equals", "contains", "greater_than", "is_empty"}
VALID_ACTIONS = {"show", "hide", "require"}


class ConditionalRuleBase(BaseModel):
    """Base schema for conditional logic rule definition."""
    name: Optional[str] = Field(None, max_length=150, description="Optional rule description")
    trigger_field_id: uuid.UUID = Field(..., description="Field whose value is evaluated")
    operator: str = Field(..., description="equals, not_equals, contains, greater_than, is_empty")
    comparison_value: Optional[str] = Field(None, description="Target value for comparison (null for unary operators)")
    target_field_id: uuid.UUID = Field(..., description="Field affected when condition evaluates to true")
    action: str = Field(..., description="show, hide, require")

    @field_validator("operator")
    @classmethod
    def validate_operator(cls, val: str) -> str:
        clean_op = val.strip().lower()
        if clean_op not in VALID_OPERATORS:
            raise ValueError(f"Invalid operator '{val}'. Must be one of: {sorted(VALID_OPERATORS)}")
        return clean_op

    @field_validator("action")
    @classmethod
    def validate_action(cls, val: str) -> str:
        clean_act = val.strip().lower()
        if clean_act not in VALID_ACTIONS:
            raise ValueError(f"Invalid action '{val}'. Must be one of: {sorted(VALID_ACTIONS)}")
        return clean_act

    @model_validator(mode="after")
    def validate_different_fields(self):
        if self.trigger_field_id == self.target_field_id:
            raise ValueError("A conditional rule cannot target itself (trigger_field_id != target_field_id).")
        return self


class ConditionalRuleCreate(ConditionalRuleBase):
    """Schema for creating a conditional rule."""
    pass


class ConditionalRuleUpdate(BaseModel):
    """Schema for updating an existing conditional rule."""
    name: Optional[str] = Field(None, max_length=150)
    trigger_field_id: Optional[uuid.UUID] = None
    operator: Optional[str] = None
    comparison_value: Optional[str] = None
    target_field_id: Optional[uuid.UUID] = None
    action: Optional[str] = None

    @field_validator("operator")
    @classmethod
    def validate_operator(cls, val: Optional[str]) -> Optional[str]:
        if val is None:
            return None
        clean_op = val.strip().lower()
        if clean_op not in VALID_OPERATORS:
            raise ValueError(f"Invalid operator '{val}'. Must be one of: {sorted(VALID_OPERATORS)}")
        return clean_op

    @field_validator("action")
    @classmethod
    def validate_action(cls, val: Optional[str]) -> Optional[str]:
        if val is None:
            return None
        clean_act = val.strip().lower()
        if clean_act not in VALID_ACTIONS:
            raise ValueError(f"Invalid action '{val}'. Must be one of: {sorted(VALID_ACTIONS)}")
        return clean_act

    @model_validator(mode="after")
    def validate_different_fields(self):
        if self.trigger_field_id and self.target_field_id and self.trigger_field_id == self.target_field_id:
            raise ValueError("A conditional rule cannot target itself (trigger_field_id != target_field_id).")
        return self


class ConditionalRuleResponse(ConditionalRuleBase):
    """Serialized conditional rule schema output."""
    id: uuid.UUID
    form_version_id: uuid.UUID

    model_config = ConfigDict(from_attributes=True)
