"""Settings read from hosted services' own URL formats (Neon, Upstash)."""

from app.core.config import VERCEL_JOB_LIMIT_SECONDS, Settings, time_limit_text


def test_hosted_database_and_redis_urls_are_normalised(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@pooler.neon.tech/db?sslmode=require")
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://u:p@direct.neon.tech/db")
    monkeypatch.setenv("REDIS_URL", "rediss://default:t@x.upstash.io:6379")
    s = Settings()
    assert s.database_url == "postgresql+psycopg://u:p@pooler.neon.tech/db?sslmode=require"
    assert s.database_url_unpooled == "postgresql+psycopg://u:p@direct.neon.tech/db"
    assert s.redis_url == "rediss://default:t@x.upstash.io:6379?ssl_cert_reqs=CERT_REQUIRED"

    monkeypatch.setenv("REDIS_URL", "rediss://h:6379/0?ssl_cert_reqs=CERT_NONE")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u@h/db")
    s = Settings()
    assert s.redis_url.endswith("ssl_cert_reqs=CERT_NONE")
    assert s.database_url == "postgresql+psycopg://u@h/db"


# ------------------------------------------------------------- SEC-2: HTTPS in production

import pytest  # noqa: E402

HTTPS = {
    "ENVIRONMENT": "production",
    "FRONTEND_URL": "https://codeaudit.example.com",
    "CORS_ORIGINS": "",
    "GITHUB_API_URL": "https://api.github.com",
    "GITHUB_WEB_URL": "https://github.com",
}


def _env(monkeypatch, values: dict[str, str]) -> None:
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def test_production_with_https_addresses_loads(monkeypatch):
    _env(monkeypatch, {**HTTPS, "CORS_ORIGINS": "https://codeaudit.example.com"})
    s = Settings()
    assert s.is_production and s.frontend_url == "https://codeaudit.example.com"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("FRONTEND_URL", "http://codeaudit.example.com"),
        ("CORS_ORIGINS", "https://codeaudit.example.com, http://evil.example.com"),
        ("GITHUB_API_URL", "http://api.github.com"),
        ("GITHUB_WEB_URL", "http://github.com"),
        ("GEMINI_API_URL", "http://generativelanguage.googleapis.com"),
        ("OPENAI_API_URL", "http://api.openai.com"),
        ("ANTHROPIC_API_URL", "http://api.anthropic.com"),
    ],
)
def test_production_refuses_a_plain_http_address(monkeypatch, name, value):
    _env(monkeypatch, {**HTTPS, name: value})
    with pytest.raises(ValueError, match=f"{name} must start with https:// in production"):
        Settings()


def test_production_refuses_the_localhost_defaults(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    for name in ("FRONTEND_URL", "CORS_ORIGINS", "GITHUB_API_URL", "GITHUB_WEB_URL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match="FRONTEND_URL must start with https://"):
        Settings()


@pytest.mark.parametrize("environment", ["development", "test"])
def test_development_and_test_keep_localhost(monkeypatch, environment):
    _env(
        monkeypatch,
        {
            "ENVIRONMENT": environment,
            "FRONTEND_URL": "http://localhost:5173",
            "CORS_ORIGINS": "http://localhost:5173",
            "GITHUB_API_URL": "http://localhost:9000",
        },
    )
    s = Settings()
    assert s.frontend_url == "http://localhost:5173" and not s.is_production


# ------------------------------------------------ Jobs: a Celery worker, or Vercel Queues


def test_jobs_go_to_redis_and_scans_get_30_minutes_off_vercel(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("JOB_BROKER_URL", raising=False)
    monkeypatch.delenv("SCAN_TIME_LIMIT_SECONDS", raising=False)
    monkeypatch.setenv("REDIS_URL", "redis://r:6379/0")
    s = Settings()
    assert s.celery_broker_url == "redis://r:6379/0"
    assert not s.jobs_on_vercel_queues
    assert s.scan_time_limit_seconds == 30 * 60


def test_on_vercel_jobs_use_vercel_queues_within_the_function_limit(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("JOB_BROKER_URL", raising=False)
    monkeypatch.delenv("SCAN_TIME_LIMIT_SECONDS", raising=False)
    s = Settings()
    assert s.celery_broker_url == "vercel://"
    assert s.jobs_on_vercel_queues
    assert s.scan_time_limit_seconds == VERCEL_JOB_LIMIT_SECONDS < 300


def test_explicit_broker_and_limit_win(monkeypatch):
    # e.g. a Railway worker later: REDIS_URL's broker, even if VERCEL is set on the API.
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("JOB_BROKER_URL", "redis://r:6379/1")
    monkeypatch.setenv("SCAN_TIME_LIMIT_SECONDS", "600")
    s = Settings()
    assert s.celery_broker_url == "redis://r:6379/1"
    assert s.scan_time_limit_seconds == 600


def test_time_limit_text():
    assert time_limit_text(1800) == "30-minute"
    assert time_limit_text(270) == "270-second"
