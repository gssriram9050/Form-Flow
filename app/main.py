"""
Main Application Entry Point.

Initializes the FastAPI application, registers middleware (CORS), sets up lifecycle handlers,
mounts API routers, and defines the root welcoming endpoint.
"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator
from urllib.parse import urlsplit
from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from app.core.config import settings
from app.core.errors import AppAPIError, app_error_response
from app.core.runtime_env import reset_request_env, set_request_env
from app.api.v1.api import api_router
from app.api.v1.endpoints import auth as auth_endpoints

logger = logging.getLogger("formflow")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan manager for startup and shutdown logging."""
    logger.info("Starting %s (v%s) in %s mode", settings.APP_NAME, settings.APP_VERSION, settings.APP_ENV)
    logger.info("Database target: Cloudflare D1 (%s)", settings.DATABASE_NAME)
    yield
    logger.info("Shutting down %s cleanly", settings.APP_NAME)


# Create FastAPI application instance (public interactive docs disabled in production)
app = FastAPI(
    title="FormFlow",
    version=settings.APP_VERSION,
    description="Dynamic Workflow Automation & Digital Data Collection System",
    openapi_url=None,
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan
)


async def _render_404_response(request: Request, force_html: bool = False) -> Response:
    """Return branded 404 HTML for web/browser routes and clean JSON 404 for programmatic API requests."""
    path = request.url.path or "/"
    if not force_html and (path == "/api" or path.startswith("/api/") or path.startswith("/api/v1/")):
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    resp = await _fetch_static_asset(request, "/404.html")
    if resp.body and b"<html" in resp.body[:300].lower():
        headers = {
            k: v
            for k, v in resp.headers.items()
            if k.lower() not in ("content-length", "content-encoding")
        }
        return Response(
            content=resp.body,
            status_code=404,
            media_type="text/html; charset=utf-8",
            headers=headers,
        )
    return HTMLResponse(
        content="<!doctype html><html><body><h1>404 &mdash; This page doesn&rsquo;t exist</h1><p><a href='/'>Back to Home</a></p></body></html>",
        status_code=404,
    )


def _is_direct_browser_document_request(req_headers: dict[str, str]) -> bool:
    """Return True when a GET/HEAD request originates from a browser document tab."""
    sec_fetch_dest = req_headers.get("sec-fetch-dest", "").strip().lower()
    if sec_fetch_dest == "document":
        return True
    accept = req_headers.get("accept", "").lower()
    if "text/html" in accept:
        json_idx = accept.find("application/json")
        html_idx = accept.find("text/html")
        if json_idx == -1 or html_idx < json_idx:
            return True
    return False


@app.exception_handler(StarletteHTTPException)
async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> Response:
    if exc.status_code == 404:
        return await _render_404_response(request)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(AppAPIError)
async def handle_app_api_error(request: Request, exc: AppAPIError) -> JSONResponse:
    return app_error_response(exc)


def _get_allowed_origins() -> set[str]:
    base = settings.APP_BASE_URL
    parsed = urlsplit(base)
    allowed: set[str] = set()
    if parsed.scheme and parsed.netloc:
        allowed.add(f"{parsed.scheme}://{parsed.netloc}")
    if parsed.hostname in ("127.0.0.1", "localhost"):
        allowed.update(
            {
                "http://127.0.0.1:8787",
                "http://localhost:8787",
                "http://127.0.0.1:8000",
                "http://localhost:8000",
            }
        )
    return allowed


def _security_csp_for_path(path: str) -> str:
    return (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data: blob: https:; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )


class SecurityAndCORSMiddleware:
    """Enforces strict Origin CORS allowlist and attaches security response headers."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = (scope.get("method") or "GET").upper()
        req_headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in (scope.get("headers") or [])
        }
        origin = req_headers.get("origin")
        allowed_origins = _get_allowed_origins()
        origin_allowed = bool(origin and origin in allowed_origins)
        csp = _security_csp_for_path(path)

        if method == "OPTIONS" and origin:
            if not origin_allowed:
                resp = JSONResponse(
                    status_code=403,
                    content={
                        "ok": False,
                        "code": "cors_origin_denied",
                        "message": "Origin is not permitted by CORS policy.",
                        "retry_after": None,
                    },
                    headers={
                        "Vary": "Origin",
                        "X-Content-Type-Options": "nosniff",
                        "X-Frame-Options": "DENY",
                        "Referrer-Policy": "strict-origin-when-cross-origin",
                        "Content-Security-Policy": csp,
                    },
                )
                await resp(scope, receive, send)
                return

            preflight_headers = {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Credentials": "true",
                "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "Authorization, Content-Type",
                "Access-Control-Max-Age": "600",
                "Vary": "Origin",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "strict-origin-when-cross-origin",
                "Content-Security-Policy": csp,
            }
            resp = Response(status_code=204, headers=preflight_headers)
            await resp(scope, receive, send)
            return

        async def send_with_security_headers(message):
            if message.get("type") == "http.response.start":
                headers_list = list(message.get("headers") or [])
                existing_keys = {k.lower() for k, _ in headers_list}

                def _add_header(name: bytes, value: str) -> None:
                    if name.lower() not in existing_keys:
                        headers_list.append((name, value.encode("latin-1")))
                        existing_keys.add(name.lower())

                _add_header(b"vary", "Origin")
                if origin_allowed and origin:
                    _add_header(b"access-control-allow-origin", origin)
                    _add_header(b"access-control-allow-credentials", "true")
                _add_header(b"x-content-type-options", "nosniff")
                _add_header(b"x-frame-options", "DENY")
                _add_header(b"referrer-policy", "strict-origin-when-cross-origin")
                _add_header(b"permissions-policy", "camera=(), microphone=(), geolocation=()")
                _add_header(b"content-security-policy", csp)
                message["headers"] = headers_list
            await send(message)

        normalized_path = path.rstrip("/") or "/"
        query_bytes = scope.get("query_string") or b""

        # Safe fallback when Google OAuth callback is visited manually with zero query params
        if (
            method in ("GET", "HEAD")
            and normalized_path
            in (
                "/api/auth/google/callback",
                "/api/v1/auth/google/callback",
                "/auth/google/callback",
            )
            and not query_bytes
        ):
            redirect_resp = RedirectResponse(url="/", status_code=302)
            await redirect_resp(scope, receive, send_with_security_headers)
            return

        # Return branded 404 HTML instead of raw JSON on direct browser tab visits to API routes
        is_oauth_route = normalized_path in (
            "/api/auth/google",
            "/api/v1/auth/google",
            "/auth/google",
            "/api/auth/google/callback",
            "/api/v1/auth/google/callback",
            "/auth/google/callback",
        )
        is_signed_download = (
            normalized_path in ("/api/v1/download", "/api/download", "/download")
            and b"token=" in query_bytes
        )
        is_api_route = (
            normalized_path == "/api"
            or normalized_path.startswith("/api/")
            or normalized_path == "/health"
            or normalized_path.startswith("/health/")
            or normalized_path == "/files"
            or normalized_path.startswith("/files/")
            or normalized_path == "/download"
        )
        if (
            method in ("GET", "HEAD")
            and is_api_route
            and not is_oauth_route
            and not is_signed_download
            and _is_direct_browser_document_request(req_headers)
        ):
            resp_404 = await _render_404_response(Request(scope, receive), force_html=True)
            await resp_404(scope, receive, send_with_security_headers)
            return

        await self.app(scope, receive, send_with_security_headers)


class WorkerEnvMiddleware:
    """Pure ASGI middleware that binds request.scope['env'] per request without BaseHTTPMiddleware overhead."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            token = set_request_env(scope.get("env"))
            try:
                await self.app(scope, receive, send)
            finally:
                reset_request_env(token)
        else:
            await self.app(scope, receive, send)


app.add_middleware(SecurityAndCORSMiddleware)
app.add_middleware(WorkerEnvMiddleware)


_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def _guess_static_media_type(clean_path: str) -> str:
    lower = clean_path.lower()
    if lower == "/" or lower.endswith(".html"):
        return "text/html; charset=utf-8"
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".svg"):
        return "image/svg+xml"
    if lower.endswith(".ico"):
        return "image/x-icon"
    return "application/octet-stream"


async def _fetch_static_asset(request: Request, asset_path: str) -> Response:
    clean_path = "/" if asset_path in ("", "/", "/index.html") else (
        asset_path if asset_path.startswith("/") else f"/{asset_path}"
    )
    env = request.scope.get("env")
    assets = getattr(env, "ASSETS", None) if env is not None else None
    if assets is None:
        rel_name = "index.html" if clean_path == "/" else clean_path.lstrip("/")
        try:
            candidate = (_FRONTEND_DIR / rel_name).resolve()
            frontend_root = _FRONTEND_DIR.resolve()
            if frontend_root not in candidate.parents and candidate != frontend_root:
                return Response(content="Not found.", status_code=404)
            if not candidate.is_file():
                return Response(content="Not found.", status_code=404)
            return Response(
                content=candidate.read_bytes(),
                status_code=200,
                media_type=_guess_static_media_type(clean_path),
            )
        except Exception:
            return Response(content="Static assets binding unavailable.", status_code=503)

    base_origin = f"{request.url.scheme or 'https'}://{request.url.netloc or 'assets.local'}"
    resp = await assets.fetch(f"{base_origin}{clean_path}")
    for _ in range(3):
        if int(resp.status) not in (301, 302, 307, 308):
            break
        loc = resp.headers.get("location")
        if not loc or type(loc).__name__ in ("JsNull", "JsUndefined"):
            break
        loc_str = str(loc)
        next_url = loc_str if loc_str.startswith("http") else f"{base_origin}{loc_str}"
        resp = await assets.fetch(next_url)

    arr_buf = await resp.arrayBuffer()
    if isinstance(arr_buf, (bytes, bytearray)):
        body = bytes(arr_buf)
    elif hasattr(arr_buf, "to_bytes"):
        body = arr_buf.to_bytes()
    else:
        import js

        body = bytes(js.Uint8Array.new(arr_buf).to_py())

    ct_raw = resp.headers.get("content-type")
    content_type = (
        None
        if (ct_raw is None or type(ct_raw).__name__ in ("JsNull", "JsUndefined"))
        else str(ct_raw)
    )
    if not content_type:
        content_type = _guess_static_media_type(clean_path)

    return Response(content=body, status_code=int(resp.status), media_type=content_type)


@app.get("/", include_in_schema=False)
async def serve_public_home(request: Request) -> Response:
    return await _fetch_static_asset(request, "/home.html")


@app.get("/privacy", include_in_schema=False)
async def serve_privacy_policy(request: Request) -> Response:
    return await _fetch_static_asset(request, "/privacy.html")


@app.get("/privacy/", include_in_schema=False)
async def redirect_privacy_trailing_slash() -> RedirectResponse:
    return RedirectResponse(url="/privacy", status_code=301)


@app.get("/terms", include_in_schema=False)
async def serve_terms_of_service(request: Request) -> Response:
    return await _fetch_static_asset(request, "/terms.html")


@app.get("/terms/", include_in_schema=False)
async def redirect_terms_trailing_slash() -> RedirectResponse:
    return RedirectResponse(url="/terms", status_code=301)


@app.get("/logo.png", include_in_schema=False)
async def serve_logo_png(request: Request) -> Response:
    return await _fetch_static_asset(request, "/logo.png")


@app.get("/login", include_in_schema=False)
async def serve_login_page(request: Request) -> Response:
    return await _fetch_static_asset(request, "/")


@app.get("/login/", include_in_schema=False)
async def redirect_login_trailing_slash(request: Request) -> RedirectResponse:
    qs = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(url=f"/login{qs}", status_code=301)


@app.get("/app", include_in_schema=False)
async def serve_app_root(request: Request) -> Response:
    return await _fetch_static_asset(request, "/")


@app.get("/app/", include_in_schema=False)
async def redirect_app_trailing_slash(request: Request) -> RedirectResponse:
    qs = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(url=f"/app{qs}", status_code=301)


@app.get("/app/{asset_path:path}", include_in_schema=False)
async def serve_app_asset(asset_path: str, request: Request) -> Response:
    resp = await _fetch_static_asset(request, f"/{asset_path}")
    if resp.status_code == 404:
        return await _render_404_response(request, force_html=True)
    return resp


@app.get("/docs", include_in_schema=False)
@app.get("/docs/{subpath:path}", include_in_schema=False)
@app.get("/redoc", include_in_schema=False)
@app.get("/redoc/{subpath:path}", include_in_schema=False)
@app.get("/openapi.json", include_in_schema=False)
@app.get("/dev", include_in_schema=False)
@app.get("/dev/{subpath:path}", include_in_schema=False)
@app.get("/home", include_in_schema=False)
@app.get("/home.html", include_in_schema=False)
@app.get("/index", include_in_schema=False)
@app.get("/index.html", include_in_schema=False)
@app.get("/404", include_in_schema=False)
@app.get("/404.html", include_in_schema=False)
async def restrict_internal_routes(request: Request) -> Response:
    return await _render_404_response(request, force_html=True)


@app.get("/favicon.ico", include_in_schema=False)
async def serve_favicon(request: Request) -> Response:
    """Serve the official FormFlow PNG logo for /favicon.ico requests."""
    resp = await _fetch_static_asset(request, "/logo.png")
    if resp.status_code == 200:
        return resp
    return Response(status_code=204)


@app.get("/public/{slug}", include_in_schema=False)
async def serve_public_form_page(slug: str, request: Request):
    """Serve the public form page for direct clean URLs, or JSON schema if requested by API clients."""
    accept = request.headers.get("accept", "")
    if "text/html" not in accept and "application/json" in accept:
        from app.db.d1 import D1Database
        from app.services.form_service import form_service

        env = request.scope.get("env")
        return await form_service.get_public_form_by_slug(D1Database(env.DB), slug)

    return await _fetch_static_asset(request, "/")


# Mount API v1 router under /api/v1, /api/auth for clean auth paths, and root fallback
app.include_router(api_router, prefix=settings.API_V1_STR)
app.include_router(auth_endpoints.router, prefix="/api", include_in_schema=False)
app.include_router(api_router, prefix="", include_in_schema=False)



@app.get("/api/info", tags=["Root"])
def root_status():
    """
    Root status endpoint providing welcome metadata and fast navigation links.
    """
    return {
        "project": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
        "status": "online",
        "web_application": "/app",
        "health_checks": {
            "app_health": f"{settings.API_V1_STR}/health",
            "db_health": f"{settings.API_V1_STR}/health/db"
        }
    }
