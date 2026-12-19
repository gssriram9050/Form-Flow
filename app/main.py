"""
Main Application Entry Point (Render FastAPI + Neon PostgreSQL).

Initializes the FastAPI application, manages the asyncpg connection pool,
enforces CORS and security headers, disables public interactive docs, and
mounts API routers plus local static frontend fallbacks.
"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.api import api_router
from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import settings
from app.core.errors import AppAPIError, app_error_response
from app.db.postgres import PostgresDatabase, create_postgres_pool

logger = logging.getLogger("formflow")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan manager for asyncpg pool setup and shutdown."""
    logger.info("Starting %s (v%s) in %s mode", settings.APP_NAME, settings.APP_VERSION, settings.APP_ENV)
    pool = None
    if settings.DATABASE_RUNTIME_URL:
        pool = await create_postgres_pool(settings.DATABASE_RUNTIME_URL)
        logger.info("Database target: Neon PostgreSQL (%s)", settings.DATABASE_NAME)
    app.state.db_pool = pool
    try:
        yield
    finally:
        if pool is not None:
            await pool.close()
        app.state.db_pool = None
        logger.info("Shutting down %s cleanly", settings.APP_NAME)


app = FastAPI(
    title="FormFlow",
    version=settings.APP_VERSION,
    description="Dynamic Workflow Automation & Digital Data Collection System",
    openapi_url=None,
    docs_url=None,
    redoc_url=None,
    lifespan=lifespan,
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
    allowed: set[str] = set()
    for raw_url in (settings.APP_BASE_URL, settings.APP_FRONTEND_ORIGIN, *settings.CORS_ALLOWED_ORIGINS):
        parsed = urlsplit(raw_url)
        if parsed.scheme and parsed.netloc:
            allowed.add(f"{parsed.scheme}://{parsed.netloc}")
    base_host = urlsplit(settings.APP_BASE_URL).hostname
    fe_host = urlsplit(settings.APP_FRONTEND_ORIGIN).hostname
    if base_host in ("127.0.0.1", "localhost") or fe_host in ("127.0.0.1", "localhost"):
        allowed.update(
            {
                "http://127.0.0.1:5500",
                "http://localhost:5500",
                "http://127.0.0.1:8000",
                "http://localhost:8000",
                "http://127.0.0.1:3000",
                "http://localhost:3000",
                "http://127.0.0.1:8787",
                "http://localhost:8787",
            }
        )
    return allowed


def _security_csp_for_path(path: str) -> str:
    extra_origins = " ".join(sorted(_get_allowed_origins()))
    connect_sources = f"'self' {extra_origins}".strip()
    form_sources = f"'self' {extra_origins}".strip()
    return (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data: blob: https:; "
        f"connect-src {connect_sources}; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        f"form-action {form_sources}"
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
            redirect_resp = RedirectResponse(url=settings.APP_FRONTEND_URL or "/app", status_code=302)
            await redirect_resp(scope, receive, send_with_security_headers)
            return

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
        is_avatar_route = normalized_path.startswith("/api/auth/avatar/") or normalized_path.startswith(
            "/api/v1/auth/avatar/"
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
            and not is_avatar_route
            and _is_direct_browser_document_request(req_headers)
        ):
            resp_404 = await _render_404_response(Request(scope, receive), force_html=True)
            await resp_404(scope, receive, send_with_security_headers)
            return

        response_started = False

        async def guarded_send(message):
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send_with_security_headers(message)

        try:
            await self.app(scope, receive, guarded_send)
        except Exception:
            logger.exception("Unhandled exception while serving %s %s", method, path)
            if response_started:
                raise
            err_resp = JSONResponse(
                status_code=500,
                content={
                    "ok": False,
                    "code": "internal_server_error",
                    "message": "Internal server error.",
                    "retry_after": None,
                },
            )
            await err_resp(scope, receive, send_with_security_headers)


app.add_middleware(SecurityAndCORSMiddleware)

_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def _guess_static_media_type(clean_path: str) -> str:
    lower = clean_path.lower()
    if lower == "/" or lower.endswith(".html"):
        return "text/html; charset=utf-8"
    if lower.endswith(".js"):
        return "application/javascript; charset=utf-8"
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".svg"):
        return "image/svg+xml"
    if lower.endswith(".ico"):
        return "image/x-icon"
    return "application/octet-stream"


async def _fetch_static_asset(request: Request, asset_path: str) -> Response:
    clean_path = "/" if asset_path in ("", "/") else (
        asset_path if asset_path.startswith("/") else f"/{asset_path}"
    )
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
        return Response(content="Static assets unavailable.", status_code=503)


def _should_redirect_to_external_frontend(request: Request) -> bool:
    """Return True when the configured frontend lives on a different origin (e.g., Cloudflare -> Render)."""
    fe_origin = settings.APP_FRONTEND_ORIGIN
    if not fe_origin:
        return False
    fe_netloc = urlsplit(fe_origin).netloc.lower()
    req_host = (request.headers.get("host") or request.url.netloc or "").lower()
    if req_host and fe_netloc:
        return fe_netloc != req_host
    return urlsplit(settings.APP_BASE_URL).netloc.lower() != fe_netloc


def _external_frontend_url(target_path: str, request: Request) -> str:
    base = (settings.APP_FRONTEND_ORIGIN or "").rstrip("/")
    qs = f"?{request.url.query}" if request.url.query else ""
    return f"{base}{target_path}{qs}"


@app.get("/", include_in_schema=False)
async def serve_public_home(request: Request) -> Response:
    if _should_redirect_to_external_frontend(request):
        return RedirectResponse(url=_external_frontend_url("/", request), status_code=302)
    return await _fetch_static_asset(request, "/index.html")


@app.get("/config.js", include_in_schema=False)
async def serve_config_js(request: Request) -> Response:
    return await _fetch_static_asset(request, "/config.js")


@app.get("/wakeup.js", include_in_schema=False)
async def serve_wakeup_js(request: Request) -> Response:
    return await _fetch_static_asset(request, "/wakeup.js")


@app.get("/privacy", include_in_schema=False)
async def serve_privacy_policy(request: Request) -> Response:
    if _should_redirect_to_external_frontend(request):
        return RedirectResponse(url=_external_frontend_url("/privacy", request), status_code=302)
    return await _fetch_static_asset(request, "/privacy.html")


@app.get("/privacy/", include_in_schema=False)
async def redirect_privacy_trailing_slash(request: Request) -> RedirectResponse:
    if _should_redirect_to_external_frontend(request):
        return RedirectResponse(url=_external_frontend_url("/privacy", request), status_code=302)
    return RedirectResponse(url="/privacy", status_code=301)


@app.get("/terms", include_in_schema=False)
async def serve_terms_of_service(request: Request) -> Response:
    if _should_redirect_to_external_frontend(request):
        return RedirectResponse(url=_external_frontend_url("/terms", request), status_code=302)
    return await _fetch_static_asset(request, "/terms.html")


@app.get("/terms/", include_in_schema=False)
async def redirect_terms_trailing_slash(request: Request) -> RedirectResponse:
    if _should_redirect_to_external_frontend(request):
        return RedirectResponse(url=_external_frontend_url("/terms", request), status_code=302)
    return RedirectResponse(url="/terms", status_code=301)


@app.get("/logo.png", include_in_schema=False)
async def serve_logo_png(request: Request) -> Response:
    return await _fetch_static_asset(request, "/logo.png")


@app.get("/logo.svg", include_in_schema=False)
async def serve_logo_svg(request: Request) -> Response:
    return await _fetch_static_asset(request, "/logo.svg")


@app.get("/login", include_in_schema=False)
async def serve_login_page(request: Request) -> Response:
    if _should_redirect_to_external_frontend(request):
        return RedirectResponse(url=_external_frontend_url("/app", request), status_code=302)
    return await _fetch_static_asset(request, "/app.html")


@app.get("/login/", include_in_schema=False)
async def redirect_login_trailing_slash(request: Request) -> RedirectResponse:
    if _should_redirect_to_external_frontend(request):
        return RedirectResponse(url=_external_frontend_url("/app", request), status_code=302)
    qs = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(url=f"/login{qs}", status_code=301)


@app.get("/app", include_in_schema=False)
async def serve_app_root(request: Request) -> Response:
    if _should_redirect_to_external_frontend(request):
        return RedirectResponse(url=_external_frontend_url("/app", request), status_code=302)
    return await _fetch_static_asset(request, "/app.html")


@app.get("/app/", include_in_schema=False)
async def redirect_app_trailing_slash(request: Request) -> RedirectResponse:
    if _should_redirect_to_external_frontend(request):
        return RedirectResponse(url=_external_frontend_url("/app", request), status_code=302)
    qs = f"?{request.url.query}" if request.url.query else ""
    return RedirectResponse(url=f"/app{qs}", status_code=301)


@app.get("/app/{asset_path:path}", include_in_schema=False)
async def serve_app_asset(asset_path: str, request: Request) -> Response:
    if _should_redirect_to_external_frontend(request):
        return RedirectResponse(url=_external_frontend_url("/app", request), status_code=302)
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
@app.get("/app.html", include_in_schema=False)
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
    """Serve JSON schema for API clients, or redirect browser hits to Cloudflare /app?public={slug}."""
    accept = request.headers.get("accept", "")
    if "text/html" not in accept and "application/json" in accept:
        from app.services.form_service import form_service

        pool = getattr(request.app.state, "db_pool", None)
        if pool is None:
            raise HTTPException(status_code=503, detail="Database connection pool is unavailable.")
        return await form_service.get_public_form_by_slug(PostgresDatabase(pool), slug)

    if _should_redirect_to_external_frontend(request):
        target = f"{settings.APP_FRONTEND_URL}?public={quote(slug)}"
        return RedirectResponse(url=target, status_code=302)
    return await _fetch_static_asset(request, "/app.html")


# Mount API v1 router under /api/v1, /api/auth for clean auth paths, and root fallback
app.include_router(api_router, prefix=settings.API_V1_STR)
app.include_router(auth_endpoints.router, prefix="/api", include_in_schema=False)
app.include_router(api_router, prefix="", include_in_schema=False)


@app.get("/api/info", tags=["Root"])
def root_status():
    """Root status endpoint providing welcome metadata and fast navigation links."""
    return {
        "project": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
        "status": "online",
        "web_application": settings.APP_FRONTEND_URL,
        "health_checks": {
            "app_health": f"{settings.API_V1_STR}/health",
            "db_health": f"{settings.API_V1_STR}/health/db",
        },
    }
