"""
Milestone 3 Analytics & Paginated Responses Pydantic Schemas.

Data contracts for Task 1 (Response Analytics & Metrics Dashboard)
and Task 2 (Response Filtering, Search & Pagination).
"""
import uuid
from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict
from app.schemas.form import SubmissionFieldResponseItem


class DistributionItem(BaseModel):
    """Single bucket inside a field's response distribution."""
    label: str
    value: Optional[str] = None
    count: int
    percentage: float


class FieldDistribution(BaseModel):
    """Aggregated response breakdown for a Dropdown, Radio, Checkbox, or Rating field."""
    field_id: uuid.UUID
    label: str
    field_type: str
    total_responses: int
    breakdown: List[DistributionItem] = []


class AnalyticsVersionOption(BaseModel):
    """Version summary entry for Analytics version filter dropdown."""
    id: uuid.UUID
    version_number: int
    is_active: bool
    is_published: bool


class FormAnalyticsResponse(BaseModel):
    """Aggregated form metrics and field-wise distributions."""
    form_id: uuid.UUID
    form_title: str
    total_submissions: int
    started_submissions: int
    incomplete_submissions: int
    completion_rate: float
    average_completion_time_seconds: float
    average_completion_time: str
    field_distributions: List[FieldDistribution] = []
    versions: List[AnalyticsVersionOption] = []


class ResponseFieldMeta(BaseModel):
    """Field descriptor returned for building filter dropdowns and table headers."""
    field_id: uuid.UUID
    label: str
    field_type: str
    options: List[str] = []


class PaginatedSubmissionItem(BaseModel):
    """Single submission item inside paginated responses listing."""
    id: uuid.UUID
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
    answers: Dict[str, Any] = {}


class PaginatedResponsesResponse(BaseModel):
    """Paginated & filtered submissions list response."""
    form_id: uuid.UUID
    form_title: str
    retention_days: int = 90
    items: List[PaginatedSubmissionItem] = []
    total: int
    page: int
    page_size: int
    total_pages: int
    fields: List[ResponseFieldMeta] = []


class ResponseDetailResponse(BaseModel):
    """Complete single-response view including metadata and all submitted answers."""
    id: uuid.UUID
    submission_id: uuid.UUID
    form_id: uuid.UUID
    form_title: str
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
    answers: Dict[str, Any] = {}


class BulkDeleteResponsesRequest(BaseModel):
    """Request body for bulk deleting selected responses."""
    response_ids: List[uuid.UUID] = Field(..., min_length=1, description="List of Submission UUIDs to delete")


class BulkDeleteResponsesResult(BaseModel):
    """Result summary after bulk deleting responses and recording an audit log."""
    deleted_count: int
    deleted_ids: List[uuid.UUID]
    audit_log_id: uuid.UUID
    message: str


class RetentionPolicyUpdate(BaseModel):
    """Update form-level response retention window in days."""
    retention_days: int = Field(..., ge=1, le=3650, description="Auto-archive responses older than this many days")


class RetentionApplyRequest(BaseModel):
    """Optional override payload when manually triggering retention archival."""
    retention_days: Optional[int] = Field(None, ge=1, le=3650)


class RetentionPolicyResponse(BaseModel):
    """Updated retention policy summary."""
    form_id: uuid.UUID
    retention_days: int
    message: str


class RetentionApplyResult(BaseModel):
    """Result summary after applying auto-archive retention policy."""
    form_id: uuid.UUID
    retention_days: int
    archived_count: int
    archived_ids: List[uuid.UUID]
    audit_log_id: Optional[uuid.UUID] = None
    message: str


class AuditLogResponse(BaseModel):
    """Serialized administrative audit log record."""
    id: uuid.UUID
    user_id: Optional[uuid.UUID] = None
    form_id: Optional[uuid.UUID] = None
    action: str
    target_ids: List[str] = []
    details: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
