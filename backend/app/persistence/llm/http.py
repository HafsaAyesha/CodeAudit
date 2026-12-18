"""Shared HTTP handling for the adapters that call provider REST APIs with httpx."""

import httpx

from app.core.config import get_settings
from app.persistence.llm.base import (
    AUTH_ERROR,
    MODEL_UNAVAILABLE,
    OTHER_ERROR,
    QUOTA_EXCEEDED,
    RATE_LIMITED,
    TIMEOUT,
    UNREACHABLE,
    ProviderError,
    without_key,
)

# Tests replace this to answer requests without the network.
_transport: httpx.BaseTransport | None = None


def set_transport(transport: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = transport


def client(base_url: str) -> httpx.Client:
    return httpx.Client(
        base_url=base_url,
        timeout=get_settings().llm_timeout_seconds,
        transport=_transport,
    )


def _sent_key(response: httpx.Response) -> str | None:
    try:
        headers = response.request.headers
    except RuntimeError:  # a response built without a request
        return None
    key = headers.get("x-goog-api-key") or headers.get("authorization", "")
    return key.removeprefix("Bearer ") or None


def error_message(response: httpx.Response) -> str:
    """The provider's own error text, without the key the request carried (SEC-3, SEC-4)."""
    return without_key(_raw_message(response), _sent_key(response))[:300]


def _raw_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:300] or f"HTTP {response.status_code}"
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or err.get("status") or err)[:300]
    if isinstance(err, str):
        return err[:300]
    return f"HTTP {response.status_code}"


def send(label: str, c: httpx.Client, method: str, url: str, **kwargs) -> httpx.Response:
    try:
        return c.request(method, url, **kwargs)
    except httpx.TimeoutException as exc:
        raise ProviderError(TIMEOUT, f"{label} did not respond in time.") from exc
    except httpx.HTTPError as exc:
        raise ProviderError(UNREACHABLE, f"Couldn't reach {label}.") from exc


def raise_for(label: str, response: httpx.Response, *, quota: bool = False) -> None:
    """Map an error response to a ProviderError. `quota` marks a 429 known to mean the
    account's quota is used up rather than a short-term rate limit."""
    status = response.status_code
    if status < 400:
        return
    message = error_message(response)
    if status in (401, 403):
        # The provider's text is left out: it can echo part of the key.
        raise ProviderError(AUTH_ERROR, f"{label} rejected the API key.")
    if status == 404:
        raise ProviderError(
            MODEL_UNAVAILABLE, f"{label} doesn't offer CodeAudit's model to this key."
        )
    if status == 402 or (status == 429 and quota):
        raise ProviderError(QUOTA_EXCEEDED, f"Your {label} quota is used up: {message}")
    if status == 429:
        raise ProviderError(RATE_LIMITED, f"{label} rate limit reached: {message}")
    if status == 408 or status == 504:
        raise ProviderError(TIMEOUT, f"{label} did not respond in time.")
    if status >= 500:
        raise ProviderError(OTHER_ERROR, f"{label} had a temporary error: {message}", True)
    raise ProviderError(OTHER_ERROR, f"{label} returned an error: {message}")
