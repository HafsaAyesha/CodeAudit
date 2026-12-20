"""LLM providers used for AI fixes (FR3.22, FR18.1)."""

from app.persistence.llm.anthropic import AnthropicProvider
from app.persistence.llm.base import LLMProvider, LLMResponse, ProviderError
from app.persistence.llm.gemini import GeminiProvider
from app.persistence.llm.local import LocalProvider
from app.persistence.llm.openai import OpenAIProvider

_PROVIDERS: dict[str, LLMProvider] = {
    p.name: p for p in (GeminiProvider(), OpenAIProvider(), AnthropicProvider(), LocalProvider())
}
ORDER = ("GEMINI", "OPENAI", "ANTHROPIC", "LOCAL")


def get_provider(name: str) -> LLMProvider:
    return _PROVIDERS[name]


def all_providers() -> list[LLMProvider]:
    return [_PROVIDERS[n] for n in ORDER]


__all__ = ["LLMProvider", "LLMResponse", "ProviderError", "all_providers", "get_provider"]
