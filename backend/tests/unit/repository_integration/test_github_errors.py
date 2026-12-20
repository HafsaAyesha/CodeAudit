"""How the GitHub client classifies failed calls (M6 Phase 2A).

`temporary` marks failures worth trying again later; Phase 5 retries on it.
"""

import httpx
import pytest

from app.persistence.github import client as github


def _fail(status: int, headers: dict[str, str] | None = None) -> github.GitHubError:
    response = httpx.Response(status, headers=headers or {}, json={"message": "x"})
    with pytest.raises(github.GitHubError) as raised:
        github._check(response, "list repositories")
    return raised.value


@pytest.mark.parametrize(
    ("status", "headers"),
    [
        (429, None),
        (403, {"x-ratelimit-remaining": "0"}),
        (500, None),
        (502, None),
        (503, None),
    ],
)
def test_rate_limits_and_server_errors_are_temporary(status, headers):
    assert _fail(status, headers).temporary is True


@pytest.mark.parametrize("status", [401, 403, 404, 422])
def test_refusals_and_bad_requests_are_not_temporary(status):
    assert _fail(status).temporary is False


def test_messages_and_statuses_are_unchanged():
    assert str(_fail(503)) == "GitHub could not list repositories (HTTP 503)."
    assert _fail(503).status == 502
    assert _fail(429).status == 429 and _fail(401).auth_failed
    assert str(_fail(403, {"x-ratelimit-remaining": "0"})) == (
        "GitHub rate limit reached. Try again later."
    )
