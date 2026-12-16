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
            # Restrict Swagger / ReDoc / OpenAPI / internal dev routes -> branded 404 page (HTTP 404)
            if (
                path in ("/docs", "/redoc", "/openapi.json", "/dev", "/api/v1/openapi.json")
                or path.startswith("/docs/")
                or path.startswith("/redoc/")
                or path.startswith("/dev/")
            ):
                return await _fetch_asset(assets, parsed, "/__not_found_restricted__")

            # Homepage -> home.html
            if path == "/" and method in ("GET", "HEAD"):
                return await _fetch_asset(assets, parsed, "/home")

            # Studio app & public form HTML routes -> index.html
            accept_hdr = (request.headers.get("accept") or "").lower()
            is_public_html = (
                path.startswith("/public/")
                and method in ("GET", "HEAD")
                and "application/json" not in accept_hdr
            )
            if (path in ("/app", "/app/", "/login", "/login/") or is_public_html) and method in ("GET", "HEAD"):
                return await _fetch_asset(assets, parsed, "/")

        if (request.headers.get("upgrade") or "").lower() == "websocket":
            return await asgi.websocket(app, request, self.env)
        return await asgi.fetch(app, request, self.env, self.ctx)
