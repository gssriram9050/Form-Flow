"""
Application Configuration Module.

Uses Pydantic BaseSettings to read environment variables from `.env` or system environment.
Enforces strict type validation, sets reasonable defaults, and generates the SQLAlchemy
PostgreSQL connection URI dynamically.
"""
from typing import Optional
from urllib.parse import quote_plus
from pydantic import computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application Settings schema.
    
    Attributes are read first from system environment variables, then from the local `.env` file.
    Default values provide fallback during initialization.
    """
    
    # -------------------------------------------------------------------------
    # Application Metadata & Server Details
    # -------------------------------------------------------------------------
    APP_NAME: str = "Dynamic Workflow Automation System"
    APP_VERSION: str = "1.0.0"
    APP_ENV: str = "development"
    DEBUG: bool = True
    API_V1_STR: str = "/api/v1"
    HOST: str = "0.0.0.0"
    PORT: int = 8000

    # -------------------------------------------------------------------------
    # Security & Authentication (JWT & Passwords)
    # -------------------------------------------------------------------------
    SECRET_KEY: str = "09d25e094faa6ca2556c818166b7a9563b93f7099f6f0f4caa6cf63b88e8d3e7"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24 hours

    # -------------------------------------------------------------------------
    # PostgreSQL Database Credentials
    # -------------------------------------------------------------------------
    POSTGRES_SERVER: str = "127.0.0.1"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "workflow_automation_db"

    # Optional direct DATABASE_URL override. If provided, overrides POSTGRES_* settings.
    DATABASE_URL: Optional[str] = None

    # -------------------------------------------------------------------------
    # Database Connection Pool Settings
    # -------------------------------------------------------------------------
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: int = 30
    DB_POOL_RECYCLE: int = 1800
    DB_ECHO: bool = False

    @computed_field  # type: ignore[misc]
    @property
    def SQLALCHEMY_DATABASE_URI(self) -> str:
        """
        Assembles and returns a valid SQLAlchemy database connection URI.
        
        If DATABASE_URL is explicitly set, it will be returned directly.
        Otherwise, components are assembled using psycopg2 driver:
        postgresql+psycopg2://<user>:<password>@<host>:<port>/<dbname>
        """
        if self.DATABASE_URL:
            return self.DATABASE_URL
        
        # Safely URL-encode credentials to handle special characters (e.g. '@', ':', '/')
        safe_user = quote_plus(self.POSTGRES_USER)
        safe_password = quote_plus(self.POSTGRES_PASSWORD)
        return (
            f"postgresql+psycopg2://{safe_user}:{safe_password}@"
            f"{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    # Configuration for pydantic-settings
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore"
    )


# Instantiate a singleton settings instance for application-wide import
settings = Settings()
