"""Module 1 check constraints (SDS 3.5.1 to 3.5.7)

The application already validates these values; the database now refuses anything else.

Revision ID: 7c1d2e3f4a5b
Revises: 4bf28a766943
Create Date: 2026-11-29

"""

from collections.abc import Sequence

from alembic import op

revision: str = "7c1d2e3f4a5b"
down_revision: str | None = "4bf28a766943"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECKS = [
    ("ck_users_theme", "users", "theme IN ('LIGHT', 'DARK', 'SYSTEM')"),
    (
        "ck_github_connections_account_type",
        "github_connections",
        "account_type IN ('USER', 'ORGANIZATION')",
    ),
    ("ck_github_connections_status", "github_connections", "status IN ('CONNECTED', 'INVALID')"),
    ("ck_repository_versions_version_number", "repository_versions", "version_number >= 1"),
    ("ck_provider_keys_provider", "provider_keys", "provider IN ('GEMINI', 'OPENAI', 'ANTHROPIC')"),
    ("ck_provider_keys_status", "provider_keys", "status IN ('VERIFIED', 'INVALID')"),
]


def upgrade() -> None:
    for name, table, condition in CHECKS:
        op.create_check_constraint(op.f(name), table, condition)


def downgrade() -> None:
    for name, table, _ in reversed(CHECKS):
        op.drop_constraint(op.f(name), table, type_="check")
