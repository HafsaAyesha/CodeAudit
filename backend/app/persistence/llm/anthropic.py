"""Anthropic adapter (official anthropic SDK)."""

import anthropic

from app.core.config import get_settings
from app.persistence.llm.base import (
    AUTH_ERROR,
    MODEL_UNAVAILABLE,
    OTHER_ERROR,
    QUOTA_EXCEEDED,
    RATE_LIMITED,
    TIMEOUT,
    UNREACHABLE,
    LLMProvider,
    LLMResponse,
    ProviderError,
    without_key,
)

# Tests replace this with a DefaultHttpxClient on a mock transport.
_http_client: anthropic.DefaultHttpxClient | None = None


def set_http_client(client: anthropic.DefaultHttpxClient | None) -> None:
    global _http_client
    _http_client = client


def _client(api_key: str) -> anthropic.Anthropic:
    settings = get_settings()
    return anthropic.Anthropic(
        api_key=api_key,
        base_url=settings.anthropic_api_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=0,  # CodeAudit applies its own single retry (FR18.3)
        http_client=_http_client,
    )


def _translate(exc: Exception, api_key: str | None = None) -> ProviderError:
    error = _translate_raw(exc)
    # Anthropic's own text is shown and recorded: never with the key in it (SEC-3, SEC-4).
    error.message = without_key(error.message, api_key)
    error.args = (error.message,)
    return error


def _translate_raw(exc: Exception) -> ProviderError:
    if isinstance(exc, anthropic.APITimeoutError):
        return ProviderError(TIMEOUT, "Anthropic did not respond in time.")
    if isinstance(exc, anthropic.APIConnectionError):
        return ProviderError(UNREACHABLE, "Couldn't reach Anthropic.")
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        # The provider's text is left out: it can echo part of the key.
        return ProviderError(AUTH_ERROR, "Anthropic rejected the API key.")
    if isinstance(exc, anthropic.NotFoundError):
        return ProviderError(
            MODEL_UNAVAILABLE, "Anthropic doesn't offer CodeAudit's model to this key."
        )
    if isinstance(exc, anthropic.RateLimitError):
        return ProviderError(RATE_LIMITED, f"Anthropic rate limit reached: {exc.message}")
    if isinstance(exc, anthropic.APIStatusError):
        # Anthropic reports a used-up credit balance as a 400 mentioning the balance.
        if exc.status_code == 400 and "credit balance" in exc.message.lower():
            return ProviderError(QUOTA_EXCEEDED, f"Your Anthropic quota is used up: {exc.message}")
        if exc.status_code >= 500:
            return ProviderError(
                OTHER_ERROR, f"Anthropic had a temporary error: {exc.message}", True
            )
        return ProviderError(OTHER_ERROR, f"Anthropic returned an error: {exc.message}")
    return ProviderError(OTHER_ERROR, f"Anthropic request failed: {exc}")


class AnthropicProvider(LLMProvider):
    name = "ANTHROPIC"
    label = "Anthropic"

    @property
    def model(self) -> str:
        return get_settings().anthropic_model

    def verify_key(self, api_key: str) -> None:
        try:
            _client(api_key).models.retrieve(self.model)
        except anthropic.APIError as exc:
            raise _translate(exc, api_key) from exc

    def generate(self, api_key: str, system: str, prompt: str, max_tokens: int) -> LLMResponse:
        try:
            message = _client(api_key).beta.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                # Small, bounded edits: low effort keeps the request inside the 60 s limit.
                output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIError as exc:
            raise _translate(exc, api_key) from exc
        text = "".join(block.text for block in message.content if block.type == "text")
        return LLMResponse(
            text,
            message.usage.input_tokens,
            message.usage.output_tokens,
            refused=message.stop_reason == "refusal",
        )
