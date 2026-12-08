"""
Field Option Pydantic Schemas.

Data contracts for select choices (dropdown, checkbox, radio buttons).
"""
import uuid
from pydantic import BaseModel, Field, ConfigDict


class FieldOptionBase(BaseModel):
    """Base attributes for a field choice."""
    label: str = Field(..., max_length=255, description="Human-readable label displayed in UI")
    value: str = Field(..., max_length=255, description="Underlying stored value")
    order_index: int = Field(0, description="Display sequence order")
    is_default: bool = Field(False, description="Whether selected by default")


class FieldOptionCreate(FieldOptionBase):
    """Schema for creating a field option choice."""
    pass


class FieldOptionResponse(FieldOptionBase):
    """Schema for serialized field option returned by API."""
    id: uuid.UUID
    field_id: uuid.UUID

    model_config = ConfigDict(from_attributes=True)
