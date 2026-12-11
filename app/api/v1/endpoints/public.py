"""
Public Form Access and Response Submission API Endpoints.

Implements Task 6 deliverables:
- Public unauthenticated form schema retrieval (sanitized with ZERO admin metadata)
- Availability validation (draft / archived / invalid links handled with distinct errors)
- Real database persistence for respondent submissions and response values
"""
from typing import Optional
from fastapi import APIRouter, Request, status, Path
from types import SimpleNamespace
from app.db.d1 import D1Database

from app.api.deps import DatabaseSession, OptionalCurrentUser
from app.schemas.form import (
    PublicFormResponse,
    PublicStartResponse,
    PublicSubmissionCreate,
    PublicSubmissionResponse,
)
from app.services.form_service import form_service

router = APIRouter(prefix="/public", tags=["Public Form Access & Submissions"])


@router.get(
    "/forms/{slug}",
    response_model=PublicFormResponse,
    summary="Retrieve public form by shareable slug",
    description="Public unauthenticated endpoint returning sanitized form questions and rules. Zero admin metadata is returned."
)
@router.get(
    "/{slug}",
    response_model=PublicFormResponse,
    summary="Retrieve public form (direct endpoint)",
    description="Public unauthenticated endpoint returning sanitized form questions and rules by slug or version ID."
)
async def get_public_form(
    slug: str = Path(..., description="Unique shareable form slug or version UUID"),
    db: D1Database = DatabaseSession
) -> PublicFormResponse:
    """
    Fetch public form schema by its unique URL slug.
    Validates form is published and not archived.
    """
    return await form_service.get_public_form_by_slug(db, slug)


@router.post(
    "/forms/{slug}/start",
    response_model=PublicStartResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Track public form session start",
    description="Creates an incomplete submission session with started_at timestamp for accurate completion rate metrics."
)
@router.post(
    "/{slug}/start",
    response_model=PublicStartResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Track public form session start (direct endpoint)",
    description="Creates an incomplete submission session with started_at timestamp."
)
async def start_public_form_session(
    slug: str,
    request: Request,
    db: D1Database = DatabaseSession,
    current_user: Optional[SimpleNamespace] = OptionalCurrentUser
) -> PublicStartResponse:
    """
    Record when a respondent opens a public form.
    """
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    submitted_by_id = current_user.id if current_user else None

    return await form_service.start_public_session(
        db=db,
        slug=slug,
        respondent_ip=client_ip,
        user_agent=user_agent,
        submitted_by_id=submitted_by_id
    )


@router.post(
    "/forms/{slug}/submit",
    response_model=PublicSubmissionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit form responses",
    description="Validates mandatory questions and persists real respondent records into PostgreSQL submissions and response_values tables."
)
@router.post(
    "/{slug}/submit",
    response_model=PublicSubmissionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit form responses (direct endpoint)",
    description="Validates mandatory questions and persists real respondent records into PostgreSQL submissions and response_values tables."
)
async def submit_form_response(
    slug: str,
    submission_in: PublicSubmissionCreate,
    request: Request,
    db: D1Database = DatabaseSession,
    current_user: Optional[SimpleNamespace] = OptionalCurrentUser
) -> PublicSubmissionResponse:
    """
    Persist respondent answers to the active form version.
    """
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    submitted_by_id = current_user.id if current_user else None

    return await form_service.submit_public_response(
        db=db,
        slug=slug,
        submission_in=submission_in,
        respondent_ip=client_ip,
        user_agent=user_agent,
        submitted_by_id=submitted_by_id
    )
