"""Application metadata and Worker runtime configuration (Cloudflare Workers compatible)."""
from dataclasses import dataclass
from app.core.runtime_env import get_env_var


@dataclass(frozen=True)
class Settings:
    APP_NAME: str = "Dynamic Workflow Automation System"
    APP_VERSION: str = "1.0.0"
    APP_ENV: str = "production"
    API_V1_STR: str = "/api/v1"
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    DATABASE_NAME: str = "formflow-db"
    SESSION_COOKIE_NAME: str = "ff_session"
    OAUTH_COOKIE_NAME: str = "ff_oauth"

    @property
    def DEBUG(self) -> bool:
        val = get_env_var("DEBUG", "false") or "false"
        return val.strip().lower() in ("1", "true", "yes", "on")

    @property
    def SECRET_KEY(self) -> str:
        secret = get_env_var("SECRET_KEY")
        if not secret:
            raise RuntimeError("SECRET_KEY binding is not configured in Worker env.")
        return secret

    @property
    def APP_DISPLAY_NAME(self) -> str:
        return (get_env_var("APP_NAME", "FormFlow") or "FormFlow").strip()

    @property
    def APP_BASE_URL(self) -> str:
        return (get_env_var("APP_BASE_URL", "http://127.0.0.1:8787") or "http://127.0.0.1:8787").strip().rstrip("/")

    @property
    def APP_FRONTEND_URL(self) -> str:
        val = (get_env_var("APP_FRONTEND_URL", "") or "").strip().rstrip("/")
        return val or f"{self.APP_BASE_URL}/app"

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
        return (get_env_var("RESEND_FROM_EMAIL", "FormFlow <no-reply@gssriram.live>") or "").strip()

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
