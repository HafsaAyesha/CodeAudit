"""Google Gemini adapter (REST generateContent)."""

import json

import httpx

from app.core.config import get_settings
from app.persistence.llm import http
from app.persistence.llm.base import AUTH_ERROR, LLMProvider, LLMResponse, ProviderError


def _quota_exhausted(response: httpx.Response) -> bool:
    """Gemini answers 429 RESOURCE_EXHAUSTED for both short-term limits and used-up quotas;
    daily quotas are named in the QuotaFailure details."""
    try:
        details = response.json().get("error", {}).get("details", [])
    except ValueError:
        return False
    text = json.dumps(details)
    return "PerDay" in text or "billing" in text.lower()


class GeminiProvider(LLMProvider):
    name = "GEMINI"
    label = "Gemini"

    @property
    def model(self) -> str:
        return get_settings().gemini_model

    def _check(self, response: httpx.Response) -> None:
        if response.status_code == 400 and (
            "API_KEY_INVALID" in response.text or "API key not valid" in response.text
        ):
            raise ProviderError(AUTH_ERROR, "Gemini rejected the API key.")
        http.raise_for(self.label, response, quota=_quota_exhausted(response))

    def verify_key(self, api_key: str) -> None:
        with http.client(get_settings().gemini_api_url) as c:
            response = http.send(
                self.label,
                c,
                "GET",
                f"/v1beta/models/{self.model}",
                headers={"x-goog-api-key": api_key},
            )
        self._check(response)

    def generate(self, api_key: str, system: str, prompt: str, max_tokens: int) -> LLMResponse:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": max_tokens},
        }
        with http.client(get_settings().gemini_api_url) as c:
            response = http.send(
                self.label,
                c,
                "POST",
                f"/v1beta/models/{self.model}:generateContent",
                headers={"x-goog-api-key": api_key},
                json=body,
            )
        self._check(response)
        data = response.json()
        usage = data.get("usageMetadata") or {}
        sent = usage.get("promptTokenCount")
        received = usage.get("candidatesTokenCount")
        if usage.get("thoughtsTokenCount"):
            received = (received or 0) + usage["thoughtsTokenCount"]
        candidates = data.get("candidates") or []
        if not candidates:
            return LLMResponse("", sent, received, refused=True)
        candidate = candidates[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        refused = candidate.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST")
        return LLMResponse(text, sent, received, refused=refused)
