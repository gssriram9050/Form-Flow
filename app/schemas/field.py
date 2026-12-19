"""
Field Pydantic Schemas.

Data contracts for form question fields, validation configurations (JSONB),
ordering, and cascade options.
"""
import uuid
from datetime import date as dt_date
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator
from app.schemas.field_option import FieldOptionCreate, FieldOptionResponse


VALID_FIELD_TYPES = {
    "text", "number", "email", "dropdown", "radio", "multi_checkbox",
    "date", "file_upload", "rating", "textarea",
}


def _validate_validation_config_bounds(vc: Optional[Dict[str, Any]]) -> None:
    if not vc:
        return
    min_len = vc.get("min_length", vc.get("min"))
    max_len = vc.get("max_length", vc.get("max"))
    if min_len is not None and max_len is not None and "min_value" not in vc and "max_value" not in vc and "min_rating" not in vc and "max_rating" not in vc:
        try:
            if int(min_len) > int(max_len):
                raise ValueError("min_length cannot be greater than max_length.")
        except (ValueError, TypeError) as exc:
            if "greater than" in str(exc):
                raise
    min_val = vc.get("min_value")
    max_val = vc.get("max_value")
    if min_val is not None and max_val is not None:
        try:
            if float(min_val) > float(max_val):
                raise ValueError("min_value cannot be greater than max_value.")
        except (ValueError, TypeError) as exc:
            if "greater than" in str(exc):
                raise
    min_r = vc.get("min_rating")
    max_r = vc.get("max_rating")
    if min_r is not None and max_r is not None:
        try:
            if int(min_r) > int(max_r):
                raise ValueError("min_rating cannot be greater than max_rating.")
        except (ValueError, TypeError) as exc:
            if "greater than" in str(exc):
                raise
    min_d = vc.get("min_date")
    max_d = vc.get("max_date")
    if min_d and max_d:
        try:
            if dt_date.fromisoformat(str(min_d).strip()) > dt_date.fromisoformat(str(max_d).strip()):
                raise ValueError("min_date cannot be after max_date.")
        except ValueError as exc:
            if "cannot be after" in str(exc):
                raise


class FieldBase(BaseModel):
    """Base question field definition."""
    label: str = Field(..., max_length=255, description="Prompt question text")
    field_type: str = Field(..., description="text, textarea, number, email, dropdown, radio, multi_checkbox, date, file_upload, rating")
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
        val_clean = val.strip().lower()
        if val_clean not in VALID_FIELD_TYPES:
            raise ValueError(f"Invalid field_type '{val}'. Must be one of: {sorted(VALID_FIELD_TYPES)}")
        return val_clean

    @model_validator(mode="after")
    def validate_bounds(self):
        _validate_validation_config_bounds(self.validation_config)
        return self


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

    @field_validator("field_type")
    @classmethod
    def validate_field_type(cls, val: Optional[str]) -> Optional[str]:
        if val is None:
            return None
        val_clean = val.strip().lower()
        if val_clean not in VALID_FIELD_TYPES:
            raise ValueError(f"Invalid field_type '{val}'. Must be one of: {sorted(VALID_FIELD_TYPES)}")
        return val_clean

    @model_validator(mode="after")
    def validate_bounds(self):
        _validate_validation_config_bounds(self.validation_config)
        return self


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
