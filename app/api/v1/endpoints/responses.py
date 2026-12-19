"""
Response Export (CSV/JSON) and Response Management API Endpoints.

Implements Milestone 3 Task 3 deliverables:
- GET /forms/{id}/export/csv: Downloadable responses.csv using actual field labels
- GET /forms/{id}/export/json: Downloadable responses.json array
- GET /responses/{id}: Individual response detail view
- POST /forms/{id}/responses/bulk-delete & DELETE /responses: Bulk delete with audit logging
- PATCH /forms/{id}/retention & POST /forms/{id}/retention/apply: Retention policy & auto-archiving
"""
import uuid
from typing import Optional
from fastapi import APIRouter, Body, Path, Query, Response
from types import SimpleNamespace
from app.db.postgres import PostgresDatabase

from app.api.deps import DatabaseSession, CurrentUser
from app.schemas.analytics import (
    ResponseDetailResponse,
    BulkDeleteResponsesRequest,
    BulkDeleteResponsesResult,
    RetentionPolicyUpdate,
    RetentionApplyRequest,
    RetentionPolicyResponse,
    RetentionApplyResult,
)
from app.services.response_management_service import response_management_service

router = APIRouter(tags=["Response Export & Management"])


# -----------------------------------------------------------------------------
# 1. CSV Export API (GET /forms/{id}/export/csv)
# -----------------------------------------------------------------------------
@router.get(
    "/forms/{id}/export/csv",
    summary="Export form responses as CSV",
    description="Exports collected responses as a downloadable responses.csv file using actual form field labels as headers."
)
async def export_responses_csv(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    version_id: Optional[uuid.UUID] = Query(None, description="Optional FormVersion UUID filter"),
    include_archived: bool = Query(False, description="Include retention-archived responses"),
    status: Optional[str] = Query("completed", description="Filter export status: completed, all, incomplete"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser
) -> Response:
    """Generate and return downloadable responses.csv."""
    csv_text = await response_management_service.export_csv(
        db=db,
        form_id=id,
        current_user=current_user,
        version_id=version_id,
        include_archived=include_archived,
        status_filter=status,
    )
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="responses.csv"'}
    )


# -----------------------------------------------------------------------------
# 2. JSON Export API (GET /forms/{id}/export/json)
# -----------------------------------------------------------------------------
@router.get(
    "/forms/{id}/export/json",
    summary="Export form responses as JSON",
    description="Exports collected responses as a downloadable responses.json file."
)
async def export_responses_json(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    version_id: Optional[uuid.UUID] = Query(None, description="Optional FormVersion UUID filter"),
    include_archived: bool = Query(False, description="Include retention-archived responses"),
    status: Optional[str] = Query("completed", description="Filter export status: completed, all, incomplete"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser
) -> Response:
    """Generate and return downloadable responses.json."""
    json_text = await response_management_service.export_json(
        db=db,
        form_id=id,
        current_user=current_user,
        version_id=version_id,
        include_archived=include_archived,
        status_filter=status,
    )
    return Response(
        content=json_text,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="responses.json"'}
    )


# -----------------------------------------------------------------------------
# 3. Individual Response View API (GET /responses/{id})
# -----------------------------------------------------------------------------
@router.get(
    "/responses/{id}",
    response_model=ResponseDetailResponse,
    summary="Get individual response details",
    description="Fetches complete metadata and all submitted field answers for a single response."
)
async def get_response_detail(
    id: str = Path(..., description="Submission UUID or human-readable Response ID (e.g. RESP-...)"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser
) -> ResponseDetailResponse:
    """Retrieve complete single-response details for an owned form."""
    return await response_management_service.get_response_detail(
        db=db,
        response_identifier=id,
        current_user=current_user,
    )


# -----------------------------------------------------------------------------
# 4. Bulk Delete Responses with Audit Logging
# -----------------------------------------------------------------------------
@router.post(
    "/forms/{id}/responses/bulk-delete",
    response_model=BulkDeleteResponsesResult,
    summary="Bulk delete selected responses for a form",
    description="Deletes selected responses belonging to the owner's form and writes an audit_logs entry."
)
async def bulk_delete_form_responses(
    payload: BulkDeleteResponsesRequest,
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser
) -> BulkDeleteResponsesResult:
    """Delete multiple selected responses scoped to a form and log the action."""
    return await response_management_service.bulk_delete_responses(
        db=db,
        response_ids=payload.response_ids,
        current_user=current_user,
        form_id=id,
    )


@router.delete(
    "/responses",
    response_model=BulkDeleteResponsesResult,
    summary="Bulk delete selected responses",
    description="Deletes multiple selected responses belonging to forms owned by the authenticated user and logs the deletion."
)
async def bulk_delete_responses(
    payload: BulkDeleteResponsesRequest = Body(...),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser
) -> BulkDeleteResponsesResult:
    """Delete multiple selected responses and record an audit log entry."""
    return await response_management_service.bulk_delete_responses(
        db=db,
        response_ids=payload.response_ids,
        current_user=current_user,
        form_id=None,
    )


# -----------------------------------------------------------------------------
# 5. Response Retention & Auto-Archive Policy
# -----------------------------------------------------------------------------
@router.patch(
    "/forms/{id}/retention",
    response_model=RetentionPolicyResponse,
    summary="Update form response retention policy",
    description="Sets retention_days on the form to control auto-archiving age threshold."
)
async def update_form_retention_policy(
    payload: RetentionPolicyUpdate,
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser
) -> RetentionPolicyResponse:
    """Update retention_days setting on the owner's form."""
    return await response_management_service.update_retention_policy(
        db=db,
        form_id=id,
        retention_days=payload.retention_days,
        current_user=current_user,
    )


@router.post(
    "/forms/{id}/retention/apply",
    response_model=RetentionApplyResult,
    summary="Apply retention policy and auto-archive old responses",
    description="Archives responses older than retention_days and records the archival action in audit_logs."
)
async def apply_form_retention_policy(
    id: uuid.UUID = Path(..., description="Unique Form UUID"),
    payload: Optional[RetentionApplyRequest] = Body(None),
    db: PostgresDatabase = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser
) -> RetentionApplyResult:
    """Auto-archive responses older than retention_days and persist an audit log."""
    override_days = payload.retention_days if payload else None
    return await response_management_service.apply_retention_policy(
        db=db,
        form_id=id,
        current_user=current_user,
        override_days=override_days,
    )
