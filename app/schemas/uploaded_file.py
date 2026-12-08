"""
Uploaded File Schemas.

Pydantic models for file upload handling, metadata responses,
and secure signed download token generation.
"""
import uuid
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict


class UploadedFileResponse(BaseModel):
    """Metadata response returned after successful file upload."""
    id: uuid.UUID
    original_name: str
    stored_name: str
    file_path: str
    file_size: int
    mime_type: Optional[str] = None
    uploaded_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FileDownloadTokenResponse(BaseModel):
    """Temporary signed download link response."""
    id: uuid.UUID
    original_name: str
    download_url: str
    token: str
    expires_in_seconds: int = 600
