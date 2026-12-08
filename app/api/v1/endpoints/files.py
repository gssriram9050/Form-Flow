"""
File Upload Management and Secure File Access API Endpoints.
"""
import re
import uuid
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import DatabaseSession, OptionalCurrentUser
from app.core.security import create_file_download_token, decode_file_download_token
from app.models.user import User
from app.models.form import Form as FormModel
from app.models.uploaded_file import UploadedFile
from app.schemas.uploaded_file import UploadedFileResponse, FileDownloadTokenResponse

router = APIRouter(tags=["File Upload & Secure File Access"])

# Configuration constants per specification
ALLOWED_EXTENSIONS = {"pdf", "doc", "docx", "jpg", "jpeg", "png"}
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB in bytes
BASE_DIR = Path(__file__).resolve().parents[4]
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def sanitize_filename(name: str) -> str:
    """Sanitize original filename to prevent directory traversal or special character issues."""
    clean = re.sub(r"[^\w\-.]", "_", name.strip())
    return clean or "uploaded_file"


@router.post(
    "/upload",
    response_model=UploadedFileResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload respondent file attachment",
    description="Validates file type (pdf, doc, docx, jpg, png) and max 5 MB size. Saves file in uploads/ storage."
)
async def upload_file(
    file: UploadFile = File(...),
    form_id: Optional[uuid.UUID] = Form(None),
    db: Session = DatabaseSession,
    current_user: Optional[User] = OptionalCurrentUser
) -> UploadedFileResponse:
    """
    Handle single file upload with validation and local disk persistence.
    """
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No filename provided in upload payload."
        )

    clean_orig_name = sanitize_filename(file.filename)
    extension = clean_orig_name.rsplit(".", 1)[-1].lower() if "." in clean_orig_name else ""

    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file type '.{extension}'. Allowed types: pdf, doc, docx, jpg, png"
        )

    # Read content to check file size
    content = await file.read()
    file_size = len(content)

    if file_size > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File size exceeds maximum allowed limit of 5 MB."
        )

    if file_size == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file cannot be empty (0 bytes)."
        )

    # Generate unique obfuscated filename: e.g. a82k91_resume.pdf per specification
    prefix = uuid.uuid4().hex[:6]
    stored_name = f"{prefix}_{clean_orig_name}"
    disk_path = UPLOAD_DIR / stored_name

    # Write file securely to disk
    with open(disk_path, "wb") as f_out:
        f_out.write(content)

    # Relative storage path
    rel_path = f"uploads/{stored_name}"

    # Record metadata in database
    uploaded_record = UploadedFile(
        original_name=clean_orig_name,
        stored_name=stored_name,
        file_path=rel_path,
        file_size=file_size,
        mime_type=file.content_type or "application/octet-stream",
        uploaded_by_id=current_user.id if current_user else None,
        form_id=form_id
    )
    db.add(uploaded_record)
    db.commit()
    db.refresh(uploaded_record)

    return uploaded_record


@router.get(
    "/files/{file_id}",
    response_model=FileDownloadTokenResponse,
    summary="Authorize and generate secure temporary download token",
    description="Validates owner permissions and generates a 10-minute temporary signed download token."
)
def get_file_download_token(
    file_id: uuid.UUID,
    db: Session = DatabaseSession,
    current_user: Optional[User] = OptionalCurrentUser
) -> FileDownloadTokenResponse:
    """
    Verify access authorization and issue 10-minute temporary signed download token.
    """
    file_record = db.get(UploadedFile, file_id)
    if not file_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File with ID '{file_id}' not found."
        )

    # Permission check: If file linked to a form with an owner
    if file_record.form_id:
        form = db.get(FormModel, file_record.form_id)
        if form and form.created_by:
            if not current_user:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication credentials required to access files from this form."
                )
            if form.created_by != current_user.id and not getattr(current_user, "is_superuser", False):
                if file_record.uploaded_by_id != current_user.id:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="You do not have permission to access files from this form."
                    )

    # Generate 10-minute signed token
    token = create_file_download_token(file_record.id, expires_minutes=10)
    download_url = f"/api/v1/download?token={token}"

    return FileDownloadTokenResponse(
        id=file_record.id,
        original_name=file_record.original_name,
        download_url=download_url,
        token=token,
        expires_in_seconds=600
    )


@router.get(
    "/download",
    summary="Download uploaded file using signed token",
    description="Streams file payload if a valid, unexpired 10-minute signed token is provided."
)
def download_file_by_token(
    token: str = Query(..., description="10-minute signed download JWT token"),
    db: Session = DatabaseSession
):
    """
    Stream uploaded file using valid temporary signed token.
    """
    payload = decode_file_download_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or expired download token. Download tokens are valid for 10 minutes."
        )

    file_id_str = payload.get("file_id")
    try:
        file_uuid = uuid.UUID(file_id_str)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed file ID encoded in token."
        )

    file_record = db.get(UploadedFile, file_uuid)
    if not file_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Requested file does not exist."
        )

    disk_path = UPLOAD_DIR / file_record.stored_name
    if not disk_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File content not found on server storage."
        )

    return FileResponse(
        path=str(disk_path),
        filename=file_record.original_name,
        media_type=file_record.mime_type or "application/octet-stream"
    )
