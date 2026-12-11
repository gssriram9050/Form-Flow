"""
Form Management and Versioning API Endpoints.
"""
import uuid
from typing import Optional, List
from fastapi import APIRouter, status, Query, Path
from types import SimpleNamespace
from app.db.d1 import D1Database

from app.api.deps import DatabaseSession, OptionalCurrentUser
from app.schemas.form import (
    FormCreate,
    FormUpdate,
    FormResponse,
    FormDetailResponse,
    FormVersionSummary,
    FormVersionDetailResponse,
    GenerateLinkResponse,
    FormSubmissionsListResponse,
)
from app.schemas.field import FieldCreate, FieldUpdate, FieldResponse, FieldReorderRequest
from app.schemas.conditional_rule import (
    ConditionalRuleCreate,
    ConditionalRuleUpdate,
    ConditionalRuleResponse,
)
from app.schemas.analytics import (
    FormAnalyticsResponse,
    PaginatedResponsesResponse,
)
from app.services.form_service import form_service
from app.services.analytics_service import analytics_service

router = APIRouter(tags=["Form Management & Versioning"])


# -----------------------------------------------------------------------------
# 1. Create Form API (POST /forms)
# -----------------------------------------------------------------------------
@router.post(
    "/forms",
    response_model=FormResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new form",
    description="Accepts title and description, creates a form in 'draft' status, and initializes version 1."
)
async def create_form(
    form_in: FormCreate,
    db: D1Database = DatabaseSession,
    current_user: Optional[SimpleNamespace] = OptionalCurrentUser
) -> FormResponse:
    """
    Create a new master form record.
    """
    owner_id = current_user.id if current_user else None
    form = await form_service.create_form(db, form_in, owner_id=owner_id)
    return FormResponse.model_validate(form)


# -----------------------------------------------------------------------------
# Form Listing & Search API (GET /forms)
# -----------------------------------------------------------------------------
@router.get(
    "/forms",
    response_model=List[FormResponse],
    summary="List all forms",
    description="Returns all forms created by user with search and draft/published/archived filtering."
)
async def list_forms(
    db: D1Database = DatabaseSession,
    search: Optional[str] = Query(None, description="Search term matching title or description"),
    status: Optional[str] = Query(None, description="Filter by status: draft, published, archived"),
    current_user: Optional[SimpleNamespace] = OptionalCurrentUser
) -> List[FormResponse]:
    """
    Retrieve list of forms.
    """
    owner_id = current_user.id if current_user else None
    return await form_service.list_forms(db, owner_id=owner_id, search=search, status_filter=status)


# -----------------------------------------------------------------------------
# 2. Get Form API (GET /forms/{id})
# -----------------------------------------------------------------------------
@router.get(
    "/forms/{id}",
    response_model=FormDetailResponse,
    summary="Get complete form schema",
    description="Fetches form details along with all associated question fields, options, and active version metadata."
)
async def get_form(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession
) -> FormDetailResponse:
    """
    Fetch comprehensive form schema with all fields.
    """
    return await form_service.get_form_schema(db, id)


# -----------------------------------------------------------------------------
# 3. Update Form API (PUT /forms/{id})
# -----------------------------------------------------------------------------
@router.put(
    "/forms/{id}",
    response_model=FormResponse,
    summary="Update form title/description",
    description="Updates form metadata. Business rule: Only allowed if form status is 'draft'."
)
async def update_form(
    form_in: FormUpdate,
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession
) -> FormResponse:
    """
    Update a draft form's title or description.
    """
    updated_form = await form_service.update_form(db, id, form_in)
    return FormResponse.model_validate(updated_form)


# -----------------------------------------------------------------------------
# 4. Archive Form API (PATCH /forms/{id}/archive)
# -----------------------------------------------------------------------------
@router.patch(
    "/forms/{id}/archive",
    response_model=FormResponse,
    summary="Archive a form",
    description="Changes form status to 'archived'. Archived forms reject any new submissions."
)
async def archive_form(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession
) -> FormResponse:
    """
    Archive form to disable future editing and response collection.
    """
    archived_form = await form_service.archive_form(db, id)
    return FormResponse.model_validate(archived_form)


# -----------------------------------------------------------------------------
# 5. Add Field API (POST /forms/{id}/fields)
# -----------------------------------------------------------------------------
@router.post(
    "/forms/{id}/fields",
    response_model=FieldResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a field to form",
    description="Adds a new question field, saving field type, display order, and validation constraints (JSONB)."
)
async def add_field(
    field_in: FieldCreate,
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession
) -> FieldResponse:
    """
    Append a new question field to a draft form version.
    """
    return await form_service.add_field(db, id, field_in)


# -----------------------------------------------------------------------------
# Update Field API (PUT /fields/{id})
# -----------------------------------------------------------------------------
@router.put(
    "/fields/{id}",
    response_model=FieldResponse,
    summary="Update an existing field",
    description="Updates question label, placeholder, options, required toggle, and validation rules."
)
async def update_field(
    field_in: FieldUpdate,
    id: uuid.UUID = Path(..., description="Unique Field UUID"),
    db: D1Database = DatabaseSession
) -> FieldResponse:
    """
    Update field definition and options.
    """
    return await form_service.update_field(db, id, field_in)


# -----------------------------------------------------------------------------
# 6. Remove Field API (DELETE /fields/{id})
# -----------------------------------------------------------------------------
@router.delete(
    "/fields/{id}",
    summary="Remove a field from form",
    description="Deletes a field from a draft form. Cascades deletion to options if dropdown/checkbox."
)
async def remove_field(
    id: uuid.UUID = Path(..., description="Unique Field UUID"),
    db: D1Database = DatabaseSession
) -> dict:
    """
    Remove field definition and cascade-delete options.
    """
    return await form_service.remove_field(db, id)


# Also support nested URL route /forms/{form_id}/fields/{field_id} for frontend convenience
@router.delete(
    "/forms/{form_id}/fields/{field_id}",
    summary="Remove field via nested route",
    include_in_schema=False
)
async def remove_field_nested(
    field_id: uuid.UUID,
    form_id: uuid.UUID,
    db: D1Database = DatabaseSession
) -> dict:
    return await form_service.remove_field(db, field_id)


# -----------------------------------------------------------------------------
# 7. Reorder Fields API (PATCH /forms/{id}/reorder-fields)
# -----------------------------------------------------------------------------
@router.patch(
    "/forms/{id}/reorder-fields",
    response_model=FormDetailResponse,
    summary="Reorder fields sequence",
    description="Accepts a new field sequence, updates display_order / order_index values, and returns the updated schema."
)
async def reorder_fields(
    reorder_in: FieldReorderRequest,
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession
) -> FormDetailResponse:
    """
    Update questions display order.
    """
    return await form_service.reorder_fields(db, id, reorder_in)


# -----------------------------------------------------------------------------
# Conditional Rule Management Endpoints
# -----------------------------------------------------------------------------
@router.post(
    "/forms/{id}/rules",
    response_model=ConditionalRuleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a conditional rule to a form",
    description="Saves a conditional logic dependency rule on the draft form version."
)
async def create_conditional_rule(
    rule_in: ConditionalRuleCreate,
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession
) -> ConditionalRuleResponse:
    """Create a conditional rule on a form draft."""
    rule = await form_service.create_conditional_rule(db, id, rule_in)
    return ConditionalRuleResponse.model_validate(rule)


@router.get(
    "/forms/{id}/rules",
    response_model=List[ConditionalRuleResponse],
    summary="Get form conditional rules",
    description="Returns all conditional logic rules configured for the form's active/draft version."
)
async def get_form_rules(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession
) -> List[ConditionalRuleResponse]:
    """List all conditional rules for a form."""
    rules = await form_service.get_form_rules(db, id)
    return [ConditionalRuleResponse.model_validate(r) for r in rules]


@router.put(
    "/rules/{id}",
    response_model=ConditionalRuleResponse,
    summary="Update a conditional rule",
    description="Updates trigger_field_id, operator, comparison_value, target_field_id, or action."
)
async def update_conditional_rule(
    rule_in: ConditionalRuleUpdate,
    id: uuid.UUID = Path(..., description="Unique Rule UUID"),
    db: D1Database = DatabaseSession
) -> ConditionalRuleResponse:
    """Update an existing conditional rule."""
    rule = await form_service.update_conditional_rule(db, id, rule_in)
    return ConditionalRuleResponse.model_validate(rule)


@router.put(
    "/forms/{form_id}/rules/{rule_id}",
    response_model=ConditionalRuleResponse,
    summary="Update conditional rule via nested route",
    include_in_schema=False
)
async def update_conditional_rule_nested(
    rule_in: ConditionalRuleUpdate,
    rule_id: uuid.UUID,
    form_id: uuid.UUID,
    db: D1Database = DatabaseSession
) -> ConditionalRuleResponse:
    rule = await form_service.update_conditional_rule(db, rule_id, rule_in)
    return ConditionalRuleResponse.model_validate(rule)


@router.delete(
    "/rules/{id}",
    summary="Delete a conditional rule",
    description="Removes a conditional logic rule from PostgreSQL."
)
async def delete_conditional_rule(
    id: uuid.UUID = Path(..., description="Unique Rule UUID"),
    db: D1Database = DatabaseSession
) -> dict:
    """Delete a conditional rule."""
    return await form_service.delete_conditional_rule(db, id)


@router.delete(
    "/forms/{form_id}/rules/{rule_id}",
    summary="Delete conditional rule via nested route",
    include_in_schema=False
)
async def delete_conditional_rule_nested(
    rule_id: uuid.UUID,
    form_id: uuid.UUID,
    db: D1Database = DatabaseSession
) -> dict:
    return await form_service.delete_conditional_rule(db, rule_id)


# -----------------------------------------------------------------------------
# Publish Form API (POST /forms/{id}/publish)
# -----------------------------------------------------------------------------
@router.post(
    "/forms/{id}/publish",
    response_model=FormDetailResponse,
    summary="Publish a form",
    description="Checks form is draft, creates an active snapshot in form_versions, and marks form as published."
)
async def publish_form(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession
) -> FormDetailResponse:
    """
    Publish draft form snapshot.
    """
    return await form_service.publish_form(db, id)


# -----------------------------------------------------------------------------
# Create New Draft API (POST /forms/{id}/new-draft)
# -----------------------------------------------------------------------------
@router.post(
    "/forms/{id}/new-draft",
    response_model=FormDetailResponse,
    summary="Create a new draft version from published form",
    description="Clones the active published schema into a new editable draft version without mutating the published snapshot."
)
async def create_new_draft(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession
) -> FormDetailResponse:
    """
    Explicitly clone published version into a new draft version.
    """
    return await form_service.create_new_draft(db, id)


# -----------------------------------------------------------------------------
# Version History API (GET /forms/{id}/versions)
# -----------------------------------------------------------------------------
@router.get(
    "/forms/{id}/versions",
    response_model=List[FormVersionSummary],
    summary="Get form version history",
    description="Returns all version snapshots for a form, displaying version numbers, active indicators, and publish timestamps."
)
async def get_form_versions(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession
) -> List[FormVersionSummary]:
    """
    Inspect historical version snapshots.
    """
    return await form_service.get_form_versions(db, id)


# -----------------------------------------------------------------------------
# Read-Only Version Details API (GET /forms/{id}/versions/{version_id})
# -----------------------------------------------------------------------------
@router.get(
    "/forms/{id}/versions/{version_id}",
    response_model=FormVersionDetailResponse,
    summary="Get read-only version snapshot",
    description="Returns the complete immutable question schema and rules for a specific form version snapshot."
)
async def get_form_version_detail(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    version_id: str = Path(..., description="Version UUID or version number (e.g. 1)"),
    db: D1Database = DatabaseSession
) -> FormVersionDetailResponse:
    """
    Inspect detailed read-only snapshot of a specific historical or active version.
    """
    return await form_service.get_version_detail(db, id, version_id)


# -----------------------------------------------------------------------------
# Generate Public Form Link (POST /forms/{id}/generate-link)
# -----------------------------------------------------------------------------
@router.post(
    "/forms/{id}/generate-link",
    response_model=GenerateLinkResponse,
    summary="Generate public shareable form link",
    description="Verifies the form is published and returns the unique public shareable URL and token."
)
async def generate_shareable_link(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession
) -> GenerateLinkResponse:
    """
    Generate or retrieve public URL for an active published form.
    """
    return await form_service.generate_shareable_link(db, id)


# -----------------------------------------------------------------------------
# Admin Submissions Viewer API (GET /forms/{id}/submissions)
# -----------------------------------------------------------------------------
@router.get(
    "/forms/{id}/submissions",
    response_model=FormSubmissionsListResponse,
    summary="Get all respondent submissions for a form",
    description="Returns all submissions across form versions with answered field values, response IDs, and secure download references."
)
async def get_form_submissions(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: D1Database = DatabaseSession,
    current_user: Optional[SimpleNamespace] = OptionalCurrentUser
) -> FormSubmissionsListResponse:
    """
    Retrieve respondent submission records and answers for admin inspection.
    """
    return await form_service.get_form_submissions(db, id, current_user)


# -----------------------------------------------------------------------------
# Response Analytics & Metrics Dashboard (GET /forms/{id}/analytics)
# -----------------------------------------------------------------------------
@router.get(
    "/forms/{id}/analytics",
    response_model=FormAnalyticsResponse,
    summary="Get form analytics metrics and field distributions",
    description="Returns total submissions, started sessions, completion rate %, average completion time, and dropdown/rating distributions."
)
async def get_form_analytics(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    from_date: Optional[str] = Query(None, description="Filter start date (YYYY-MM-DD)"),
    to_date: Optional[str] = Query(None, description="Filter end date (YYYY-MM-DD)"),
    version_id: Optional[uuid.UUID] = Query(None, description="Filter by specific FormVersion UUID"),
    db: D1Database = DatabaseSession,
    current_user: Optional[SimpleNamespace] = OptionalCurrentUser
) -> FormAnalyticsResponse:
    """
    Compute aggregated analytics and field-wise distributions for a form.
    """
    return await analytics_service.get_form_analytics(
        db=db,
        form_id=id,
        current_user=current_user,
        from_date=from_date,
        to_date=to_date,
        version_id=version_id
    )


# -----------------------------------------------------------------------------
# Paginated & Filtered Responses (GET /forms/{id}/responses)
# -----------------------------------------------------------------------------
@router.get(
    "/forms/{id}/responses",
    response_model=PaginatedResponsesResponse,
    summary="List paginated and filtered form responses",
    description="Supports pagination (default 20/page), date range filtering, completion status filtering, field value filtering, and keyword search."
)
async def get_form_responses(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    page: int = Query(1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(20, ge=1, le=100, description="Records per page (default 20)"),
    from_date: Optional[str] = Query(None, description="Filter start date (YYYY-MM-DD)"),
    to_date: Optional[str] = Query(None, description="Filter end date (YYYY-MM-DD)"),
    status: Optional[str] = Query("all", description="Status filter: all, completed, incomplete, archived"),
    field_id: Optional[uuid.UUID] = Query(None, description="Specific field UUID to filter by"),
    field_value: Optional[str] = Query(None, description="Expected answer value for field_id"),
    search: Optional[str] = Query(None, description="Search keyword across response_id and answer values"),
    include_archived: bool = Query(False, description="Include retention-archived responses"),
    db: D1Database = DatabaseSession,
    current_user: Optional[SimpleNamespace] = OptionalCurrentUser
) -> PaginatedResponsesResponse:
    """
    Retrieve paginated, filtered, and searched respondent submissions.
    """
    return await analytics_service.get_paginated_responses(
        db=db,
        form_id=id,
        current_user=current_user,
        page=page,
        page_size=page_size,
        from_date=from_date,
        to_date=to_date,
        status_filter=status,
        field_id=field_id,
        field_value=field_value,
        search=search,
        include_archived=include_archived
    )
