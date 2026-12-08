"""
Field Pydantic Schemas.

Data contracts for form question fields, validation configurations (JSONB),
ordering, and cascade options.
"""
import uuid
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict, field_validator
from app.schemas.field_option import FieldOptionCreate, FieldOptionResponse


class FieldBase(BaseModel):
    """Base question field definition."""
    label: str = Field(..., max_length=255, description="Prompt question text")
    field_type: str = Field(..., description="text, number, email, dropdown, multi_checkbox, date, file_upload, rating")
    name: Optional[str] = Field(None, max_length=100, description="Machine-safe JSON key (auto-generated if omitted)")
    placeholder: Optional[str] = Field(None, max_length=255, description="Input placeholder text")
    help_text: Optional[str] = Field(None, description="Sub-label guidance")
    is_required: bool = Field(False, description="Whether input is mandatory")
    is_hidden: bool = Field(False, description="Initial hidden state before conditional logic")
    display_order: Optional[int] = Field(None, description="Position sequence within the form")
    validation_config: Dict[str, Any] = Field(default_factory=dict, description="PostgreSQL JSONB validation rules")

    @field_validator("field_type")
    @classmethod
    def validate_field_type(cls, val: str) -> str:
        valid_types = {
            "text", "number", "email", "dropdown", "multi_checkbox",
            "date", "file_upload", "rating", "textarea"
        }
        val_clean = val.strip().lower()
        if val_clean not in valid_types:
            raise ValueError(f"Invalid field_type '{val}'. Must be one of: {sorted(valid_types)}")
        return val_clean


class FieldCreate(FieldBase):
    """Schema for adding a new field to a form."""
    options: Optional[List[FieldOptionCreate]] = Field(None, description="Options for dropdown/checkbox types")


class FieldUpdate(BaseModel):
    """Schema for updating an existing field."""
    label: Optional[str] = Field(None, max_length=255)
    field_type: Optional[str] = None
    placeholder: Optional[str] = Field(None, max_length=255)
    help_text: Optional[str] = None
    is_required: Optional[bool] = None
    is_hidden: Optional[bool] = None
    display_order: Optional[int] = None
    validation_config: Optional[Dict[str, Any]] = None
    options: Optional[List[FieldOptionCreate]] = None


class FieldOrderItem(BaseModel):
    """Field ordering item for reorder requests."""
    field_id: uuid.UUID
    display_order: int


class FieldReorderRequest(BaseModel):
    """Schema for reordering fields."""
    items: Optional[List[FieldOrderItem]] = None
    field_ids: Optional[List[uuid.UUID]] = Field(
        None,
        description="Sequential list of field UUIDs in desired order (index becomes display_order)"
    )


class FieldResponse(FieldBase):
    """Schema for serialized field schema output."""
    id: uuid.UUID
    form_version_id: uuid.UUID
    name: str
    display_order: int
    options: List[FieldOptionResponse] = []

    model_config = ConfigDict(from_attributes=True)
