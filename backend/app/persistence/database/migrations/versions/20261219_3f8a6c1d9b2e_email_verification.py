"""Email verification at sign-up

Adds the verified time and the hashed 6-digit code (expiry, wrong tries, sent time) to
users. Accounts that already exist are marked verified so nobody is locked out.

Revision ID: 3f8a6c1d9b2e
Revises: 9e4b1c7d2a6f
Create Date: 2026-12-19

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3f8a6c1d9b2e"
down_revision: str | None = "9e4b1c7d2a6f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("email_code_hash", sa.Text()))
    op.add_column("users", sa.Column("email_code_expires_at", sa.DateTime(timezone=True)))
    op.add_column(
        "users",
        sa.Column("email_code_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("users", sa.Column("email_code_sent_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE users SET email_verified_at = created_at")


def downgrade() -> None:
    for column in (
        "email_code_sent_at",
        "email_code_attempts",
        "email_code_expires_at",
        "email_code_hash",
        "email_verified_at",
    ):
        op.drop_column("users", column)
