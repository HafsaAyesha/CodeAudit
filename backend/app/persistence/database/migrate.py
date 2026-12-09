"""Apply database migrations when the API starts (serverless deployments).

On Vercel the API has no release step that could run ``alembic upgrade head``, so with
``MIGRATE_ON_STARTUP=true`` each new instance brings the schema up to date before serving.
A PostgreSQL advisory lock makes concurrent cold starts wait for one another; once the schema
is current the check is a single query.
"""

import logging
from pathlib import Path

from sqlalchemy import create_engine, text

from app.core.config import get_settings

log = logging.getLogger(__name__)
_LOCK_ID = 0x0C0DEA0D17  # any constant shared by all CodeAudit instances
_BACKEND = Path(__file__).resolve().parents[3]
_MIGRATIONS = Path(__file__).resolve().parent / "migrations"


def upgrade_to_head() -> None:
    from alembic import command
    from alembic.config import Config

    settings = get_settings()
    engine = create_engine(
        settings.database_url_unpooled or settings.database_url, pool_pre_ping=True
    )
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT pg_advisory_lock(:id)"), {"id": _LOCK_ID})
            try:
                cfg = Config(str(_BACKEND / "alembic.ini"))
                cfg.set_main_option("script_location", str(_MIGRATIONS))
                cfg.attributes["connection"] = conn
                command.upgrade(cfg, "head")
                conn.commit()
            finally:
                conn.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": _LOCK_ID})
                conn.commit()
    finally:
        engine.dispose()
    log.info("Database schema is up to date.")
