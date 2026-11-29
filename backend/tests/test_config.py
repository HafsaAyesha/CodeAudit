"""Settings read from hosted services' own URL formats (Neon, Upstash)."""

from app.core.config import Settings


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
