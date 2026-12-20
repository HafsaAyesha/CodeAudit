"""Provider keys (MK3.4), the provider adapters and AI fix generation (MK9.1)."""

import json

import anthropic
import httpx
import httpx2
import pytest
from sqlalchemy import select

from app.business.services.fixes import context as fix_context
from app.business.services.fixes import fixes as fix_service
from app.business.services.fixes.prompt import UnusableResponse, parse_response
from app.business.services.profile import provider_keys
from app.business.transactions import UnitOfWork, new_unit_of_work
from app.business.workflows.fix_generation import generate
from app.persistence import llm
from app.persistence.database.models import FixSuggestion, LLMRequest, ProviderKey
from app.persistence.llm import anthropic as anthropic_adapter
from app.persistence.llm import http as llm_http
from app.persistence.llm.base import (
    AUTH_ERROR,
    MODEL_UNAVAILABLE,
    QUOTA_EXCEEDED,
    RATE_LIMITED,
    TIMEOUT,
    LLMProvider,
    LLMResponse,
    ProviderError,
)
from app.persistence.repositories import provider_keys as keys_repo
from app.persistence.security import encryption as crypto
from tests.conftest import login, register
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures)
    analysers,
    inline,
    new_version,
    scan,
    upload_project,
)

# ------------------------------------------------------------------ fake provider

GOOD_ANSWER = """<explanation>Parses the value as an integer instead of evaluating it.</explanation>
<imports>
</imports>
<code>
def run(x):
    return int(x)
</code>"""


class FakeProvider(LLMProvider):
    """Answers from a queue; each item is a ProviderError to raise or a reply text."""

    def __init__(self, name: str, label: str):
        self.name = name
        self.label = label
        self.replies: list = []
        self.prompts: list[str] = []
        self.verified: list[str] = []
        self.verify_error: ProviderError | None = None

    @property
    def model(self) -> str:
        return f"{self.name.lower()}-test-model"

    def verify_key(self, api_key: str) -> None:
        self.verified.append(api_key)
        if self.verify_error:
            raise self.verify_error

    def generate(self, api_key, system, prompt, max_tokens) -> LLMResponse:
        self.prompts.append(prompt)
        reply = self.replies.pop(0) if self.replies else GOOD_ANSWER
        if isinstance(reply, ProviderError):
            raise reply
        return LLMResponse(reply, 120, 40)


@pytest.fixture
def fake(monkeypatch):
    fakes = {n: FakeProvider(n, n.title()) for n in ("GEMINI", "OPENAI", "ANTHROPIC", "LOCAL")}
    monkeypatch.setattr(llm, "_PROVIDERS", fakes)
    return fakes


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
def fix_queued(monkeypatch):
    monkeypatch.setattr(fix_service, "_enqueue", lambda jobs: None)


BAD = b"import os\n\n\ndef run(x):\n    return eval(x)\n"


def add_key(client, provider="GEMINI", key="AIza-test-key-3fQa"):
    return client.put(f"/api/me/llm-providers/{provider}", json={"api_key": key})


def scanned_project(client) -> tuple[int, int, list[dict]]:
    project_id, repo_id = upload_project(client, {"app/a.py": BAD})
    scan(client, project_id)
    items = client.get(f"/api/projects/{project_id}/findings").json()["items"]
    return project_id, repo_id, items


# ------------------------------------------------------------------ provider keys


def test_providers_listed_with_model_and_notice(user_client, fake):
    body = user_client.get("/api/me/llm-providers").json()
    assert [p["provider"] for p in body["providers"]] == ["GEMINI", "OPENAI", "ANTHROPIC", "LOCAL"]
    assert all(p["status"] == "NOT_CONFIGURED" for p in body["providers"])
    assert body["providers"][0]["model"] == "gemini-test-model"
    assert "billed to your own provider account" in body["notice"]
    assert body["default_provider"] is None


def test_save_key_verifies_encrypts_and_shows_last_four(user_client, fake, db):
    response = add_key(user_client)
    assert response.status_code == 200, response.text
    gemini = response.json()["providers"][0]
    assert gemini["status"] == "VERIFIED" and gemini["key_last_four"] == "3fQa"
    assert gemini["is_default"] and response.json()["default_provider"] == "GEMINI"
    assert "AIza-test-key-3fQa" not in response.text
    assert fake["GEMINI"].verified == ["AIza-test-key-3fQa"]
    stored = db.scalar(select(ProviderKey))
    assert b"AIza-test-key" not in stored.encrypted_key


def test_rejected_key_is_not_saved(user_client, fake, db):
    fake["OPENAI"].verify_error = ProviderError(AUTH_ERROR, "bad key")
    response = add_key(user_client, "OPENAI", "sk-wrong-key-1234")
    assert response.status_code == 422
    assert response.json()["detail"]["message"] == "The provider rejected this key."
    assert db.scalar(select(ProviderKey)) is None


def test_unreachable_provider_shows_error_and_saves_nothing(user_client, fake, db):
    fake["OPENAI"].verify_error = ProviderError("UNREACHABLE", "Couldn't reach OpenAI.")
    response = add_key(user_client, "OPENAI", "sk-good-key-1234")
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "provider_unreachable"
    assert "Couldn't reach Openai" in response.json()["detail"]["message"]
    assert db.scalar(select(ProviderKey)) is None


@pytest.mark.parametrize(
    ("kind", "status", "code"),
    [
        (QUOTA_EXCEEDED, 422, "quota_exceeded"),
        (MODEL_UNAVAILABLE, 422, "model_unavailable"),
        (RATE_LIMITED, 503, "rate_limited"),
        (TIMEOUT, 504, "provider_timeout"),
        ("OTHER_ERROR", 502, "provider_unreachable"),
    ],
)
def test_each_check_failure_has_its_own_safe_error(user_client, fake, db, kind, status, code):
    """Step 8.4: a used-up quota, a missing model, a rate limit and a timeout are not shown as
    an invalid key, and the provider's own text (which may echo the key) is never returned."""
    secret = "sk-secret-value-7777"
    fake["OPENAI"].verify_error = ProviderError(kind, f"provider said {secret}")
    response = add_key(user_client, "OPENAI", secret)
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code
    assert secret not in response.text and "provider said" not in response.text
    assert db.scalar(select(ProviderKey)) is None


def test_failed_replacement_keeps_the_saved_key(user_client, fake, db):
    add_key(user_client, "GEMINI", "first-key-AAAA")
    fake["GEMINI"].verify_error = ProviderError(AUTH_ERROR, "bad key")
    assert add_key(user_client, "GEMINI", "second-key-BBBB").status_code == 422
    row = db.scalar(select(ProviderKey))
    assert row.key_last_four == "AAAA" and row.status == "VERIFIED" and row.is_default
    assert crypto.decrypt(row.encrypted_key) == "first-key-AAAA"


@pytest.mark.parametrize(
    "key", ["short", "has space in-key", "line\nbreak-key-1", "ключ-ключ-ключ"]
)
def test_malformed_key_is_refused_before_any_request(user_client, fake, key):
    response = add_key(user_client, "OPENAI", key)
    assert response.status_code == 422
    assert response.json()["detail"]["fields"]["api_key"] == "Enter a valid API key."
    assert fake["OPENAI"].verified == []


def test_key_is_never_logged(user_client, fake, caplog):
    secret = "AIza-never-logged-1234"
    caplog.set_level("DEBUG")
    add_key(user_client, "GEMINI", secret)
    fake["OPENAI"].verify_error = ProviderError(AUTH_ERROR, secret)
    add_key(user_client, "OPENAI", secret)
    assert secret not in caplog.text


def test_api_key_for_decrypts_and_marks_unreadable_keys_invalid(user_client, fake, db):
    add_key(user_client, "GEMINI", "AIza-test-key-3fQa")
    uow = UnitOfWork(db)
    key = keys_repo.get(uow, db.scalar(select(ProviderKey.id)))
    assert provider_keys.api_key_for(uow, key) == "AIza-test-key-3fQa"
    key.encrypted_key = b"not-a-fernet-token"
    assert provider_keys.api_key_for(uow, key) is None
    uow.commit()
    body = user_client.get("/api/me/llm-providers").json()["providers"][0]
    assert body["status"] == "INVALID" and not body["is_default"]


def test_default_needs_verified_key_and_moves_on_removal(user_client, fake):
    add_key(user_client, "GEMINI")
    add_key(user_client, "ANTHROPIC", "sk-ant-key-x9Lm")
    body = user_client.get("/api/me/llm-providers").json()
    assert body["default_provider"] == "GEMINI"  # the first key stays the default

    assert (
        user_client.put("/api/me/llm-providers/default", json={"provider": "OPENAI"}).status_code
        == 422
    )
    body = user_client.put("/api/me/llm-providers/default", json={"provider": "ANTHROPIC"}).json()
    assert body["default_provider"] == "ANTHROPIC"

    body = user_client.delete("/api/me/llm-providers/ANTHROPIC").json()
    assert body["default_provider"] == "GEMINI"
    body = user_client.delete("/api/me/llm-providers/GEMINI").json()
    assert body["default_provider"] is None
    assert user_client.delete("/api/me/llm-providers/GEMINI").status_code == 404


def test_replacing_a_key_keeps_one_row(user_client, fake, db):
    add_key(user_client, "GEMINI", "first-key-AAAA")
    add_key(user_client, "GEMINI", "second-key-BBBB")
    rows = db.scalars(select(ProviderKey)).all()
    assert len(rows) == 1 and rows[0].key_last_four == "BBBB"


def test_keys_are_private_to_each_user(client, fake):
    register(client, "a@example.com")
    login(client, "a@example.com")
    add_key(client)
    client.post("/api/auth/logout")
    register(client, "b@example.com")
    login(client, "b@example.com")
    body = client.get("/api/me/llm-providers").json()
    assert body["providers"][0]["status"] == "NOT_CONFIGURED"
    # B can neither remove A's key nor make it their default.
    assert client.delete("/api/me/llm-providers/GEMINI").status_code == 404
    default = client.put("/api/me/llm-providers/default", json={"provider": "GEMINI"})
    assert default.status_code == 422
    client.post("/api/auth/logout")
    login(client, "a@example.com")
    assert client.get("/api/me/llm-providers").json()["default_provider"] == "GEMINI"


def test_provider_keys_need_a_session(client, fake):
    assert client.get("/api/me/llm-providers").status_code == 401
    assert add_key(client).status_code == 401


# ------------------------------------------------------------------ fix requests


def test_request_needs_a_verified_provider(user_client, fake, inline, fix_queued):
    project_id, _, items = scanned_project(user_client)
    response = user_client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "no_provider"


def test_fix_generated_with_bounded_context(user_client, fake, inline, fix_inline, db):
    add_key(user_client)
    project_id, _, items = scanned_project(user_client)
    response = user_client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]}
    )
    assert response.status_code == 202, response.text
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "READY", card
    assert card["provider"] == "GEMINI" and card["model"] == "gemini-test-model"
    assert "-    return eval(x)" in card["diff"] and "+    return int(x)" in card["diff"]
    assert card["explanation"].startswith("Parses the value")
    assert card["finding"]["rule_id"] == "CA-SEC-001"

    prompt = fake["GEMINI"].prompts[0]
    assert "EDITABLE REGION: app/a.py lines 4-5" in prompt
    assert "import os" in prompt and "CA-SEC-001" in prompt

    req = db.scalar(select(LLMRequest))
    assert (req.outcome, req.attempt, req.tokens_sent, req.tokens_received) == (
        "SUCCESS",
        1,
        120,
        40,
    )
    assert req.provider == "GEMINI" and req.model == "gemini-test-model"


def test_only_open_findings_from_latest_scan(user_client, fake, inline, fix_queued):
    add_key(user_client)
    project_id, _, items = scanned_project(user_client)
    fid = items[0]["id"]
    user_client.post(
        f"/api/projects/{project_id}/findings/status",
        json={"finding_ids": [fid], "status": "IGNORED"},
    )
    response = user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [fid]})
    assert response.status_code == 422
    too_many = user_client.post(
        f"/api/projects/{project_id}/fixes",
        json={"finding_ids": [fid] + [f"00000000-0000-0000-0000-{i:012d}" for i in range(10)]},
    )
    assert too_many.status_code == 422
    assert "at most 10" in too_many.json()["detail"]["message"]


def test_local_project_needs_scan_of_current_version(user_client, fake, inline, fix_queued):
    add_key(user_client)
    project_id, repo_id, items = scanned_project(user_client)
    new_version(user_client, repo_id, {"app/a.py": BAD})
    response = user_client.post(
        f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "scan_outdated"


def test_new_version_cancels_generating_fixes(user_client, fake, inline, fix_queued, db):
    add_key(user_client)
    project_id, repo_id, items = scanned_project(user_client)
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    new_version(user_client, repo_id, {"app/a.py": BAD})
    s = db.scalar(select(FixSuggestion))
    assert s.status == "FAILED" and "new version" in s.failure_reason


def test_temporary_failure_is_retried_once(user_client, fake, inline, fix_inline, db):
    add_key(user_client)
    fake["GEMINI"].replies = [ProviderError(TIMEOUT, "Gemini did not respond in time.")]
    project_id, _, items = scanned_project(user_client)
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "READY"
    outcomes = [r.outcome for r in db.scalars(select(LLMRequest).order_by(LLMRequest.id))]
    assert outcomes == ["TIMEOUT", "SUCCESS"]


def test_second_temporary_failure_fails_the_card(user_client, fake, inline, fix_inline):
    add_key(user_client)
    fake["GEMINI"].replies = [
        ProviderError(RATE_LIMITED, "Gemini rate limit reached."),
        ProviderError(TIMEOUT, "Gemini did not respond in time."),
    ]
    project_id, _, items = scanned_project(user_client)
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "FAILED"
    assert card["failure_reason"] == "Gemini did not respond in time."


def test_rejected_key_marks_it_invalid_without_retry(user_client, fake, inline, fix_inline, db):
    add_key(user_client)
    fake["GEMINI"].replies = [ProviderError(AUTH_ERROR, "bad")]
    project_id, _, items = scanned_project(user_client)
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "FAILED" and card["failure_kind"] == "KEY_INVALID"
    assert db.scalar(select(LLMRequest.outcome)) == "AUTH_ERROR"
    assert len(db.scalars(select(LLMRequest)).all()) == 1
    gemini = user_client.get("/api/me/llm-providers").json()["providers"][0]
    assert gemini["status"] == "INVALID"
    assert gemini["status_reason"] == "Replace this key to use it again."
    assert not gemini["is_default"]


def test_used_up_quota_keeps_key_verified(user_client, fake, inline, fix_inline):
    add_key(user_client)
    fake["GEMINI"].replies = [ProviderError(QUOTA_EXCEEDED, "Your Gemini quota is used up.")]
    project_id, _, items = scanned_project(user_client)
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "FAILED" and card["failure_kind"] == "QUOTA"
    gemini = user_client.get("/api/me/llm-providers").json()["providers"][0]
    assert gemini["status"] == "VERIFIED"


def test_unusable_answer_then_retry(user_client, fake, inline, fix_inline):
    add_key(user_client)
    fake["GEMINI"].replies = ["Sorry, I can't help with that."]
    project_id, _, items = scanned_project(user_client)
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "FAILED"
    assert card["failure_reason"].startswith("No usable fix was returned")

    response = user_client.post(f"/api/projects/{project_id}/fixes/{card['id']}/regenerate")
    assert response.status_code == 202
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "READY"


def test_reject_then_request_new_fix(user_client, fake, inline, fix_inline):
    add_key(user_client)
    project_id, _, items = scanned_project(user_client)
    user_client.post(f"/api/projects/{project_id}/fixes", json={"finding_ids": [items[0]["id"]]})
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    rejected = user_client.post(f"/api/projects/{project_id}/fixes/{card['id']}/reject").json()
    assert rejected["status"] == "REJECTED"
    again = user_client.post(f"/api/projects/{project_id}/fixes/{card['id']}/reject")
    assert again.status_code == 409
    user_client.post(f"/api/projects/{project_id}/fixes/{card['id']}/regenerate")
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["status"] == "READY"
    assert len(fake["GEMINI"].prompts) == 2


def test_explicit_provider_is_used(user_client, fake, inline, fix_inline):
    add_key(user_client, "GEMINI")
    add_key(user_client, "OPENAI", "sk-openai-key-9999")
    project_id, _, items = scanned_project(user_client)
    user_client.post(
        f"/api/projects/{project_id}/fixes",
        json={"finding_ids": [items[0]["id"]], "provider": "OPENAI"},
    )
    card = user_client.get(f"/api/projects/{project_id}/fixes").json()["items"][0]
    assert card["provider"] == "OPENAI" and card["status"] == "READY"
    assert not fake["GEMINI"].prompts


def test_fixes_are_private(client, fake, inline, fix_queued):
    register(client, "a@example.com")
    login(client, "a@example.com")
    project_id, _, _ = scanned_project(client)
    client.post("/api/auth/logout")
    register(client, "b@example.com")
    login(client, "b@example.com")
    assert client.get(f"/api/projects/{project_id}/fixes").status_code == 404


# ------------------------------------------------------------------ context and parsing


def _index(tmp_path, files: dict[str, str]):
    from app.business.services.analysis.index import build_index

    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    return build_index(tmp_path, list(files))


class _F:
    def __init__(self, path, start, end=None, rule="CA-SEC-001"):
        self.file_path, self.line_start, self.line_end = path, start, end
        self.rule_id, self.severity, self.category, self.message = rule, "HIGH", "Security", "m"


def test_context_includes_referenced_definitions(tmp_path):
    index = _index(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/util.py": "def clean(v):\n    return v.strip()\n",
            "app/a.py": (
                "from app.util import clean\n\nLIMIT = 3\n\n\n"
                "def run(x):\n    y = clean(x)\n    return eval(y)[:LIMIT]\n"
            ),
        },
    )
    ctx = fix_context.build(index, _F("app/a.py", 8), {})
    assert (ctx.region_start, ctx.region_end) == (6, 8)
    names = {d.name: d.path for d in ctx.definitions}
    assert names == {"clean": "app/util.py", "LIMIT": "app/a.py"}
    assert ctx.import_after_line == 1


def test_module_level_window_keeps_whole_statements(tmp_path):
    body = "\n".join(f"V{i} = {i}" for i in range(30))
    source = body + "\nCONFIG = dict(\n    a=1,\n    b=eval('2'),\n)\n"
    index = _index(tmp_path, {"m.py": source})
    ctx = fix_context.build(index, _F("m.py", 33), {})
    assert ctx.region_end == 34  # the closing parenthesis of CONFIG
    assert ctx.region_start == 33 - fix_context.WINDOW


def test_secret_literals_are_never_sent(tmp_path):
    source = 'import os\n\nAPI_KEY = "sk_live_51Nabcdefk9Pq"\nNAME = "x"\n'
    index = _index(tmp_path, {"s.py": source})
    ctx = fix_context.build(index, _F("s.py", 3, rule="CA-SEC-004"), {})
    from app.business.services.fixes.prompt import build_prompt

    prompt = build_prompt(ctx)
    assert "sk_live" not in prompt and "__CODEAUDIT_SECRET_1__" in prompt
    answer = (
        "<explanation>Reads it from the environment.</explanation>\n<code>\n"
        'API_KEY = os.environ["API_KEY"]\nNAME = "x"\n</code>'
    )
    parsed = parse_response(answer, ctx, source)
    assert '+API_KEY = os.environ["API_KEY"]' in parsed.diff
    # A kept placeholder is restored to the original literal, not leaked.
    kept = '<explanation>e</explanation><code>\nAPI_KEY = "__CODEAUDIT_SECRET_1__"  # todo\n</code>'
    region = parse_response(kept, ctx, source).edit["replacement"]
    assert "sk_live_51Nabcdefk9Pq" in region


def test_parse_rejects_invalid_python_and_no_change(tmp_path):
    source = "def run(x):\n    return eval(x)\n"
    index = _index(tmp_path, {"a.py": source})
    ctx = fix_context.build(index, _F("a.py", 2), {})
    with pytest.raises(UnusableResponse, match="not valid Python"):
        parse_response("<explanation>e</explanation><code>\ndef run(x:\n</code>", ctx, source)
    with pytest.raises(UnusableResponse, match="did not change"):
        parse_response(f"<explanation>e</explanation><code>\n{source}</code>", ctx, source)
    with pytest.raises(UnusableResponse, match="unsafe"):
        parse_response("<no_fix>unsafe</no_fix>", ctx, source)


def test_parse_strips_fences_line_numbers_and_adds_imports(tmp_path):
    source = '"""Doc."""\nimport sys\n\n\ndef run(x):\n    return eval(x)\n'
    index = _index(tmp_path, {"a.py": source})
    ctx = fix_context.build(index, _F("a.py", 6), {})
    answer = (
        "<explanation>Use a safe parser.</explanation>\n<imports>\nimport ast\nimport sys\n"
        "</imports>\n<code>\n```python\n5 | def run(x):\n6 |     return ast.literal_eval(x)\n"
        "```\n</code>"
    )
    parsed = parse_response(answer, ctx, source)
    assert parsed.edit["imports"] == ["import ast"]  # sys is already imported
    assert "+import ast" in parsed.diff and "+    return ast.literal_eval(x)" in parsed.diff


# ------------------------------------------------------------------ adapters


@pytest.fixture
def transport():
    calls: list[httpx.Request] = []
    responses: list[httpx.Response] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return responses.pop(0)

    llm_http.set_transport(httpx.MockTransport(handler))
    yield calls, responses
    llm_http.set_transport(None)


def test_gemini_adapter(transport):
    from app.persistence.llm.gemini import GeminiProvider

    calls, responses = transport
    g = GeminiProvider()
    responses.append(httpx.Response(200, json={"name": "models/x"}))
    g.verify_key("k1")
    assert calls[0].headers["x-goog-api-key"] == "k1"
    assert calls[0].url.path == f"/v1beta/models/{g.model}"

    responses.append(
        httpx.Response(
            400,
            json={"error": {"message": "API key not valid.", "status": "INVALID_ARGUMENT"}},
        )
    )
    with pytest.raises(ProviderError) as err:
        g.verify_key("bad")
    assert err.value.kind == AUTH_ERROR

    responses.append(
        httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "thinking", "thought": True}, {"text": "answer"}]
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
            },
        )
    )
    out = g.generate("k1", "sys", "prompt", 100)
    assert (out.text, out.tokens_sent, out.tokens_received) == ("answer", 10, 5)
    body = json.loads(calls[-1].content)
    assert body["systemInstruction"]["parts"][0]["text"] == "sys"

    responses.append(
        httpx.Response(
            429,
            json={
                "error": {
                    "message": "Quota exceeded",
                    "details": [{"violations": [{"quotaId": "GenerateRequestsPerDay"}]}],
                }
            },
        )
    )
    with pytest.raises(ProviderError) as err:
        g.generate("k1", "s", "p", 10)
    assert err.value.kind == QUOTA_EXCEEDED and not err.value.temporary


def test_openai_adapter(transport):
    from app.persistence.llm.openai import OpenAIProvider

    calls, responses = transport
    o = OpenAIProvider()
    responses.append(
        httpx.Response(
            200,
            json={
                "output": [
                    {"type": "reasoning"},
                    {"type": "message", "content": [{"type": "output_text", "text": "hi"}]},
                ],
                "usage": {"input_tokens": 7, "output_tokens": 3},
            },
        )
    )
    out = o.generate("sk", "sys", "p", 50)
    assert (out.text, out.tokens_sent, out.tokens_received) == ("hi", 7, 3)
    assert calls[0].headers["authorization"] == "Bearer sk"
    assert json.loads(calls[0].content)["instructions"] == "sys"

    responses.append(httpx.Response(429, json={"error": {"code": "insufficient_quota"}}))
    with pytest.raises(ProviderError) as err:
        o.generate("sk", "s", "p", 1)
    assert err.value.kind == QUOTA_EXCEEDED
    responses.append(httpx.Response(429, json={"error": {"code": "rate_limit_exceeded"}}))
    with pytest.raises(ProviderError) as err:
        o.generate("sk", "s", "p", 1)
    assert err.value.kind == RATE_LIMITED and err.value.temporary
    responses.append(
        httpx.Response(401, json={"error": {"message": "Incorrect API key provided: sk-abc1234"}})
    )
    with pytest.raises(ProviderError) as err:
        o.verify_key("sk-abc1234")
    assert err.value.kind == AUTH_ERROR
    assert "sk-abc1234" not in err.value.message  # the provider's echo is dropped
    responses.append(httpx.Response(404, json={"error": {"code": "model_not_found"}}))
    with pytest.raises(ProviderError) as err:
        o.verify_key("sk")
    assert err.value.kind == MODEL_UNAVAILABLE and err.value.outcome == "OTHER_ERROR"
    assert not err.value.temporary
    responses.append(httpx.Response(503, json={"error": {"message": "overloaded"}}))
    with pytest.raises(ProviderError) as err:
        o.verify_key("sk")
    assert err.value.temporary


def test_anthropic_adapter():
    from app.persistence.llm.anthropic import AnthropicProvider

    calls: list = []
    responses: list = []

    def handler(request):
        calls.append(request)
        return responses.pop(0)

    anthropic_adapter.set_http_client(
        anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    )
    try:
        a = AnthropicProvider()
        responses.append(
            httpx2.Response(
                200,
                json={
                    "type": "model",
                    "id": a.model,
                    "display_name": "x",
                    "created_at": "2026-01-01T00:00:00Z",
                },
            )
        )
        a.verify_key("sk-ant")
        assert calls[0].headers["authorization"] == "Bearer sk-ant"

        responses.append(
            httpx2.Response(
                200,
                json={
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": a.model,
                    "content": [{"type": "text", "text": "fixed"}],
                    "stop_reason": "end_turn",
                    "stop_sequence": None,
                    "usage": {"input_tokens": 11, "output_tokens": 4},
                },
            )
        )
        out = a.generate("sk-ant", "sys", "p", 100)
        assert (out.text, out.tokens_sent, out.tokens_received, out.refused) == (
            "fixed",
            11,
            4,
            False,
        )

        responses.append(
            httpx2.Response(
                401,
                json={
                    "type": "error",
                    "error": {"type": "authentication_error", "message": "invalid x-api-key"},
                },
            )
        )
        with pytest.raises(ProviderError) as err:
            a.verify_key("bad")
        assert err.value.kind == AUTH_ERROR

        responses.append(
            httpx2.Response(
                404,
                json={"type": "error", "error": {"type": "not_found_error", "message": "model"}},
            )
        )
        with pytest.raises(ProviderError) as err:
            a.verify_key("sk-ant")
        assert err.value.kind == MODEL_UNAVAILABLE
    finally:
        anthropic_adapter.set_http_client(None)
