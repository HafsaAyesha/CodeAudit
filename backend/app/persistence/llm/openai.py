"""OpenAI adapter (REST Responses API)."""

import httpx

from app.core.config import get_settings
from app.persistence.llm import http
from app.persistence.llm.base import LLMProvider, LLMResponse


def _quota_exhausted(response: httpx.Response) -> bool:
    try:
        error = response.json().get("error") or {}
    except ValueError:
        return False
    return error.get("code") == "insufficient_quota" or error.get("type") == "insufficient_quota"


class OpenAIProvider(LLMProvider):
    name = "OPENAI"
    label = "OpenAI"

    @property
    def model(self) -> str:
        return get_settings().openai_model

    def _check(self, response: httpx.Response) -> None:
        http.raise_for(self.label, response, quota=_quota_exhausted(response))

    def verify_key(self, api_key: str) -> None:
        with http.client(get_settings().openai_api_url) as c:
            response = http.send(
                self.label,
                c,
                "GET",
                f"/v1/models/{self.model}",
                headers={"Authorization": f"Bearer {api_key}"},
            )
        self._check(response)

    def generate(self, api_key: str, system: str, prompt: str, max_tokens: int) -> LLMResponse:
        body = {
            "model": self.model,
            "instructions": system,
            "input": prompt,
            "max_output_tokens": max_tokens,
            "store": False,
        }
        with http.client(get_settings().openai_api_url) as c:
            response = http.send(
                self.label,
                c,
                "POST",
                "/v1/responses",
                headers={"Authorization": f"Bearer {api_key}"},
                json=body,
            )
        self._check(response)
        data = response.json()
        usage = data.get("usage") or {}
        texts: list[str] = []
        refused = False
        for item in data.get("output") or []:
            if item.get("type") != "message":
                continue
            for part in item.get("content") or []:
                if part.get("type") == "output_text":
                    texts.append(part.get("text", ""))
                elif part.get("type") == "refusal":
                    refused = True
        return LLMResponse(
            "".join(texts), usage.get("input_tokens"), usage.get("output_tokens"), refused=refused
        )
