"""Database schema: Alembic migrations match the models, and Module 1 constraints hold.

The other tests build the schema with ``create_all``; these check the migrations that
production actually runs (SDS 3.5, SI-3).
"""

from collections.abc import Iterator

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, Connection, create_engine, make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.persistence.database.migrate import _BACKEND
from app.persistence.database.models import (
    GitHubConnection,
    LocalRepository,
    PasswordResetToken,
    ProviderKey,
    RepositoryVersion,
    User,
    UserSession,
)
from app.persistence.database.models.base import Base

MIGRATIONS_DB = "codeaudit_migrations_test"


def _alembic(conn: Connection) -> Config:
    cfg = Config(str(_BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND / "app/persistence/database/migrations"))
    cfg.attributes["connection"] = conn
    return cfg


@pytest.fixture
def empty_db() -> Iterator[Connection]:
    """A fresh, empty database for running migrations from scratch."""
    url = make_url(get_settings().database_url)
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {MIGRATIONS_DB} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {MIGRATIONS_DB}"))
    engine = create_engine(url.set(database=MIGRATIONS_DB))
    try:
        with engine.connect() as conn:
            yield conn
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {MIGRATIONS_DB} WITH (FORCE)"))
        admin.dispose()


def test_migrations_build_exactly_the_model_schema(empty_db):
    command.upgrade(_alembic(empty_db), "head")
    empty_db.commit()
    ctx = MigrationContext.configure(empty_db, opts={"compare_type": True})
    assert compare_metadata(ctx, Base.metadata) == []
    # Autogenerate ignores check constraints, so compare their names directly.
    migrated = set(
        empty_db.scalars(
            text(
                "SELECT conname FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace"
                " WHERE c.contype = 'c' AND n.nspname = 'public'"
            )
        )
    )
    modelled = {
        c.name
        for table in Base.metadata.tables.values()
        for c in table.constraints
        if isinstance(c, CheckConstraint)
    }
    assert migrated == modelled


def test_migrations_downgrade_to_empty_and_upgrade_again(empty_db):
    cfg = _alembic(empty_db)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    empty_db.commit()
    tables = empty_db.scalars(
        text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    ).all()
    assert set(tables) <= {"alembic_version"}
    command.upgrade(cfg, "head")
    empty_db.commit()


# Module 1 constraints (SDS 3.5.1 to 3.5.7), checked on the database itself.


def _user(db: Session, email: str = "sara@example.com") -> User:
    user = User(full_name="Sara Ahmed", email=email, password_hash="x")
    db.add(user)
    db.flush()
    return user


def _rejected(db: Session, row: object) -> None:
    """The database refuses the row; rows added before it are kept (savepoint)."""
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(row)
        db.flush()


def test_email_is_unique(db):
    _user(db)
    _rejected(db, User(full_name="Other", email="sara@example.com", password_hash="x"))


def test_theme_must_be_a_known_value(db):
    _rejected(db, User(full_name="Sara", email="s@example.com", password_hash="x", theme="BLUE"))


def test_local_repository_names_are_unique_per_user(db):
    sara, omar = _user(db), _user(db, "omar@example.com")
    db.add(LocalRepository(user_id=sara.id, name="billing"))
    db.add(LocalRepository(user_id=omar.id, name="billing"))  # another user may reuse it
    db.flush()
    _rejected(db, LocalRepository(user_id=sara.id, name="billing"))


def test_version_numbers_are_unique_and_positive(db):
    repo = LocalRepository(user_id=_user(db).id, name="billing")
    db.add(repo)
    db.flush()

    def version(n: int) -> RepositoryVersion:
        return RepositoryVersion(
            local_repository_id=repo.id,
            version_number=n,
            archive_size_bytes=10,
            extracted_size_bytes=20,
            python_file_count=1,
        )

    db.add(version(1))
    db.flush()
    _rejected(db, version(1))
    _rejected(db, version(0))


def test_one_github_connection_per_user_with_known_values(db):
    user = _user(db)

    def connection(**over: object) -> GitHubConnection:
        values = dict(
            user_id=user.id,
            installation_id=1,
            account_login="sara",
            account_type="USER",
            status="CONNECTED",
        )
        values.update(over)
        return GitHubConnection(**values)

    _rejected(db, connection(account_type="TEAM"))
    _rejected(db, connection(status="PENDING"))
    db.add(connection())
    db.flush()
    _rejected(db, connection(installation_id=2))


def _key(user_id: int, provider: str, **over: object) -> ProviderKey:
    values = dict(
        user_id=user_id,
        provider=provider,
        encrypted_key=b"secret",
        key_last_four="abcd",
        status="VERIFIED",
    )
    values.update(over)
    return ProviderKey(**values)


def test_one_key_per_provider_and_at_most_one_default(db):
    user = _user(db)
    db.add(_key(user.id, "GEMINI", is_default=True))
    db.flush()
    _rejected(db, _key(user.id, "GEMINI"))
    _rejected(db, _key(user.id, "OPENAI", is_default=True))


def test_provider_and_key_status_must_be_known_values(db):
    user = _user(db)
    _rejected(db, _key(user.id, "MISTRAL"))
    _rejected(db, _key(user.id, "OPENAI", status="PENDING"))


def test_deleting_a_user_removes_their_module_1_rows(db):
    from datetime import UTC, datetime

    user = _user(db)
    now = datetime.now(UTC)
    repo = LocalRepository(user_id=user.id, name="billing")
    db.add_all(
        [
            UserSession(user_id=user.id, token_hash="t", last_activity_at=now, expires_at=now),
            PasswordResetToken(user_id=user.id, token_hash="r", expires_at=now),
            GitHubConnection(
                user_id=user.id,
                installation_id=1,
                account_login="sara",
                account_type="USER",
                status="CONNECTED",
            ),
            repo,
            _key(user.id, "ANTHROPIC"),
        ]
    )
    db.flush()
    db.add(
        RepositoryVersion(
            local_repository_id=repo.id,
            version_number=1,
            archive_size_bytes=10,
            extracted_size_bytes=20,
            python_file_count=1,
        )
    )
    db.flush()
    db.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
    for table in (
        "sessions",
        "password_reset_tokens",
        "github_connections",
        "local_repositories",
        "repository_versions",
        "provider_keys",
    ):
        assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table
