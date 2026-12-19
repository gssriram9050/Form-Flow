"""
Form Management and Versioning API Endpoints (strictly owner-scoped).
"""
import uuid
from typing import Optional, List
from fastapi import APIRouter, status, Query, Path
from types import SimpleNamespace
from app.db.postgres import PostgresDatabase

from app.api.deps import DatabaseSession, CurrentUser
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


@router.post(
    "/forms",
    response_model=FormResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new form",
    description="Accepts title and description, creates a form in 'draft' status, and initializes version 1.",
)
async def create_form(
    form_in: FormCreate,
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FormResponse:
    form = await form_service.create_form(db, form_in, owner_id=current_user.id)
    return FormResponse.model_validate(form)


@router.get(
    "/forms",
    response_model=List[FormResponse],
    summary="List all forms",
    description="Returns all forms owned by the authenticated user with search and status filtering.",
)
async def list_forms(
    db: PostgresDatabase = DatabaseSession,
    search: Optional[str] = Query(None, description="Search term matching title or description"),
    status: Optional[str] = Query(None, description="Filter by status: draft, published, archived"),
    current_user: SimpleNamespace = CurrentUser,
) -> List[FormResponse]:
    return await form_service.list_forms(
        db,
        owner_id=current_user.id,
        search=search,
        status_filter=status,
        is_admin=getattr(current_user, "is_admin", False),
    )


@router.get(
    "/forms/{id}",
    response_model=FormDetailResponse,
    summary="Get complete form schema",
)
async def get_form(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FormDetailResponse:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    return await form_service.get_form_schema(db, id)


@router.put(
    "/forms/{id}",
    response_model=FormResponse,
    summary="Update form title/description",
)
async def update_form(
    form_in: FormUpdate,
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FormResponse:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    updated_form = await form_service.update_form(db, id, form_in)
    return FormResponse.model_validate(updated_form)


@router.patch(
    "/forms/{id}/archive",
    response_model=FormResponse,
    summary="Archive a form",
)
async def archive_form(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FormResponse:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    archived_form = await form_service.archive_form(db, id)
    return FormResponse.model_validate(archived_form)


@router.post(
    "/forms/{id}/fields",
    response_model=FieldResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a field to form",
)
async def add_field(
    field_in: FieldCreate,
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FieldResponse:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    return await form_service.add_field(db, id, field_in)


@router.put(
    "/fields/{id}",
    response_model=FieldResponse,
    summary="Update an existing field",
)
async def update_field(
    field_in: FieldUpdate,
    id: uuid.UUID = Path(..., description="Unique Field UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FieldResponse:
    await form_service.assert_field_owner(db, id, current_user)
    return await form_service.update_field(db, id, field_in)


@router.delete(
    "/fields/{id}",
    summary="Remove a field from form",
)
async def remove_field(
    id: uuid.UUID = Path(..., description="Unique Field UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> dict:
    await form_service.assert_field_owner(db, id, current_user)
    return await form_service.remove_field(db, id)


@router.delete(
    "/forms/{form_id}/fields/{field_id}",
    summary="Remove field via nested route",
    include_in_schema=False,
)
async def remove_field_nested(
    field_id: uuid.UUID,
    form_id: uuid.UUID,
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> dict:
    await form_service.assert_field_owner(db, field_id, current_user, expected_form_id=form_id)
    return await form_service.remove_field(db, field_id)


@router.patch(
    "/forms/{id}/reorder-fields",
    response_model=FormDetailResponse,
    summary="Reorder fields sequence",
)
async def reorder_fields(
    reorder_in: FieldReorderRequest,
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FormDetailResponse:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    return await form_service.reorder_fields(db, id, reorder_in)


@router.post(
    "/forms/{id}/rules",
    response_model=ConditionalRuleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a conditional rule to a form",
)
async def create_conditional_rule(
    rule_in: ConditionalRuleCreate,
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> ConditionalRuleResponse:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    rule = await form_service.create_conditional_rule(db, id, rule_in)
    return ConditionalRuleResponse.model_validate(rule)


@router.get(
    "/forms/{id}/rules",
    response_model=List[ConditionalRuleResponse],
    summary="Get form conditional rules",
)
async def get_form_rules(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> List[ConditionalRuleResponse]:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    rules = await form_service.get_form_rules(db, id)
    return [ConditionalRuleResponse.model_validate(r) for r in rules]


@router.put(
    "/rules/{id}",
    response_model=ConditionalRuleResponse,
    summary="Update a conditional rule",
)
async def update_conditional_rule(
    rule_in: ConditionalRuleUpdate,
    id: uuid.UUID = Path(..., description="Unique Rule UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> ConditionalRuleResponse:
    await form_service.assert_rule_owner(db, id, current_user)
    rule = await form_service.update_conditional_rule(db, id, rule_in)
    return ConditionalRuleResponse.model_validate(rule)


@router.put(
    "/forms/{form_id}/rules/{rule_id}",
    response_model=ConditionalRuleResponse,
    summary="Update conditional rule via nested route",
    include_in_schema=False,
)
async def update_conditional_rule_nested(
    rule_in: ConditionalRuleUpdate,
    rule_id: uuid.UUID,
    form_id: uuid.UUID,
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> ConditionalRuleResponse:
    await form_service.assert_rule_owner(db, rule_id, current_user, expected_form_id=form_id)
    rule = await form_service.update_conditional_rule(db, rule_id, rule_in)
    return ConditionalRuleResponse.model_validate(rule)


@router.delete(
    "/rules/{id}",
    summary="Delete a conditional rule",
)
async def delete_conditional_rule(
    id: uuid.UUID = Path(..., description="Unique Rule UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> dict:
    await form_service.assert_rule_owner(db, id, current_user)
    return await form_service.delete_conditional_rule(db, id)


@router.delete(
    "/forms/{form_id}/rules/{rule_id}",
    summary="Delete conditional rule via nested route",
    include_in_schema=False,
)
async def delete_conditional_rule_nested(
    rule_id: uuid.UUID,
    form_id: uuid.UUID,
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> dict:
    await form_service.assert_rule_owner(db, rule_id, current_user, expected_form_id=form_id)
    return await form_service.delete_conditional_rule(db, rule_id)


@router.post(
    "/forms/{id}/publish",
    response_model=FormDetailResponse,
    summary="Publish a form",
)
async def publish_form(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FormDetailResponse:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    return await form_service.publish_form(db, id)


@router.post(
    "/forms/{id}/new-draft",
    response_model=FormDetailResponse,
    summary="Create a new draft version from published form",
)
async def create_new_draft(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FormDetailResponse:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    return await form_service.create_new_draft(db, id)


@router.get(
    "/forms/{id}/versions",
    response_model=List[FormVersionSummary],
    summary="Get form version history",
)
async def get_form_versions(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> List[FormVersionSummary]:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    return await form_service.get_form_versions(db, id)


@router.get(
    "/forms/{id}/versions/{version_id}",
    response_model=FormVersionDetailResponse,
    summary="Get read-only version snapshot",
)
async def get_form_version_detail(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    version_id: str = Path(..., description="Version UUID or version number (e.g. 1)"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FormVersionDetailResponse:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    return await form_service.get_version_detail(db, id, version_id)


@router.post(
    "/forms/{id}/generate-link",
    response_model=GenerateLinkResponse,
    summary="Generate public shareable form link",
)
async def generate_shareable_link(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> GenerateLinkResponse:
    await form_service.assert_form_owner_by_id(db, id, current_user)
    return await form_service.generate_shareable_link(db, id)


@router.get(
    "/forms/{id}/submissions",
    response_model=FormSubmissionsListResponse,
    summary="Get all respondent submissions for a form",
)
async def get_form_submissions(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FormSubmissionsListResponse:
    return await form_service.get_form_submissions(db, id, current_user)


@router.get(
    "/forms/{id}/analytics",
    response_model=FormAnalyticsResponse,
    summary="Get form analytics metrics and field distributions",
)
async def get_form_analytics(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    from_date: Optional[str] = Query(None, description="Filter start date (YYYY-MM-DD)"),
    to_date: Optional[str] = Query(None, description="Filter end date (YYYY-MM-DD)"),
    version_id: Optional[uuid.UUID] = Query(None, description="Filter by specific FormVersion UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FormAnalyticsResponse:
    return await analytics_service.get_form_analytics(
        db=db,
        form_id=id,
        current_user=current_user,
        from_date=from_date,
        to_date=to_date,
        version_id=version_id,
    )


@router.get(
    "/forms/{id}/responses",
    response_model=PaginatedResponsesResponse,
    summary="List paginated and filtered form responses",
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
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> PaginatedResponsesResponse:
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
        include_archived=include_archived,
    )
