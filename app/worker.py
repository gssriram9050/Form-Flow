"""Cloudflare Python Workers ASGI entrypoint."""
import importlib.util
import os
import sys
import types

if "app" not in sys.modules and importlib.util.find_spec("app") is None:
    _app_pkg = types.ModuleType("app")
    _app_pkg.__path__ = [os.path.dirname(os.path.abspath(__file__))]
    sys.modules["app"] = _app_pkg

from workers import asgi
from app.main import app

Default = asgi.entrypoint(app)
