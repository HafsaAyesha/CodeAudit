"""Request bodies for AI fixes, validation and delivery."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class FixRequestIn(BaseModel):
    finding_ids: list[UUID]
    provider: str | None = None


class ValidateIn(BaseModel):
    fix_ids: list[int]


class ApproveIn(BaseModel):
    fix_ids: list[int]


class DeliveryIn(BaseModel):
    type: Literal["PULL_REQUEST", "PATCH"]
    branch_name: str | None = Field(default=None, max_length=200)
    pr_title: str | None = Field(default=None, max_length=255)
