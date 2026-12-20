"""Request bodies for the AI Providers tab (MK3.4)."""

from pydantic import BaseModel, Field


class ApiKeyIn(BaseModel):
    # Required for Gemini, OpenAI and Anthropic; optional for Local LLM, which also needs
    # its server address and model name.
    api_key: str = Field(default="", max_length=500)
    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=200)


class DefaultIn(BaseModel):
    provider: str
