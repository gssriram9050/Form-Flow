"""Application metadata and Render / Neon runtime configuration."""
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import List
from urllib.parse import urlsplit

from dotenv import load_dotenv

from app.core.runtime_env import get_env_var

# Load local .env for development/testing without overriding real cloud env vars on Render
_ENV_FILE = Path(__file__).resolve().parent.parent.parent / ".env"
if _ENV_FILE.is_file():
    load_dotenv(dotenv_path=_ENV_FILE, override=False)

_TEST_EPHEMERAL_SECRET: str = ""


def _is_test_or_local_dev() -> bool:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    env_name = (get_env_var("APP_ENV", "production") or "production").strip().lower()
    return env_name in ("test", "testing", "development", "dev", "local")


@dataclass(frozen=True)
class Settings:
    APP_NAME: str = "Dynamic Workflow Automation System"
    APP_VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    DATABASE_NAME: str = "neondb"
    SESSION_COOKIE_NAME: str = "ff_session"
    OAUTH_COOKIE_NAME: str = "ff_oauth"

    @property
    def APP_ENV(self) -> str:
        return (get_env_var("APP_ENV", "production") or "production").strip()

    @property
    def DEBUG(self) -> bool:
        val = get_env_var("DEBUG", "false") or "false"
        return val.strip().lower() in ("1", "true", "yes", "on")

    @property
    def SECRET_KEY(self) -> str:
        global _TEST_EPHEMERAL_SECRET
        secret = get_env_var("SECRET_KEY")
        if secret:
            return secret
        if _is_test_or_local_dev():
            if not _TEST_EPHEMERAL_SECRET:
                _TEST_EPHEMERAL_SECRET = secrets.token_urlsafe(32)
            return _TEST_EPHEMERAL_SECRET
        raise RuntimeError("SECRET_KEY environment variable is not configured.")

    @property
    def DATABASE_URL(self) -> str:
        return (get_env_var("DATABASE_URL", "") or "").strip()

    @property
    def DATABASE_URL_POOLED(self) -> str:
        return (get_env_var("DATABASE_URL_POOLED", "") or "").strip()

    @property
    def DATABASE_RUNTIME_URL(self) -> str:
        return self.DATABASE_URL_POOLED or self.DATABASE_URL

    @property
    def S3_ENDPOINT_URL(self) -> str:
        return (
            get_env_var("S3_ENDPOINT_URL")
            or get_env_var("AWS_ENDPOINT_URL_S3")
            or ""
        ).strip()

    @property
    def S3_ACCESS_KEY_ID(self) -> str:
        return (
            get_env_var("S3_ACCESS_KEY_ID")
            or get_env_var("AWS_ACCESS_KEY_ID")
            or ""
        ).strip()

    @property
    def S3_SECRET_ACCESS_KEY(self) -> str:
        return (
            get_env_var("S3_SECRET_ACCESS_KEY")
            or get_env_var("AWS_SECRET_ACCESS_KEY")
            or ""
        ).strip()

    @property
    def S3_REGION(self) -> str:
        return (
            get_env_var("S3_REGION")
            or get_env_var("AWS_REGION")
            or "auto"
        ).strip()

    @property
    def S3_BUCKET(self) -> str:
        return (
            get_env_var("S3_BUCKET")
            or get_env_var("AWS_S3_BUCKET")
            or ""
        ).strip()

    @property
    def APP_DISPLAY_NAME(self) -> str:
        return (get_env_var("APP_NAME", "FormFlow") or "FormFlow").strip()

    @property
    def APP_BASE_URL(self) -> str:
        return (
            get_env_var("APP_BASE_URL", "http://127.0.0.1:8000")
            or "http://127.0.0.1:8000"
        ).strip().rstrip("/")

    @property
    def APP_FRONTEND_URL(self) -> str:
        val = (get_env_var("APP_FRONTEND_URL", "") or "").strip().rstrip("/")
        if not val:
            return f"{self.APP_BASE_URL}/app"
        parsed = urlsplit(val)
        if parsed.scheme and parsed.netloc and (not parsed.path or parsed.path == "/"):
            return f"{parsed.scheme}://{parsed.netloc}/app"
        return val

    @property
    def APP_FRONTEND_ORIGIN(self) -> str:
        parsed = urlsplit(self.APP_FRONTEND_URL)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"
        return self.APP_BASE_URL

    @property
    def CORS_ALLOWED_ORIGINS(self) -> List[str]:
        raw = (get_env_var("CORS_ALLOWED_ORIGINS", "") or "").strip()
        origins: List[str] = []
        if raw:
            for item in raw.split(","):
                cleaned = item.strip().rstrip("/")
                if cleaned:
                    origins.append(cleaned)
        return origins

    @property
    def COOKIE_SECURE(self) -> bool:
        raw = get_env_var("COOKIE_SECURE")
        if raw is not None and raw.strip() != "":
            return raw.strip().lower() in ("1", "true", "yes", "on")
        return self.APP_BASE_URL.startswith("https://") or self.APP_FRONTEND_ORIGIN.startswith("https://")

    @property
    def COOKIE_SAMESITE(self) -> str:
        raw = get_env_var("COOKIE_SAMESITE")
        if raw is not None and raw.strip().lower() in ("lax", "strict", "none"):
            return raw.strip().lower()
        base_p = urlsplit(self.APP_BASE_URL)
        fe_p = urlsplit(self.APP_FRONTEND_URL)
        if (
            base_p.netloc
            and fe_p.netloc
            and base_p.netloc != fe_p.netloc
            and self.COOKIE_SECURE
        ):
            return "none"
        return "lax"

    @property
    def SUPPORT_EMAIL(self) -> str:
        return (get_env_var("SUPPORT_EMAIL", "gssriram@gssriram.live") or "gssriram@gssriram.live").strip()

    @property
    def OWNER_DETAILS(self) -> str:
        return (get_env_var("OWNER_DETAILS", "FormFlow") or "FormFlow").strip()

    @property
    def RESEND_API_KEY(self) -> str:
        return (get_env_var("RESEND_API_KEY", "") or "").strip()

    @property
    def RESEND_FROM_EMAIL(self) -> str:
        raw = get_env_var("RESEND_FROM_EMAIL", "FormFlow <no-reply@gssriram.live>") or ""
        return raw.replace("\r", "").replace("\n", "").strip()

    @property
    def RESEND_API_URL(self) -> str:
        return (get_env_var("RESEND_API_URL", "https://api.resend.com/emails") or "https://api.resend.com/emails").strip()

    @property
    def GOOGLE_CLIENT_ID(self) -> str:
        return (get_env_var("GOOGLE_CLIENT_ID", "") or "").strip()

    @property
    def GOOGLE_CLIENT_SECRET(self) -> str:
        return (get_env_var("GOOGLE_CLIENT_SECRET", "") or "").strip()

    @property
    def GOOGLE_AUTH_URL(self) -> str:
        return (
            get_env_var("GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth")
            or "https://accounts.google.com/o/oauth2/v2/auth"
        ).strip()

    @property
    def GOOGLE_TOKEN_URL(self) -> str:
        return (
            get_env_var("GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
            or "https://oauth2.googleapis.com/token"
        ).strip()

    @property
    def GOOGLE_USERINFO_URL(self) -> str:
        return (
            get_env_var("GOOGLE_USERINFO_URL", "https://openidconnect.googleapis.com/v1/userinfo")
            or "https://openidconnect.googleapis.com/v1/userinfo"
        ).strip()


settings = Settings()
