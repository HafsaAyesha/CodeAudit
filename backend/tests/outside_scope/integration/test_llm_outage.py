"""REL-6 for LLM providers: an outage fails only the operations that need the provider (M4).

SRS 2.0:

- REL-6: "If GitHub or an LLM provider is unavailable, only the operations that depend on it
  shall fail. All other features shall remain usable."
- OE-8: "Unavailability of an external LLM provider shall not prevent CodeAudit's core
  analysis modules from operating."
- Table 2.36, LLM Provider Failure ("No response in 60 seconds, a rate limit or a temporary
  provider error"): retry once, mark the fix Failed with the reason, record request metrics;
  "Scans and findings unaffected (OE-8)". FR18.3 states the single retry.
- REL-5: recovering by starting the operation again.

The GitHub side of REL-6 is in ``test_m6_reliability.py``. Here every provider goes down at the
network level, through the real Gemini, OpenAI and Anthropic adapters (connection refused, or
no response in time). Before the outage Sara saved keys, scanned, and had one fix generated,
validated and approved.

What depends on a provider and must fail: generating a fix (Failed with the reason, after one
retry, with both attempts recorded, and the key kept Verified because an outage says nothing
about the key) and saving or replacing a key (refused, the saved key kept).

What doesn't depend on one and must keep working: listing providers, a new scan with every
available analyser, findings, status changes, exports, the dashboard, project settings,
validation of a fix generated earlier, patch delivery of approved fixes, the profile, and
uploading a new version. When the providers are back, regenerating the failed fix works.
"""

import anthropic
import httpx
import httpx2
import pytest
from sqlalchemy import select

from app.business.services.fixes import fixes as fix_service
from app.business.transactions import new_unit_of_work
from app.business.workflows.fix_generation import generate
from app.persistence.database.models import LLMRequest, ProviderKey
from app.persistence.llm import anthropic as anthropic_adapter
from app.persistence.llm import http as llm_http
from tests.outside_scope.integration.test_llm_credentials import FakeProviders
from tests.outside_scope.integration.test_scans import (  # noqa: F401  (fixtures)
    analysers,
    inline,
    new_version,
    scan,
    upload_project,
)
from tests.outside_scope.integration.test_validation import (  # noqa: F401  (fixtures)
    latest,
    validate,
    validate_inline,
)

KEYS = {
    "GEMINI": "AIza-outage-test-key-0001",
    "OPENAI": "sk-outage-test-key-0002",
    "ANTHROPIC": "sk-ant-outage-test-key-0003",
}
BAD = b"def run(x):\n    return eval(x)\n"


class Outage:
    """Providers answer normally until ``mode`` is set: "refused" (connection refused) or
    "silent" (no response in time)."""

    def __init__(self):
        self.mode: str | None = None
        self.calls = 0
        self.normal = FakeProviders()

    def handle(self, request, lib):
        self.calls += 1
        if self.mode == "refused":
            raise lib.ConnectError("Connection refused", request=request)
        if self.mode == "silent":
            raise lib.ReadTimeout("timed out", request=request)
        status, body = self.normal.answer(
            request.method, request.url.host, request.url.path, request.headers
        )
        return lib.Response(status, json=body)


@pytest.fixture
def outage():
    state = Outage()
    llm_http.set_transport(httpx.MockTransport(lambda r: state.handle(r, httpx)))
    anthropic_adapter.set_http_client(
        anthropic.DefaultHttpxClient(
            transport=httpx2.MockTransport(lambda r: state.handle(r, httpx2))
        )
    )
    yield state
    llm_http.set_transport(None)
    anthropic_adapter.set_http_client(None)


@pytest.fixture
def fix_inline(monkeypatch):
    def run(jobs):
        session = new_unit_of_work()
        try:
            generate(session, jobs)
        finally:
            session.close()

    monkeypatch.setattr(fix_service, "_enqueue", run)


def _card(client, project_id, finding_id):
    cards = client.get(f"/api/projects/{project_id}/fixes").json()["items"]
    return next(c for c in cards if c["finding"]["id"] == finding_id)


def _request(client, project_id, finding_id, provider):
    response = client.post(
        f"/api/projects/{project_id}/fixes",
        json={"finding_ids": [finding_id], "provider": provider},
    )
    assert response.status_code == 202, response.text
    return _card(client, project_id, finding_id)


@pytest.mark.parametrize(
    ("mode", "outcome", "reason"),
    [
        ("refused", "OTHER_ERROR", "Couldn't reach {label}."),
        ("silent", "TIMEOUT", "{label} did not respond in time."),
    ],
)
def test_llm_outage_fails_only_what_needs_the_provider(
    user_client, outage, inline, fix_inline, validate_inline, db, mode, outcome, reason
):
    client = user_client
    for provider, key in KEYS.items():
        assert (
            client.put(f"/api/me/llm-providers/{provider}", json={"api_key": key}).status_code
            == 200
        )
    files = {f"app/m{i}.py": BAD for i in range(4)}
    project_id, repo_id = upload_project(client, files)
    scan(client, project_id)
    findings = client.get(f"/api/projects/{project_id}/findings").json()["items"]
    findings.sort(key=lambda f: f["file_path"])
    first, *others = findings

    # Before the outage: one fix generated, validated and approved.
    card = _request(client, project_id, first["id"], "GEMINI")
    assert card["status"] == "READY", card
    # A second ready fix, to validate during the outage.
    ready = _request(client, project_id, others[0]["id"], "OPENAI")
    assert ready["status"] == "READY", ready
    assert validate(client, project_id, [card["id"]]).status_code == 202
    v = latest(client, project_id)["validation"]
    approved = client.post(
        f"/api/projects/{project_id}/validations/{v['id']}/approve", json={"fix_ids": [card["id"]]}
    )
    assert approved.status_code == 200, approved.text

    outage.mode = mode
    db.expire_all()
    before_requests = len(db.scalars(select(LLMRequest)).all())

    # What depends on the provider fails, with the reason, after one retry.
    labels = {"GEMINI": "Gemini", "ANTHROPIC": "Anthropic"}
    failed = {}
    for finding, provider in zip(others[1:], labels, strict=True):
        calls = outage.calls
        c = _request(client, project_id, finding["id"], provider)
        assert c["status"] == "FAILED", c
        assert c["failure_reason"] == reason.format(label=labels[provider])
        assert outage.calls - calls == 2  # FR18.3: retried once
        failed[provider] = c
    db.expire_all()
    rows = db.scalars(select(LLMRequest).order_by(LLMRequest.id)).all()[before_requests:]
    assert [r.outcome for r in rows] == [outcome] * 4  # both attempts recorded, each time
    assert all(r.response_time_ms is not None for r in rows)

    replaced = client.put(
        "/api/me/llm-providers/OPENAI", json={"api_key": "sk-new-key-during-outage"}
    )
    assert replaced.status_code in (502, 504), replaced.text
    db.expire_all()
    stored = {k.provider: (k.status, k.key_last_four) for k in db.scalars(select(ProviderKey))}
    assert stored == {p: ("VERIFIED", k[-4:]) for p, k in KEYS.items()}  # keys kept, Verified

    # Everything else keeps working, and makes no provider call.
    calls = outage.calls
    providers = client.get("/api/me/llm-providers")
    assert providers.status_code == 200
    assert all(
        p["status"] == "VERIFIED" for p in providers.json()["providers"] if p["provider"] in KEYS
    )

    assert validate(client, project_id, [ready["id"]]).status_code == 202
    assert latest(client, project_id)["validation"]["status"] == "COMPLETED"
    patch = client.post(f"/api/projects/{project_id}/deliveries", json={"type": "PATCH"})
    assert patch.status_code == 201, patch.text
    download = client.get(f"/api/projects/{project_id}/deliveries/{patch.json()['id']}/patch")
    assert download.status_code == 200 and "+    return int(x)" in download.text

    base = f"/api/projects/{project_id}"
    for path in ("dashboard", "findings", f"findings/{first['id']}", "scans", "settings", "fixes"):
        assert client.get(f"{base}/{path}").status_code == 200, path
    ignored = client.post(
        f"{base}/findings/status", json={"finding_ids": [others[-1]["id"]], "status": "IGNORED"}
    )
    assert ignored.status_code == 200, ignored.text
    exported = client.get(f"{base}/exports", params={"content": "findings", "format": "csv"})
    assert exported.status_code == 200
    excl = client.put(
        f"{base}/settings/exclusions", json={"exclusions": ["docs/"], "pr_comments_enabled": False}
    )
    assert excl.status_code == 200, excl.text
    options = client.get(f"{base}/scan-options").json()
    assert all(a["available"] for a in options["analysers"] if a["id"] != "ML")
    again = scan(client, project_id, ["STATIC", "SE_STANDARDS"])
    assert again["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS"), again
    theme = client.put("/api/me/settings", json={"theme": "DARK", "default_findings_filters": {}})
    assert theme.status_code == 200, theme.text
    new_version(client, repo_id, {"app/m0.py": BAD, "app/n.py": BAD})
    assert outage.calls == calls  # none of this called a provider

    # REL-5: when the providers are back, the failed fix can be generated again.
    outage.mode = None
    new_scan = scan(client, project_id)
    assert new_scan["status"] in ("COMPLETED", "COMPLETED_WITH_WARNINGS")
    fresh = client.get(f"{base}/findings").json()["items"][0]
    assert _request(client, project_id, fresh["id"], "GEMINI")["status"] == "READY"
