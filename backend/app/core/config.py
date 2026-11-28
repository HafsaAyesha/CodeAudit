"""Application settings, loaded from environment variables (prefix-free) or a .env file."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = Field(default="development", description="development | test | production")
    database_url: str = "postgresql+psycopg://codeaudit:codeaudit@localhost:5432/codeaudit"
    redis_url: str = "redis://localhost:6379/0"

    # Comma-separated list of origins allowed to call the API directly (local dev only;
    # in production the frontend proxies /api so requests are same-origin).
    cors_origins: str = "http://localhost:5173"
    frontend_url: str = "http://localhost:5173"

    # Fernet key for provider API keys (SEC-3). Must be set in production.
    fernet_key: str = ""

    # Storage for uploaded archives and saved repository indexes.
    storage_dir: str = "/tmp/codeaudit/storage"
    workspace_dir: str = "/tmp/codeaudit/workspaces"

    # Outgoing email for password reset (FR2.8). With no SMTP host the link is logged instead,
    # which is only meant for local development.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = "CodeAudit <no-reply@codeaudit.local>"
    smtp_starttls: bool = True

    session_cookie_name: str = "codeaudit_session"
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    reset_token_minutes: int = 30

    scan_time_limit_seconds: int = 30 * 60
    session_idle_minutes: int = 60

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
