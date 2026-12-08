"""Request bodies for the AI Providers tab (MK3.4)."""

from pydantic import BaseModel, Field


class ApiKeyIn(BaseModel):
    api_key: str = Field(min_length=1, max_length=500)


class DefaultIn(BaseModel):
    provider: str
