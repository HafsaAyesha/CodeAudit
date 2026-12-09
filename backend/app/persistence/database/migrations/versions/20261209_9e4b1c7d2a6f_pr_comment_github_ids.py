"""GitHub identifiers on pr_comments (SDS 3.5.17)

An inline review comment stores its own comment id; a finding listed in the review body
stores the review's id. Exactly one of the two is present. Rows written before this
revision have neither, so the constraint checks new and changed rows only (NOT VALID).

Revision ID: 9e4b1c7d2a6f
Revises: 7c1d2e3f4a5b
Create Date: 2026-12-09

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9e4b1c7d2a6f"
down_revision: str | None = "7c1d2e3f4a5b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("pr_comments", sa.Column("github_comment_id", sa.BigInteger(), nullable=True))
    op.add_column("pr_comments", sa.Column("github_review_id", sa.BigInteger(), nullable=True))
    op.execute(
        "ALTER TABLE pr_comments ADD CONSTRAINT ck_pr_comments_one_github_id "
        "CHECK (num_nonnulls(github_comment_id, github_review_id) = 1) NOT VALID"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_pr_comments_one_github_id"), "pr_comments", type_="check")
    op.drop_column("pr_comments", "github_review_id")
    op.drop_column("pr_comments", "github_comment_id")
