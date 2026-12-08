"""
Form Pydantic Schemas.

Data contracts for form creation, modification, status transitions,
version snapshots, and complete form schemas with questions and rules.
"""
import uuid
from datetime import datetime
from typing import Optional, List, Any
from pydantic import BaseModel, Field, ConfigDict
from app.schemas.field import FieldResponse


class FormBase(BaseModel):
    """Base form attributes."""
    title: str = Field(..., min_length=1, max_length=255, description="Form name")
    description: Optional[str] = Field(None, description="Detailed form purpose / instructions")


class FormCreate(FormBase):
    """Schema for POST /forms."""
    pass


class FormUpdate(BaseModel):
    """Schema for PUT /forms/{id} (only allowed in draft state)."""
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None


class FormVersionSummary(BaseModel):
    """Snapshot metadata for a specific form version."""
    id: uuid.UUID
    form_id: uuid.UUID
    version_number: int
    title: str
    description: Optional[str] = None
    status: str
    is_active: bool
    is_published: bool
    published_at: Optional[datetime] = None
    shareable_slug: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FormResponse(FormBase):
    """Serialized summary of a form item."""
    id: uuid.UUID
    status: str
    owner_id: Optional[uuid.UUID] = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    current_version_number: Optional[int] = 1
    version_number: Optional[int] = 1
    questions_count: int = 0
    retention_days: Optional[int] = 90

    model_config = ConfigDict(from_attributes=True)


class FormDetailResponse(FormResponse):
    """Complete form schema with all associated fields, options, and active version."""
    version_id: uuid.UUID
    version_number: int
    shareable_slug: str
    fields: List[FieldResponse] = []
    conditional_rules: List[ConditionalRuleResponse] = []

    model_config = ConfigDict(from_attributes=True)


class ConditionalRuleResponse(BaseModel):
    """Serialized rule configuration for a form version snapshot."""
    id: uuid.UUID
    name: Optional[str] = None
    trigger_field_id: uuid.UUID
    operator: str
    comparison_value: Optional[str] = None
    target_field_id: uuid.UUID
    action: str

    model_config = ConfigDict(from_attributes=True)


class FormVersionDetailResponse(BaseModel):
    """Full read-only snapshot of a specific form version including questions and rules."""
    id: uuid.UUID
    form_id: uuid.UUID
    version_number: int
    title: str
    description: Optional[str] = None
    status: str
    is_active: bool
    is_published: bool
    published_at: Optional[datetime] = None
    shareable_slug: str
    created_at: datetime
    fields: List[FieldResponse] = []
    conditional_rules: List[ConditionalRuleResponse] = []

    model_config = ConfigDict(from_attributes=True)


class GenerateLinkResponse(BaseModel):
    """Response returned when generating or fetching a public shareable link."""
    form_id: uuid.UUID
    version_id: uuid.UUID
    version_number: int
    shareable_slug: str
    public_url: str


# -----------------------------------------------------------------------------
# Public Respondent Schemas (Sanitized - No Admin Metadata)
# -----------------------------------------------------------------------------
class PublicFieldOption(BaseModel):
    label: str
    value: str
    order_index: int = 0
    is_default: bool = False

    model_config = ConfigDict(from_attributes=True)


class PublicField(BaseModel):
    id: uuid.UUID
    name: str
    label: str
    field_type: str
    placeholder: Optional[str] = None
    help_text: Optional[str] = None
    is_required: bool = False
    display_order: int = 0
    validation_config: dict = {}
    options: List[PublicFieldOption] = []

    model_config = ConfigDict(from_attributes=True)


class PublicRule(BaseModel):
    trigger_field_id: uuid.UUID
    operator: str
    comparison_value: Optional[str] = None
    target_field_id: uuid.UUID
    action: str

    model_config = ConfigDict(from_attributes=True)


class PublicFormResponse(BaseModel):
    """Publicly accessible sanitized schema for respondents."""
    title: str
    description: Optional[str] = None
    version_number: int
    shareable_slug: str
    fields: List[PublicField] = []
    conditional_rules: List[PublicRule] = []

    model_config = ConfigDict(from_attributes=True)


class FieldSubmissionItem(BaseModel):
    """Single question response from a respondent."""
    field_id: uuid.UUID
    value: Optional[Any] = None


class PublicStartResponse(BaseModel):
    """Session token returned when a respondent starts/opens a public form."""
    session_id: uuid.UUID
    submission_token: str
    version_id: uuid.UUID
    status: str
    started_at: datetime


class PublicSubmissionCreate(BaseModel):
    """Respondent submission payload."""
    session_id: Optional[uuid.UUID] = None
    submission_token: Optional[str] = None
    completion_time_seconds: Optional[int] = None
    responses: List[FieldSubmissionItem] = []


class PublicSubmissionResponse(BaseModel):
    """Confirmation payload returned upon successful response persistence."""
    submission_id: uuid.UUID
    response_id: str
    status: str
    submitted_at: datetime
    completion_time_seconds: Optional[int] = None
    message: str


class SubmissionFieldResponseItem(BaseModel):
    """Granular field answer item for admin viewer."""
    field_id: uuid.UUID
    label: str
    field_type: str
    value: Any
    file_id: Optional[uuid.UUID] = None
    file_name: Optional[str] = None
    file_size: Optional[int] = None


class SubmissionDetailItem(BaseModel):
    """Single respondent submission item for admin inspection."""
    submission_id: uuid.UUID
    response_id: str
    version_id: uuid.UUID
    version_number: int
    status: str
    is_archived: bool = False
    archived_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    submitted_at: Optional[datetime] = None
    completion_time_seconds: Optional[int] = None
    respondent_ip: Optional[str] = None
    responses: List[SubmissionFieldResponseItem] = []


class FormSubmissionsListResponse(BaseModel):
    """Aggregated submissions response for admin viewer."""
    form_id: uuid.UUID
    form_title: str
    total_submissions: int
    average_completion_time_seconds: Optional[float] = None
    submissions: List[SubmissionDetailItem] = []


FieldSubmissionItem.model_rebuild()
PublicSubmissionCreate.model_rebuild()
PublicFormResponse.model_rebuild()
FormVersionDetailResponse.model_rebuild()
SubmissionFieldResponseItem.model_rebuild()
SubmissionDetailItem.model_rebuild()
FormSubmissionsListResponse.model_rebuild()


