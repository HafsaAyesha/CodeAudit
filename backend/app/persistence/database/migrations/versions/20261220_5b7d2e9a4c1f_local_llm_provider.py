"""Allow the Local LLM provider in provider_keys.

Revision ID: 5b7d2e9a4c1f
Revises: 3f8a6c1d9b2e
Create Date: 2026-12-20
"""

from collections.abc import Sequence

from alembic import op

revision: str = "5b7d2e9a4c1f"
down_revision: str | None = "3f8a6c1d9b2e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_provider_keys_provider"), "provider_keys", type_="check")
    op.create_check_constraint(
        op.f("ck_provider_keys_provider"),
        "provider_keys",
        "provider IN ('GEMINI', 'OPENAI', 'ANTHROPIC', 'LOCAL')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM provider_keys WHERE provider = 'LOCAL'")
    op.drop_constraint(op.f("ck_provider_keys_provider"), "provider_keys", type_="check")
    op.create_check_constraint(
        op.f("ck_provider_keys_provider"),
        "provider_keys",
        "provider IN ('GEMINI', 'OPENAI', 'ANTHROPIC')",
    )
