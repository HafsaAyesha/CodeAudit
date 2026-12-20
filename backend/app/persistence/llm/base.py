"""Provider-independent LLM interface (SDS: LLMProvider; CON-6).

Every call to an LLM goes through an LLMProvider. Adapters translate provider errors into
ProviderError kinds so the fix service can apply one retry policy (FR18.3, FR18.9).
"""

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

# Error kinds, matching llm_requests.outcome.
TIMEOUT = "TIMEOUT"
RATE_LIMITED = "RATE_LIMITED"
AUTH_ERROR = "AUTH_ERROR"
QUOTA_EXCEEDED = "QUOTA_EXCEEDED"
OTHER_ERROR = "OTHER_ERROR"
UNREACHABLE = "UNREACHABLE"  # network failure; recorded as OTHER_ERROR
# The key works but CodeAudit's model is not available to it; recorded as OTHER_ERROR.
MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
RETRYABLE = (TIMEOUT, RATE_LIMITED, UNREACHABLE)


# Shapes of provider API keys (Gemini "AIza...", OpenAI "sk-..." and "sk-proj-...", Anthropic
# "sk-ant-..."), and any value after "Bearer".
_KEY_SHAPES = re.compile(r"AIza[0-9A-Za-z_\-]{8,}|\bsk-[0-9A-Za-z_\-]{8,}|(?i:bearer)\s+\S+")


def without_key(message: str, api_key: str | None) -> str:
    """A provider's error text with the caller's key and anything shaped like a key removed,
    so it can be shown and recorded (SEC-3, SEC-4). Providers aren't known to echo keys on
    the statuses whose text CodeAudit shows; this is an engineering safeguard."""
    if api_key and len(api_key) >= 8:
        message = message.replace(api_key, "[key removed]")
    return _KEY_SHAPES.sub("[key removed]", message)


class ProviderError(Exception):
    def __init__(self, kind: str, message: str, temporary: bool | None = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        # Server errors (5xx) are OTHER_ERROR but still temporary.
        self.temporary = kind in RETRYABLE if temporary is None else temporary

    @property
    def outcome(self) -> str:
        return OTHER_ERROR if self.kind in (UNREACHABLE, MODEL_UNAVAILABLE) else self.kind


@dataclass
class LLMResponse:
    text: str
    tokens_sent: int | None
    tokens_received: int | None
    # True when the provider declined the request (e.g. a safety refusal).
    refused: bool = False


class LLMProvider(ABC):
    name: str  # GEMINI | OPENAI | ANTHROPIC | LOCAL
    label: str  # Gemini | OpenAI | Anthropic | Local LLM

    @property
    @abstractmethod
    def model(self) -> str: ...

    @abstractmethod
    def verify_key(self, api_key: str) -> None:
        """Make a minimal request that checks the key (and access to the model).
        Raises ProviderError."""

    @abstractmethod
    def generate(self, api_key: str, system: str, prompt: str, max_tokens: int) -> LLMResponse:
        """Raises ProviderError."""
