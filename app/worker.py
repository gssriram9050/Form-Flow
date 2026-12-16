"""Cloudflare Python Workers ASGI entrypoint."""
import importlib.util
import os
import sys
import types
from urllib.parse import urlparse, urlunparse

if "app" not in sys.modules and importlib.util.find_spec("app") is None:
    _app_pkg = types.ModuleType("app")
    _app_pkg.__path__ = [os.path.dirname(os.path.abspath(__file__))]
    sys.modules["app"] = _app_pkg

from workers import WorkerEntrypoint, asgi
from app.main import app


async def _fetch_asset(assets, parsed, asset_path: str):
    target = urlunparse((parsed.scheme or "https", parsed.netloc, asset_path, "", "", ""))
    resp = await assets.fetch(target)
    if int(resp.status) in (301, 302, 307, 308):
        loc = resp.headers.get("location")
        if loc:
            loc_str = str(loc)
            next_url = loc_str if loc_str.startswith("http") else urlunparse(
                (parsed.scheme or "https", parsed.netloc, loc_str, "", "", "")
            )
            resp = await assets.fetch(next_url)
    return resp


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        parsed = urlparse(str(request.url))
        path = parsed.path or "/"
        method = (request.method or "GET").upper()
        assets = getattr(self.env, "ASSETS", None)

        if assets is not None:
            normalized_path = path.rstrip("/") or "/"

            # Restrict Swagger / ReDoc / OpenAPI / internal / raw asset routes -> branded 404 page (HTTP 404)
            if (
                path
                in (
                    "/docs",
                    "/redoc",
                    "/openapi.json",
                    "/dev",
                    "/api/v1/openapi.json",
                    "/home",
                    "/home.html",
                    "/index",
                    "/index.html",
                    "/404",
                    "/404.html",
                )
                or path.startswith("/docs/")
                or path.startswith("/redoc/")
                or path.startswith("/dev/")
            ):
                return await _fetch_asset(assets, parsed, "/__not_found_restricted__")

            # Return branded 404 HTML when /api/* (and root-aliased API endpoints) are visited in a browser tab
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
                and "token=" in (parsed.query or "")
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
            sec_fetch_dest = (request.headers.get("sec-fetch-dest") or "").strip().lower()
            accept_hdr = (request.headers.get("accept") or "").lower()
            prefers_html = False
            if "text/html" in accept_hdr:
                json_idx = accept_hdr.find("application/json")
                html_idx = accept_hdr.find("text/html")
                if json_idx == -1 or html_idx < json_idx:
                    prefers_html = True
            if (
                method in ("GET", "HEAD")
                and is_api_route
                and not is_oauth_route
                and not is_signed_download
                and (sec_fetch_dest == "document" or prefers_html)
            ):
                return await _fetch_asset(assets, parsed, "/__not_found_restricted__")

            # Favicon -> serve official /logo.png
            if path == "/favicon.ico" and method in ("GET", "HEAD"):
                return await _fetch_asset(assets, parsed, "/logo.png")

            # Homepage -> home.html
            if path == "/" and method in ("GET", "HEAD"):
                return await _fetch_asset(assets, parsed, "/home")

            # Nested /app/* asset or unknown subpath (keep exact /app/ for ASGI 301 redirect)
            if path.startswith("/app/") and path != "/app/" and method in ("GET", "HEAD"):
                sub = path[5:]
                target_sub = (
                    "/__not_found_restricted__"
                    if sub.lower() in ("home", "home.html", "index", "index.html", "404", "404.html")
                    else f"/{sub}"
                )
                return await _fetch_asset(assets, parsed, target_sub)

            # Studio app & public form HTML routes -> index.html (trailing slashes pass to ASGI for 301 canonical redirect)
            is_public_html = (
                path.startswith("/public/")
                and method in ("GET", "HEAD")
                and "application/json" not in accept_hdr
            )
            if (path in ("/app", "/login") or is_public_html) and method in ("GET", "HEAD"):
                return await _fetch_asset(assets, parsed, "/")

        if (request.headers.get("upgrade") or "").lower() == "websocket":
            return await asgi.websocket(app, request, self.env)
        return await asgi.fetch(app, request, self.env, self.ctx)
