"""Plain-English structured JSON error helpers."""
from typing import Any, Dict, Optional
from fastapi.responses import JSONResponse


class AppAPIError(Exception):
    """Structured API error returning { ok: false, code, message, retry_after }."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        retry_after: Optional[int] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.headers = dict(headers) if headers else {}


def build_error_payload(
    code: str,
    message: str,
    retry_after: Optional[int] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "ok": False,
        "code": code,
        "message": message,
        "retry_after": retry_after,
    }
    return payload


def app_error_response(exc: AppAPIError) -> JSONResponse:
    headers = dict(exc.headers)
    if exc.retry_after is not None and "Retry-After" not in headers:
        headers["Retry-After"] = str(max(1, int(exc.retry_after)))
    return JSONResponse(
        status_code=exc.status_code,
        content=build_error_payload(exc.code, exc.message, exc.retry_after),
        headers=headers or None,
    )
