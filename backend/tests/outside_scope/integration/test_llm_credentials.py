"""SEC-2, SEC-3 and SEC-4 on passwords, LLM API keys and the LLM provider path (M1, M4).

SRS 2.0 Section 2.7:

- SEC-2: "Data exchanged between the browser, CodeAudit, GitHub and LLM providers shall not
  be readable or modifiable by a third party on the network." CI-2 adds: "CodeAudit shall
  communicate with GitHub and LLM providers only over HTTPS using TLS 1.2 or higher."
- SEC-3: "User passwords, LLM API keys and GitHub App credentials shall remain unreadable to
  anyone who obtains a copy of the database, backups or logs."
- SEC-4: "LLM API keys and GitHub credentials shall never be returned to the browser after
  they are saved."

SDS 3.5: "Passwords are stored only as Argon2 hashes, and provider API keys only in
Fernet-encrypted form, with the encryption key held in the server environment and never in
the database (SEC-3)."

The GitHub side is covered by ``test_m6_credentials.py``. Here the whole M1 and M4 flow runs
through the real Gemini, OpenAI and Anthropic adapters against fake provider servers:
register, log in, change the password, reset it, save a key for each provider, then request
fixes while each provider answers success, a 400, rate limits, a temporary error, a used-up
quota and finally rejects the key. The fake providers echo the caller's key in every error
message, which is the worst case. The test then looks for every password, every key and the
Fernet key in every response, every log line and traceback, and every column of every table.

- Passwords and keys stored only as Argon2 hashes and Fernet tokens: SRS SEC-3, SDS 3.5.
- No secret in responses: SRS SEC-4 (keys) and SEC-3 (no password in what a browser sees is
  our extension of it: the browser is not a database or log, but nothing should ever echo it).
- No secret in logs or table rows: SRS SEC-3.
- Removing a provider's echo of the key from its error text: engineering safeguard. No
  provider is known to echo a key on these statuses (OpenAI does on a 401, which was already
  handled); the safeguard makes the result not depend on that.
- LLM provider URLs refused unless https:// in production: SRS SEC-2 and CI-2, a
  configuration check (``tests/outside_scope/unit/test_config.py``). TLS versions come from the
  hosts.
"""

import json
import logging
import re

import anthropic
import httpx
import httpx2
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select, text

from app.business.services.fixes import fixes as fix_service
from app.business.transactions import new_unit_of_work
from app.business.workflows.fix_generation import generate
from app.core.config import get_settings
from app.persistence.database.models import Base, LLMRequest, ProviderKey, User
from app.persistence.database.session import get_engine
from app.persistence.llm import anthropic as anthropic_adapter
from app.persistence.llm import http as llm_http
from app.persistence.security import encryption
from tests.conftest import login, register
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures)
    analysers,
    inline,
    scan,
    upload_project,
)

FIRST, SECOND, THIRD = "Secret123", "Changed456", "ResetPass789"
KEYS = {
    "GEMINI": "AIzaSyD-gemini-secret-key-7a1b",
    "OPENAI": "sk-proj-openai-secret-key-9c2d",
    "ANTHROPIC": "sk-ant-api03-anthropic-secret-4e5f",
}
FERNET_KEY = Fernet.generate_key().decode()

ANSWER = (
    "<explanation>Parses the value as an integer.</explanation>\n"
    "<code>\ndef run(x):\n    return int(x)\n</code>"
)
BAD = b"def run(x):\n    return eval(x)\n"


class FakeProviders:
    """Gemini and OpenAI over httpx, Anthropic over the SDK's httpx2. Key checks always pass.
    Each generation call takes the next planned status; error bodies echo the caller's key."""

    def __init__(self):
        self.plan: list[int] = []
        self.seen_keys: list[str] = []

    @staticmethod
    def _key(headers) -> str:
        if "x-goog-api-key" in headers:
            return headers["x-goog-api-key"]
        if "x-api-key" in headers:
            return headers["x-api-key"]
        return headers.get("authorization", "").removeprefix("Bearer ")

    def answer(self, method: str, host: str, path: str, headers) -> tuple[int, dict]:
        key = self._key(headers)
        self.seen_keys.append(key)
        generating = method == "POST"
        if not generating:  # verify_key
            if "anthropic" in host:
                return 200, {
                    "type": "model",
                    "id": get_settings().anthropic_model,
                    "display_name": "m",
                    "created_at": "2026-01-01T00:00:00Z",
                }
            return 200, {"name": "models/m"}
        status = self.plan.pop(0) if self.plan else 200
        if status == 200:
            return 200, self._success(host)
        echo = f"Request with key {key} (Authorization: Bearer {key}) failed."
        if status == 429 and "quota" in self.plan_note:
            echo = f"insufficient_quota for {key}; credit balance too low."
        body = {"error": {"message": echo, "type": "error", "code": "x"}}
        if "anthropic" in host:
            kind = {400: "invalid_request_error", 401: "authentication_error"}.get(
                status, "api_error"
            )
            body = {"type": "error", "error": {"type": kind, "message": echo}}
        if status == 429 and "quota" in self.plan_note and "openai" in host:
            body["error"]["code"] = "insufficient_quota"
        if status == 429 and "quota" in self.plan_note and "googleapis" in host:
            body["error"]["details"] = [{"violations": [{"quotaId": "GenerateRequestsPerDay"}]}]
        return status, body

    plan_note = ""

    @staticmethod
    def _success(host: str) -> dict:
        if "anthropic" in host:
            return {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": get_settings().anthropic_model,
                "content": [{"type": "text", "text": ANSWER}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 5},
            }
        if "openai" in host:
            return {
                "output": [
                    {"type": "message", "content": [{"type": "output_text", "text": ANSWER}]}
                ],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            }
        return {
            "candidates": [{"content": {"parts": [{"text": ANSWER}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
        }


@pytest.fixture
def providers(monkeypatch):
    fake = FakeProviders()

    def httpx_handler(request: httpx.Request) -> httpx.Response:
        status, body = fake.answer(
            request.method, request.url.host, request.url.path, request.headers
        )
        return httpx.Response(status, json=body)

    def httpx2_handler(request):
        status, body = fake.answer(
            request.method, request.url.host, request.url.path, request.headers
        )
        return httpx2.Response(status, json=body)

    monkeypatch.setattr(get_settings(), "fernet_key", FERNET_KEY)
    encryption._fernet.cache_clear()
    llm_http.set_transport(httpx.MockTransport(httpx_handler))
    anthropic_adapter.set_http_client(
        anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(httpx2_handler))
    )
    yield fake
    llm_http.set_transport(None)
    anthropic_adapter.set_http_client(None)
    encryption._fernet.cache_clear()


@pytest.fixture
def fix_inline(monkeypatch):
    def run(jobs):
        session = new_unit_of_work()
        try:
            generate(session, jobs)
        finally:
            session.close()

    monkeypatch.setattr(fix_service, "_enqueue", run)


@pytest.fixture
def outbox(monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr(
        "app.business.services.authentication.auth.send_email",
        lambda to, subject, body: sent.append(body),
    )
    return sent


@pytest.fixture
def seen(client):
    """Every response the browser receives: status line, headers and body."""
    responses: list[str] = []

    def keep(response: httpx.Response) -> None:
        response.read()
        responses.append(f"{response.status_code} {dict(response.headers)} {response.text}")

    client.event_hooks["response"].append(keep)
    return responses


def _secrets() -> dict[str, str]:
    return {
        "first password": FIRST,
        "second password": SECOND,
        "third password": THIRD,
        **{f"{name} key": key for name, key in KEYS.items()},
        "Fernet key": FERNET_KEY,
    }


def _table_text() -> str:
    """Every column of every row of every table, as one string."""
    parts: list[str] = []
    with get_engine().connect() as conn:
        for table in Base.metadata.sorted_tables:
            for row in conn.execute(table.select()):
                for value in row:
                    if isinstance(value, bytes | memoryview):
                        value = bytes(value).decode("latin-1")
                    parts.append(str(value))
        # Anything that isn't in the models, such as an Alembic table.
        names = conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'"))
        known = {t.name for t in Base.metadata.sorted_tables}
        for (name,) in names:
            if name not in known:
                parts.extend(str(r) for r in conn.execute(text(f'SELECT * FROM "{name}"')))
    return "\n".join(parts)


def _request_fix(client, project_id: int, finding_id: str, provider: str) -> dict:
    response = client.post(
        f"/api/projects/{project_id}/fixes",
        json={"finding_ids": [finding_id], "provider": provider},
    )
    assert response.status_code == 202, response.text
    cards = client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    return next(c for c in cards if c["finding"]["id"] == finding_id)


def _regenerate(client, project_id: int, card_id: int) -> dict:
    response = client.post(f"/api/projects/{project_id}/fixes/{card_id}/regenerate")
    assert response.status_code == 202, response.text
    cards = client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    return next(c for c in cards if c["id"] == card_id)


def test_no_password_or_llm_key_reaches_a_response_log_or_table(
    client, providers, inline, fix_inline, outbox, seen, caplog, db
):
    caplog.set_level(logging.DEBUG)

    # M1: register, log in, change the password, reset it, log in again.
    assert register(client, password=FIRST).status_code == 201
    assert login(client, password=FIRST).status_code == 200
    changed = client.post(
        "/api/me/password",
        json={"current_password": FIRST, "new_password": SECOND, "confirm_password": SECOND},
    )
    assert changed.status_code == 204, changed.text
    client.post("/api/auth/forgot-password", json={"email": "sara@example.com"})
    token = re.search(r"token=(\S+)", outbox[-1]).group(1)
    reset = client.post(
        "/api/auth/reset-password",
        json={"token": token, "password": THIRD, "confirm_password": THIRD},
    )
    assert reset.status_code == 200, reset.text
    assert login(client, password=SECOND).status_code == 401  # wrong password, also checked
    assert login(client, password=THIRD).status_code == 200

    # M1: save a key for each provider through the real adapters.
    for provider, key in KEYS.items():
        response = client.put(f"/api/me/llm-providers/{provider}", json={"api_key": key})
        assert response.status_code == 200, response.text
    assert set(providers.seen_keys) == set(KEYS.values())  # the real keys went to the providers

    # M4: one finding per provider, each through every outcome.
    files = {f"app/m{i}.py": BAD for i in range(3)}
    project_id, _ = upload_project(client, files)
    scan(client, project_id)
    findings = client.get(f"/api/projects/{project_id}/findings").json()["items"]
    assert len(findings) >= 3
    reasons: list[str] = []
    for finding, provider in zip(findings, KEYS, strict=False):
        providers.plan, providers.plan_note = [200], ""
        card = _request_fix(client, project_id, finding["id"], provider)
        assert card["status"] == "READY", card
        # 400, then two temporary errors in a row (500 and 503), then two rate limits.
        for plan in ([400], [500, 503], [429, 429]):
            providers.plan, providers.plan_note = list(plan), ""
            card = _regenerate(client, project_id, card["id"])
            assert card["status"] == "FAILED", (provider, plan, card)
            reasons.append(card["failure_reason"])
        providers.plan, providers.plan_note = [429], "quota"
        if provider == "ANTHROPIC":
            providers.plan = [400]  # Anthropic reports a used-up balance as a 400
        card = _regenerate(client, project_id, card["id"])
        assert card["status"] == "FAILED"
        reasons.append(card["failure_reason"])
        providers.plan, providers.plan_note = [401], ""
        card = _regenerate(client, project_id, card["id"])
        assert card["status"] == "FAILED" and "rejected" in card["failure_reason"]
        assert providers.plan == []
    client.get("/api/me/llm-providers")
    client.get("/api/me")

    # The providers' text is still shown (FR18.3 reasons), with their echo of the key removed.
    assert all("[key removed]" in r for r in reasons), reasons

    # SEC-3, SDS 3.5: how the secrets are stored.
    user = db.scalar(select(User))
    assert user.password_hash.startswith("$argon2")
    fernet = Fernet(FERNET_KEY.encode())
    stored = {
        k.provider: fernet.decrypt(k.encrypted_key).decode()
        for k in db.scalars(select(ProviderKey))
    }
    assert stored == KEYS
    assert db.scalars(select(LLMRequest)).first() is not None

    tables = _table_text()
    responses = "\n".join(seen)
    logs = caplog.text
    for name, secret in _secrets().items():
        assert secret not in responses, f"{name} returned to the browser"
        assert secret not in logs, f"{name} in the logs"
        assert secret not in tables, f"{name} in the database"
    assert len(seen) > 40 and json.dumps(reasons)  # the sweep really looked at the flow
