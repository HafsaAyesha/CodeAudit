"""Local LLM provider: an OpenAI-compatible server the user runs (requested by the product
owner on 2026-12-20; extends FR3.22 to FR3.25). The server is a fake (httpx.MockTransport)."""

import json

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.persistence.database.models import ProviderKey
from app.persistence.llm import get_provider, local
from app.persistence.llm import http as llm_http

URL = "http://localhost:11434/v1"


class FakeServer:
    def __init__(self, models=("llama3.1:8b",), status=200, reply="Patched code"):
        self.models = list(models)
        self.status = status
        self.reply = reply
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": "nope"}})
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in self.models]})
        body = json.loads(request.content)
        assert body["model"] in self.models
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": self.reply}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7},
            },
        )


@pytest.fixture
def server():
    fake = FakeServer()
    llm_http.set_transport(httpx.MockTransport(fake))
    yield fake
    llm_http.set_transport(None)


def save(client, **body):
    return client.put("/api/me/llm-providers/LOCAL", json=body)


def local_card(response):
    return next(p for p in response.json()["providers"] if p["provider"] == "LOCAL")


def test_local_llm_is_listed_as_user_configured(user_client):
    card = local_card(user_client.get("/api/me/llm-providers"))
    assert card["label"] == "Local LLM"
    assert card["user_configured"] is True
    assert card["status"] == "NOT_CONFIGURED"


def test_save_checks_the_model_and_keeps_address_and_model(user_client, server, db):
    response = save(user_client, base_url=URL + "/", model="llama3.1:8b")
    assert response.status_code == 200, response.text
    card = local_card(response)
    assert (card["status"], card["base_url"], card["model"]) == ("VERIFIED", URL, "llama3.1:8b")
    assert card["is_default"] is True  # first verified provider becomes the default
    assert server.requests[0].url == httpx.URL(URL + "/models")
    assert "authorization" not in server.requests[0].headers  # no key given
    row = db.scalar(select(ProviderKey).where(ProviderKey.provider == "LOCAL"))
    assert URL.encode() not in row.encrypted_key  # stored encrypted


def test_optional_key_is_sent_as_bearer(user_client, server):
    assert (
        save(user_client, base_url=URL, model="llama3.1:8b", api_key="lm-studio-1234").status_code
        == 200
    )
    assert server.requests[0].headers["authorization"] == "Bearer lm-studio-1234"


def test_unknown_model_is_refused_next_to_the_model_field(user_client, server):
    response = save(user_client, base_url=URL, model="mistral")
    assert response.status_code == 422
    assert (
        response.json()["detail"]["fields"]["model"] == "The server doesn't have the model mistral."
    )


def test_address_and_model_are_required(user_client, server):
    assert "base_url" in save(user_client, model="x").json()["detail"]["fields"]
    assert "model" in save(user_client, base_url=URL).json()["detail"]["fields"]
    assert server.requests == []


def test_unreachable_server_is_shown_on_the_address(user_client):
    def refuse(_request):
        raise httpx.ConnectError("refused")

    llm_http.set_transport(httpx.MockTransport(refuse))
    try:
        response = save(user_client, base_url=URL, model="llama3.1:8b")
    finally:
        llm_http.set_transport(None)
    assert response.status_code == 422
    assert response.json()["detail"]["fields"]["base_url"] == "Couldn't reach Local LLM."


def test_rejected_key_is_shown_on_the_key(user_client, server):
    server.status = 401
    response = save(user_client, base_url=URL, model="llama3.1:8b", api_key="wrong-key-1")
    assert response.json()["detail"]["fields"]["api_key"] == "The server rejected this key."


def test_generate_uses_chat_completions(server):
    credential = local.pack(local.LocalConfig(URL, "llama3.1:8b"))
    response = get_provider("LOCAL").generate(credential, "system", "prompt", 100)
    assert (response.text, response.tokens_sent, response.tokens_received) == (
        "Patched code",
        11,
        7,
    )
    sent = json.loads(server.requests[0].content)
    assert server.requests[0].url == httpx.URL(URL + "/chat/completions")
    assert [m["role"] for m in sent["messages"]] == ["system", "user"]


@pytest.mark.parametrize(
    "url, message",
    [
        ("http://example.com/v1", "Use an https:// address"),
        ("https://localhost:11434/v1", "can't reach private or local addresses"),
        ("https://127.0.0.1/v1", "can't reach private or local addresses"),
        ("https://10.0.0.5/v1", "can't reach private or local addresses"),
        ("https://169.254.169.254/latest", "can't reach private or local addresses"),
        ("ftp://example.com", "Enter the server address"),
    ],
)
def test_production_refuses_unsafe_addresses(monkeypatch, url, message):
    """SSRF: on the live server, only public https addresses can be called."""
    monkeypatch.setattr(get_settings(), "environment", "production")
    with pytest.raises(local.UnsafeAddress, match=message):
        local.check_address(url)


def test_production_allows_a_public_https_address(monkeypatch):
    monkeypatch.setattr(get_settings(), "environment", "production")
    monkeypatch.setattr(
        local.socket, "getaddrinfo", lambda *_a, **_k: [(2, 1, 6, "", ("93.184.216.34", 443))]
    )
    assert (
        local.check_address("https://my-model.example.com/v1/") == "https://my-model.example.com/v1"
    )


def test_fix_request_records_the_users_model(user_client, server, db):
    from app.business.services.profile import provider_keys
    from app.business.transactions import new_unit_of_work

    assert save(user_client, base_url=URL, model="llama3.1:8b").status_code == 200
    user_id = db.scalar(select(ProviderKey.user_id))
    uow = new_unit_of_work()
    try:
        assert provider_keys.model_for(uow, user_id, "LOCAL") == "llama3.1:8b"
        assert provider_keys.model_for(uow, user_id, "OPENAI") == get_provider("OPENAI").model
    finally:
        uow.close()
