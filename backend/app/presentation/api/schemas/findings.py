"""Request bodies for findings."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class StatusIn(BaseModel):
    finding_ids: list[UUID]
    status: Literal["IGNORED", "OPEN"]
