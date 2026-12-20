"""Local LLM adapter: any OpenAI-compatible server the user runs (Ollama, LM Studio, vLLM,
llama.cpp). Unlike the hosted providers, the user chooses the address and the model.

The credential passed in place of an API key is the JSON from `pack`: the server address,
the model name and an optional key. CodeAudit's server makes the call, so the address must
be reachable from it: localhost works only when CodeAudit itself runs on that machine.
"""

import ipaddress
import json
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from app.core.config import get_settings
from app.persistence.llm import http
from app.persistence.llm.base import (
    MODEL_UNAVAILABLE,
    UNREACHABLE,
    LLMProvider,
    LLMResponse,
    ProviderError,
)

LABEL = "Local LLM"


@dataclass
class LocalConfig:
    base_url: str
    model: str
    api_key: str = ""


def pack(config: LocalConfig) -> str:
    return json.dumps(
        {"base_url": config.base_url, "model": config.model, "api_key": config.api_key}
    )


def unpack(credential: str) -> LocalConfig:
    data = json.loads(credential)
    return LocalConfig(data["base_url"], data["model"], data.get("api_key") or "")


class UnsafeAddress(ValueError):
    pass


def check_address(base_url: str) -> str:
    """The address, normalised, if CodeAudit may call it. Raises UnsafeAddress.

    In production the server must not be steered at its own network (SSRF): the address must
    be https and every IP its host resolves to must be public. Elsewhere (running CodeAudit
    on your own machine) http and localhost are allowed, which is what Ollama serves."""
    url = base_url.strip().rstrip("/")
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeAddress("Enter the server address, for example http://localhost:11434/v1.")
    if not get_settings().is_production:
        return url
    if parts.scheme != "https":
        raise UnsafeAddress("Use an https:// address. The live site can't call plain http.")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        raise UnsafeAddress("That address can't be found. Check the host name.") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise UnsafeAddress(
                "The live site can't reach private or local addresses such as localhost. "
                "Expose your model through a public https address, or run CodeAudit locally."
            )
    return url


def _headers(config: LocalConfig) -> dict[str, str]:
    return {"Authorization": f"Bearer {config.api_key}"} if config.api_key else {}


def _client(config: LocalConfig) -> httpx.Client:
    try:
        base = check_address(config.base_url)
    except UnsafeAddress as exc:
        # Checked again on every call, so a host can't later point somewhere private.
        raise ProviderError(UNREACHABLE, str(exc)) from None
    return http.client(base)


class LocalProvider(LLMProvider):
    name = "LOCAL"
    label = LABEL

    @property
    def model(self) -> str:
        return "Chosen by you"

    def verify_key(self, api_key: str) -> None:
        """Lists the server's models and checks the chosen one is among them."""
        config = unpack(api_key)
        with _client(config) as c:
            response = http.send(self.label, c, "GET", "/models", headers=_headers(config))
        http.raise_for(self.label, response)
        try:
            ids = {m.get("id") for m in response.json().get("data") or []}
        except (ValueError, AttributeError):
            raise ProviderError(
                UNREACHABLE, "That address didn't answer like an OpenAI-compatible server."
            ) from None
        if ids and config.model not in ids:
            raise ProviderError(
                MODEL_UNAVAILABLE, f"The server doesn't have the model {config.model}."
            )

    def generate(self, api_key: str, system: str, prompt: str, max_tokens: int) -> LLMResponse:
        config = unpack(api_key)
        body = {
            "model": config.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
            "stream": False,
        }
        with _client(config) as c:
            response = http.send(
                self.label, c, "POST", "/chat/completions", headers=_headers(config), json=body
            )
        http.raise_for(self.label, response)
        data = response.json()
        usage = data.get("usage") or {}
        choices = data.get("choices") or [{}]
        message = choices[0].get("message") or {}
        return LLMResponse(
            message.get("content") or "",
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            refused=bool(message.get("refusal")),
        )
