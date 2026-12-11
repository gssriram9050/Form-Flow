"""Request-scoped Cloudflare Workers environment accessor."""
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


def get_env_var(name: str, default: Optional[str] = None) -> Optional[str]:
    """Read a variable or secret from the active request's Worker env."""
    env = _request_env_ctx.get()
    if env is not None:
        val = getattr(env, name, None)
        if val is not None and str(val) != "":
            return str(val)
    return default
