"""Data access for fix suggestions (SDS 3.5.18), as far as other layers need it."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.database.models import FixSuggestion


def any_generating_since(db: Session, project_ids: list[int], cutoff: datetime) -> bool:
    return (
        db.scalar(
            select(FixSuggestion.id)
            .where(
                FixSuggestion.project_id.in_(project_ids),
                FixSuggestion.status == "GENERATING",
                FixSuggestion.updated_at >= cutoff,
            )
            .limit(1)
        )
        is not None
    )
