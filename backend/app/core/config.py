"""Application settings, loaded from environment variables (prefix-free) or a .env file."""

import base64
import binascii
import os
import re
from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# A Vercel function runs for at most 300 seconds on the Hobby plan; leave time to record the
# result after the scan's own deadline passes.
VERCEL_JOB_LIMIT_SECONDS = 270

_PEM = re.compile(r"-----BEGIN ([A-Z0-9 ]+)-----(.*?)-----END \1-----", re.S)


def normalize_pem(raw: str) -> str:
    """A PEM key as hosting dashboards hand it over, made loadable again.

    Undoes what pasting into an environment variable commonly does to a key: surrounding
    quotes, escaped newlines (\\n), Windows line ends, newlines turned into spaces or lost,
    and the whole file base64-encoded. Anything unrecognised is returned as it was."""
    key = raw.strip().strip("'\"").strip().replace("\\n", "\n").replace("\r", "")
    if "-----BEGIN" not in key:
        try:
            decoded = base64.b64decode("".join(key.split()), validate=True).decode()
        except (binascii.Error, ValueError):
            return key
        if "-----BEGIN" not in decoded:
            return key
        key = decoded.strip()
    match = _PEM.search(key)
    if not match:
        return key
    label, body = match.group(1), "".join(match.group(2).split())
    lines = [body[i : i + 64] for i in range(0, len(body), 64)]
    return "\n".join([f"-----BEGIN {label}-----", *lines, f"-----END {label}-----"]) + "\n"


def describe_pem(raw: str) -> str:
    """The shape of a configured key, for logs: never any of its content."""
    key = normalize_pem(raw)
    match = _PEM.search(key)
    if not match:
        return f"no PEM BEGIN/END block found (length {len(raw.strip())})"
    body = "".join(match.group(2).split())
    return f"{match.group(1)} block, {len(body)} base64 characters"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = Field(default="development", description="development | test | production")
    database_url: str = "postgresql+psycopg://codeaudit:codeaudit@localhost:5432/codeaudit"
    # A direct (not pooled) connection for migrations, whose advisory lock needs one session.
    # Neon sets this next to its pooled DATABASE_URL; empty means use DATABASE_URL.
    database_url_unpooled: str = ""
    redis_url: str = "redis://localhost:6379/0"
    # How queued scans run. "celery": a celery worker takes them from REDIS_URL. "request": no
    # worker; the app asks the API to run a queued scan (POST .../scans/{n}/run), for hosts
    # without one. Empty means "request" on Vercel and "celery" elsewhere.
    job_runner: str = ""

    # Comma-separated list of origins allowed to call the API directly (local dev only;
    # in production the frontend proxies /api so requests are same-origin).
    cors_origins: str = "http://localhost:5173"
    frontend_url: str = "http://localhost:5173"

    # Fernet key for provider API keys (SEC-3). Must be set in production.
    fernet_key: str = ""

    # Where uploaded archives are kept: "local" (a directory, for development) or "database"
    # (PostgreSQL, for production where the API and worker run as separate services).
    storage_backend: str = "local"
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

    # CodeAudit GitHub App (SI-1). Private key is the PEM text; newlines may be written as \\n.
    github_app_id: str = ""
    github_app_slug: str = ""
    github_app_client_id: str = ""
    github_app_client_secret: str = ""
    github_app_private_key: str = ""
    github_api_url: str = "https://api.github.com"
    github_web_url: str = "https://github.com"

    # Local repository upload limits (FR3.17).
    upload_max_bytes: int = 50 * 1024 * 1024
    upload_max_python_files: int = 500
    upload_max_entries: int = 20000

    session_cookie_name: str = "codeaudit_session"
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    reset_token_minutes: int = 30
    # Email verification at sign-up: a 6-digit code, its lifetime, wrong tries allowed per code
    # and the wait before another code can be sent.
    email_code_minutes: int = 15
    email_code_max_attempts: int = 5
    email_code_resend_seconds: int = 60

    # LLM providers for AI fixes (FR3.22): CodeAudit sets one model per provider.
    gemini_model: str = "gemini-3.8-flash"
    openai_model: str = "gpt-6.2-sol"
    anthropic_model: str = "claude-opus-5-5"
    gemini_api_url: str = "https://generativelanguage.googleapis.com"
    openai_api_url: str = "https://api.openai.com"
    anthropic_api_url: str = "https://api.anthropic.com"
    llm_timeout_seconds: float = 60.0  # FR18.3

    # ML Defect Classifier (FR14). The directory holds an export from the offline pipeline
    # (manifest.json, tokenizer, weights). Empty means the classifier is switched off.
    ml_model_dir: str = ""
    ml_threads: int = 0  # PyTorch CPU threads; 0 lets PyTorch decide

    # Serverless hosts (Vercel) have no release step: apply migrations when the API starts.
    migrate_on_startup: bool = False

    # CON-2: 30 minutes. A scan run by a request runs in a function capped at 300 seconds on
    # Vercel Hobby, so the limit there is VERCEL_JOB_LIMIT_SECONDS unless this is set.
    scan_time_limit_seconds: int = 0
    session_idle_minutes: int = 60

    @field_validator("database_url", "database_url_unpooled")
    @classmethod
    def _psycopg_driver(cls, url: str) -> str:
        """Hosted Postgres (Neon, Railway) gives postgres:// URLs; SQLAlchemy needs the driver."""
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url.removeprefix(prefix)
        return url

    @property
    def on_vercel(self) -> bool:
        return bool(os.environ.get("VERCEL"))

    @property
    def scans_run_by_request(self) -> bool:
        return self.job_runner == "request"

    @model_validator(mode="after")
    def _job_runner(self) -> "Settings":
        if not self.job_runner:
            self.job_runner = "request" if self.on_vercel else "celery"
        if self.job_runner not in ("celery", "request"):
            raise ValueError("JOB_RUNNER must be 'celery' or 'request'.")
        if self.scan_time_limit_seconds <= 0:
            self.scan_time_limit_seconds = (
                VERCEL_JOB_LIMIT_SECONDS if self.scans_run_by_request else 30 * 60
            )
        return self

    @field_validator("redis_url")
    @classmethod
    def _redis_tls(cls, url: str) -> str:
        """Celery refuses a rediss:// URL (Upstash) that does not say how to check certificates."""
        if url.startswith("rediss://") and "ssl_cert_reqs" not in url:
            return url + ("&" if "?" in url else "?") + "ssl_cert_reqs=CERT_REQUIRED"
        return url

    @model_validator(mode="after")
    def _https_in_production(self) -> "Settings":
        """SEC-2, CI-2: in production every address the browser, GitHub or LLM provider
        traffic uses is HTTPS. Development and test keep http://localhost."""
        if self.environment != "production":
            return self
        urls = [
            ("FRONTEND_URL", self.frontend_url),
            *(("CORS_ORIGINS", origin) for origin in self.cors_origin_list),
            ("GITHUB_API_URL", self.github_api_url),
            ("GITHUB_WEB_URL", self.github_web_url),
            ("GEMINI_API_URL", self.gemini_api_url),
            ("OPENAI_API_URL", self.openai_api_url),
            ("ANTHROPIC_API_URL", self.anthropic_api_url),
        ]
        for name, url in urls:
            if not url.startswith("https://"):
                raise ValueError(f"{name} must start with https:// in production (got {url!r}).")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def github_configured(self) -> bool:
        return bool(self.github_app_id and self.github_app_private_key and self.github_app_slug)

    @property
    def github_private_key_pem(self) -> str:
        """The App's PEM key. Hosting dashboards often keep the quotes or the escaped
        newlines a key was pasted with, so both are undone here."""
        return normalize_pem(self.github_app_private_key)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


def time_limit_text(seconds: int) -> str:
    """ "30-minute" for the usual limit, "270-second" for one that isn't whole minutes."""
    return f"{seconds // 60}-minute" if seconds % 60 == 0 else f"{seconds}-second"


@lru_cache
def get_settings() -> Settings:
    return Settings()
