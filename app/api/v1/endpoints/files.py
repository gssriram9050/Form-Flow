"""
File Upload & Secure Signed Download Endpoints (Cloudflare D1 + Workers KV).
"""
import re
import uuid
from types import SimpleNamespace
from typing import Any, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, Response, UploadFile, status

from app.api.deps import CurrentUser, DatabaseSession, OptionalCurrentUser
from app.core.errors import AppAPIError
from app.core.kv import kv_get_bytes, kv_put_bytes
from app.core.rate_limit import check_rate_limit, get_client_ip
from app.core.security import create_file_download_token, decode_file_download_token
from app.db.d1 import D1Database, uploaded_file_from_row, utcnow_iso
from app.schemas.uploaded_file import FileDownloadTokenResponse, UploadedFileResponse

router = APIRouter(tags=["File Upload & Secure File Access"])

ALLOWED_EXTENSIONS = {"pdf", "doc", "docx", "jpg", "jpeg", "png"}
MAX_FILE_SIZE = 5 * 1024 * 1024


def sanitize_filename(name: str) -> str:
    base = name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].strip()
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "_", base)
    return clean or "uploaded_file"


async def _kv_put_bytes(kv_binding: Any, key: str, data: bytes) -> None:
    try:
        import js
        from workers.asgi import acquire_js_buffer

        with acquire_js_buffer(data) as js_buf:
            js_array = js.Uint8Array.new(js_buf)
        await kv_binding.put(key, js_array)
    except ImportError:
        await kv_binding.put(key, data)


async def _kv_get_bytes(kv_binding: Any, key: str) -> Optional[bytes]:
    arr_buf = await kv_binding.get(key, "arrayBuffer")
    if arr_buf is None:
        return None
    if type(arr_buf).__name__ in ("JsNull", "JsUndefined"):
        return None
    if isinstance(arr_buf, (bytes, bytearray)):
        return bytes(arr_buf)
    if hasattr(arr_buf, "to_bytes"):
        return arr_buf.to_bytes()
    import js

    return bytes(js.Uint8Array.new(arr_buf).to_py())


@router.post(
    "/upload",
    response_model=UploadedFileResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload respondent file attachment",
    description="Validates file type (pdf, doc, docx, jpg, png) and max 5 MB size. Saves file in Workers KV storage.",
)
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    form_id: Optional[uuid.UUID] = Form(None),
    db: D1Database = DatabaseSession,
    current_user: Optional[SimpleNamespace] = OptionalCurrentUser,
) -> UploadedFileResponse:
    client_ip = get_client_ip(request)
    ok, retry_after = await check_rate_limit(db, f"upload_ip:{client_ip}", 30, 15 * 60)
    if not ok:
        raise AppAPIError(
            status_code=429,
            code="rate_limit_exceeded",
            message="Too many file uploads from your network. Please try again later.",
            retry_after=retry_after,
        )

    if form_id is not None:
        form_row = await db.fetch_one("SELECT id, status, owner_id FROM forms WHERE id = ? LIMIT 1", str(form_id))
        if not form_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target form not found.")
        if form_row.get("status") == "archived":
            raise HTTPException(status_code=status.HTTP_410_GONE, detail="This form is archived.")
        if form_row.get("status") != "published":
            if (
                current_user is None
                or (str(form_row.get("owner_id")) != str(current_user.id) and not getattr(current_user, "is_admin", False))
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Cannot upload files to an unpublished form.",
                )

    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must include a filename.",
        )

    extension = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file type '.{extension}'. Allowed types: pdf, doc, docx, jpg, png",
        )

    content = await file.read()
    file_size = len(content)
    if file_size == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file cannot be empty.",
        )
    if file_size > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File size exceeds maximum allowed limit of 5 MB.",
        )

    env = request.scope.get("env")
    kv_uploads = getattr(env, "UPLOADS", None) if env is not None else None
    if kv_uploads is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Workers KV binding 'UPLOADS' is unavailable.",
        )

    file_id = str(uuid.uuid4())
    safe_original = sanitize_filename(file.filename)
    stored_name = f"{uuid.uuid4().hex[:6]}_{safe_original}"
    file_path = f"kv://{stored_name}"
    now = utcnow_iso()

    await kv_put_bytes(kv_uploads, stored_name, content)

    await db.execute(
        """
        INSERT INTO uploaded_files (
            id, original_name, stored_name, file_path, file_size,
            mime_type, uploaded_at, uploaded_by_id, form_id, submission_id,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
        """,
        file_id,
        file.filename,
        stored_name,
        file_path,
        file_size,
        file.content_type or "application/octet-stream",
        now,
        str(current_user.id) if current_user else None,
        str(form_id) if form_id else None,
        now,
        now,
    )

    row = await db.fetch_one("SELECT * FROM uploaded_files WHERE id = ?", file_id)
    record = uploaded_file_from_row(row)
    return UploadedFileResponse.model_validate(record)


@router.get(
    "/files/{file_id}",
    response_model=FileDownloadTokenResponse,
    summary="Authorize and generate secure temporary download token",
    description="Validates owner permissions and generates a 10-minute temporary signed download token.",
)
async def get_file_download_token(
    file_id: uuid.UUID,
    db: D1Database = DatabaseSession,
    current_user: SimpleNamespace = CurrentUser,
) -> FileDownloadTokenResponse:
    row = await db.fetch_one("SELECT * FROM uploaded_files WHERE id = ?", str(file_id))
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File '{file_id}' not found.",
        )

    file_record = uploaded_file_from_row(row)
    is_admin = getattr(current_user, "is_admin", False)

    if file_record.form_id is not None:
        form_row = await db.fetch_one(
            "SELECT owner_id FROM forms WHERE id = ?", str(file_record.form_id)
        )
        owner_id = form_row.get("owner_id") if form_row else None
        if not is_admin and (not owner_id or str(owner_id) != str(current_user.id)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this file.",
            )
    elif not is_admin and (
        not file_record.uploaded_by_id or str(file_record.uploaded_by_id) != str(current_user.id)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this file.",
        )

    token = create_file_download_token(file_record.id, expires_minutes=10)
    download_url = f"/api/v1/download?token={token}"

    return FileDownloadTokenResponse(
        id=file_record.id,
        original_name=file_record.original_name,
        download_url=download_url,
        token=token,
        expires_in_seconds=600,
    )


@router.get(
    "/download",
    summary="Download uploaded file using signed token",
    description="Streams file payload if a valid, unexpired 10-minute signed token is provided.",
)
async def download_file_by_token(
    request: Request,
    token: str = Query(..., description="10-minute signed download JWT token"),
    db: D1Database = DatabaseSession,
) -> Response:
    payload = decode_file_download_token(token)
    if not payload or not payload.get("file_id"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or expired download token. Download tokens are valid for 10 minutes.",
        )

    try:
        file_uuid = uuid.UUID(str(payload["file_id"]))
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed file ID encoded in token.",
        )

    row = await db.fetch_one("SELECT * FROM uploaded_files WHERE id = ?", str(file_uuid))
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File record no longer exists.",
        )

    file_record = uploaded_file_from_row(row)
    env = request.scope.get("env")
    kv_uploads = getattr(env, "UPLOADS", None) if env is not None else None
    if kv_uploads is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Workers KV binding 'UPLOADS' is unavailable.",
        )

    data = await kv_get_bytes(kv_uploads, file_record.stored_name)
    if data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File payload missing from storage.",
        )

    safe_disp_name = re.sub(r'[\r\n"\\]+', "_", file_record.original_name or "download")
    headers = {"Content-Disposition": f'attachment; filename="{safe_disp_name}"'}
    return Response(
        content=data,
        media_type=file_record.mime_type or "application/octet-stream",
        headers=headers,
    )
