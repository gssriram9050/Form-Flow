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


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        parsed = urlparse(str(request.url))
        if parsed.path == "/":
            target = urlunparse((parsed.scheme or "https", parsed.netloc, "/home", "", "", ""))
            resp = await self.env.ASSETS.fetch(target)
            if int(resp.status) in (301, 302, 307, 308):
                loc = resp.headers.get("location")
                if loc:
                    loc_str = str(loc)
                    next_url = loc_str if loc_str.startswith("http") else urlunparse(
                        (parsed.scheme or "https", parsed.netloc, loc_str, "", "", "")
                    )
                    resp = await self.env.ASSETS.fetch(next_url)
            return resp

        if (request.headers.get("upgrade") or "").lower() == "websocket":
            return await asgi.websocket(app, request, self.env)
        return await asgi.fetch(app, request, self.env, self.ctx)
