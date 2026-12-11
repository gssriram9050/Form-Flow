"""Application static metadata configuration (Cloudflare Workers compatible)."""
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


settings = Settings()
