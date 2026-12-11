"""Request-scoped Cloudflare Workers environment accessor."""
import os
from contextvars import ContextVar
from typing import Any, Optional

_request_env_ctx: ContextVar[Any] = ContextVar("cf_request_env", default=None)


def set_request_env(env: Any):
    """Bind the current request's Worker env without storing globals."""
    return _request_env_ctx.set(env)


def reset_request_env(token: Any) -> None:
    """Restore previous request env binding."""
    _request_env_ctx.reset(token)


def get_request_env() -> Any:
    """Return the active request's Worker env bindings."""
    return _request_env_ctx.get()


def _extract_env_value(env: Any, name: str) -> Optional[str]:
    val = getattr(env, name, None)
    if val is None and hasattr(env, "__getitem__"):
        try:
            val = env[name]
        except (KeyError, TypeError, AttributeError):
            val = None

    if val is None or type(val).__name__ in ("JsNull", "JsUndefined"):
        return None

    val_str = str(val)
    return val_str if val_str != "" else None


def get_env_var(name: str, default: Optional[str] = None) -> Optional[str]:
    """Read a variable or secret from the active Worker env or os.environ fallback."""
    env = _request_env_ctx.get()
    if env is not None:
        val = _extract_env_value(env, name)
        if val is not None:
            return val

    os_val = os.environ.get(name)
    if os_val is not None and os_val != "":
        return os_val

    return default
