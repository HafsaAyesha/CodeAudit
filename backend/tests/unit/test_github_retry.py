"""GitHub error classification and the one retry for read calls (M6 Phase 5A, FR10.6).

Table 2.20, GitHub API Error or Rate Limit: "Retry once; stop if the job's execution limit
would be passed; then fail with GitHub's message." Waits follow GitHub's "Rate limits for the
REST API". A fake clock replaces ``_now``/``_sleep``, so nothing waits for real."""

from collections.abc import Callable

import httpx
import pytest

from app.persistence.github import client as github

EPOCH = 1_800_000_000.0


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(github, "_now", c.now)
    monkeypatch.setattr(github, "_sleep", c.sleep)
    monkeypatch.setattr(github, "_epoch", lambda: EPOCH + (c.t - 1000.0))
    return c


class Script:
    """A MockTransport handler answering from a list; each item is a Response, an exception
    to raise, or a callable taking the request."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            return answer(request)
        return answer


@pytest.fixture
def transport():
    scripts: list[Script] = []

    def use(*answers) -> Script:
        script = Script(*answers)
        github.set_transport(httpx.MockTransport(script))
        scripts.append(script)
        return script

    yield use
    github.set_transport(None)


def ok(json=None) -> httpx.Response:
    return httpx.Response(200, json=json if json is not None else {"sha": "a" * 40})


def resp(status: int, headers: dict | None = None, message: str = "failed") -> httpx.Response:
    return httpx.Response(status, headers=headers or {}, json={"message": message})


def read(what: str = "read the branch") -> dict:
    with github._client("t") as client:
        return github._check(github._get(client, "/repos/o/r/commits/main", what), what)


# ------------------------------------------------------------------ classification


@pytest.mark.parametrize(
    ("status", "headers", "message", "kind"),
    [
        (403, {"x-ratelimit-remaining": "0"}, "x", "primary_limit"),
        (429, {"x-ratelimit-remaining": "0"}, "x", "primary_limit"),
        (403, {"retry-after": "30"}, "x", "secondary_limit"),
        (429, {"retry-after": "30"}, "x", "secondary_limit"),
        (403, {}, "You have exceeded a secondary rate limit.", "secondary_limit"),
        (429, {}, "x", "secondary_limit"),
        (401, {}, "Bad credentials", "auth"),
        (403, {}, "Resource not accessible by integration", "permission"),
        (502, {}, "x", "temporary"),
        (503, {}, "x", "temporary"),
        (504, {}, "x", "temporary"),
        (500, {}, "x", "temporary"),
        (404, {}, "Not Found", "client_error"),
        (422, {}, "Validation Failed", "client_error"),
        (200, {}, "x", "ok"),
    ],
)
def test_classify_every_row_of_the_table(status, headers, message, kind):
    assert github.classify(resp(status, headers, message)) == kind


def test_check_keeps_the_real_status_and_the_old_one():
    with pytest.raises(github.GitHubError) as raised:
        github._check(resp(504), "list repositories")
    assert raised.value.status == 502 and raised.value.http_status == 504
    assert str(raised.value) == "GitHub could not list repositories (HTTP 504)."


def test_secondary_limit_on_an_installation_call_is_not_an_auth_failure():
    for headers, message in (({"retry-after": "1"}, "x"), ({}, "secondary rate limit hit")):
        with pytest.raises(github.GitHubError) as raised:
            github._check(resp(403, headers, message), "read the installation", installation=True)
        assert raised.value.auth_failed is False and raised.value.temporary is True
        assert str(raised.value) == github.RATE_LIMITED
    with pytest.raises(github.GitHubError) as raised:
        github._check(resp(403), "read the installation", installation=True)
    assert raised.value.auth_failed is True  # a plain 403 there still means uninstalled


# ------------------------------------------------------------------ retries


def test_get_succeeds_after_one_429(clock, transport):
    script = transport(resp(429, {"retry-after": "2"}), ok())
    assert read()["sha"] == "a" * 40
    assert clock.sleeps == [2.0]
    assert len(script.requests) == 2


def test_get_fails_after_two_429s(clock, transport):
    script = transport(resp(429, {"retry-after": "2"}))
    with pytest.raises(github.GitHubError) as raised:
        read()
    assert str(raised.value) == github.RATE_LIMITED
    assert len(script.requests) == 2 and clock.sleeps == [2.0]


def test_primary_limit_waits_until_reset(clock, transport):
    reset = str(int(EPOCH) + 25)
    transport(resp(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": reset}), ok())
    assert read()["sha"]
    assert clock.sleeps == [25.0]


def test_secondary_403_with_retry_after_waits_that_long(clock, transport):
    transport(resp(403, {"retry-after": "7"}), ok())
    assert read()["sha"]
    assert clock.sleeps == [7.0]


def test_secondary_403_without_headers_waits_60_seconds(clock, transport):
    with github.deadline(clock.now() + 600):
        transport(resp(403, message="You have exceeded a secondary rate limit."), ok())
        assert read()["sha"]
    assert clock.sleeps == [60.0]


@pytest.mark.parametrize("status", [401, 403, 404, 422])
def test_plain_refusals_and_client_errors_are_not_retried(clock, transport, status):
    script = transport(resp(status))
    with pytest.raises(github.GitHubError):
        read()
    assert len(script.requests) == 1 and clock.sleeps == []


def test_get_503_is_retried_once(clock, transport):
    script = transport(resp(503), ok())
    assert read()["sha"]
    assert len(script.requests) == 2 and clock.sleeps == [1.0]


def test_get_timeout_is_retried_once(clock, transport):
    script = transport(httpx.ReadTimeout("slow"), ok())
    assert read()["sha"]
    assert len(script.requests) == 2 and clock.sleeps == [1.0]


def test_two_network_errors_fail_with_a_github_error(clock, transport):
    transport(httpx.ConnectError("reset"))
    with pytest.raises(github.GitHubError) as raised:
        read()
    assert str(raised.value) == "GitHub could not be reached while trying to read the branch."
    assert raised.value.temporary is True and raised.value.__cause__ is None


def test_wait_past_the_deadline_fails_at_once(clock, transport):
    script = transport(resp(429, {"retry-after": "60"}, "API rate limit exceeded"))
    with github.deadline(clock.now() + 10), pytest.raises(github.GitHubError) as raised:
        read()
    assert str(raised.value) == github.RATE_LIMITED
    assert len(script.requests) == 1 and clock.sleeps == []


def test_api_call_without_a_deadline_uses_the_60_second_budget(clock, transport):
    script = transport(resp(429, {"retry-after": "120"}))
    with pytest.raises(github.GitHubError):
        read()
    assert len(script.requests) == 1 and clock.sleeps == []


def test_job_deadline_wins_over_the_60_second_budget(clock, transport):
    script = transport(resp(429, {"retry-after": "120"}), ok())
    with github.deadline(clock.now() + 20 * 60):
        assert read()["sha"]
    assert len(script.requests) == 2 and clock.sleeps == [120.0]


def test_request_timeout_is_bounded_by_the_deadline(clock, transport):
    script = transport(ok())
    with github.deadline(clock.now() + 5):
        read()
    timeout = script.requests[0].extensions["timeout"]
    assert all(v is not None and v <= 5 for v in timeout.values()), timeout


def test_no_request_is_sent_after_the_deadline(clock, transport):
    script = transport(ok())
    with github.deadline(clock.now() - 1), pytest.raises(github.GitHubError) as raised:
        read()
    assert script.requests == []
    assert str(raised.value) == "GitHub did not answer in time while trying to read the branch."


def test_deadline_context_restores_the_previous_value():
    assert github._deadline.get() is None
    with github.deadline(100.0):
        assert github._deadline.get() == 100.0
        with github.deadline(50.0):
            assert github._deadline.get() == 50.0
        assert github._deadline.get() == 100.0
        with pytest.raises(RuntimeError), github.deadline(10.0):
            raise RuntimeError
        assert github._deadline.get() == 100.0
    assert github._deadline.get() is None


# ------------------------------------------------------------------ the zipball


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(github, "installation_token", lambda installation_id: "t")


def test_zipball_retry_only_before_writing(clock, transport, token, tmp_path):
    dest = tmp_path / "source.zip"
    script = transport(resp(503), httpx.Response(200, content=b"PK zip"))
    github.download_zipball(42, "o/r", "a" * 40, dest, 1000)
    assert dest.read_bytes() == b"PK zip"
    assert len(script.requests) == 2 and clock.sleeps == [1.0]


class _BrokenStream(httpx.SyncByteStream):
    def __iter__(self):
        yield b"PK first part"
        raise httpx.ReadError("connection lost")


def test_zipball_failure_after_writing_leaves_no_partial_file(clock, transport, token, tmp_path):
    dest = tmp_path / "source.zip"
    script = transport(lambda request: httpx.Response(200, stream=_BrokenStream()))
    with pytest.raises(github.GitHubError) as raised:
        github.download_zipball(42, "o/r", "a" * 40, dest, 1000)
    assert "could not be reached" in str(raised.value)
    assert not dest.exists()
    assert len(script.requests) == 1 and clock.sleeps == []  # never retried after writing


def test_zipball_over_the_limit_leaves_no_partial_file(clock, transport, token, tmp_path):
    dest = tmp_path / "source.zip"
    transport(httpx.Response(200, content=b"x" * 50))
    with pytest.raises(github.GitHubError, match="larger than the size limit"):
        github.download_zipball(42, "o/r", "a" * 40, dest, 10)
    assert not dest.exists()


# ------------------------------------------------------------------ no raw httpx errors


def _calls(tmp_path) -> dict[str, Callable[[], object]]:
    return {
        "get": lambda: github.branch_head(42, "o/r", "main"),
        "token_post": lambda: github.installation_token(42),
        "code_exchange": lambda: github.exchange_user_code("one-time-code"),
        "zipball": lambda: github.download_zipball(42, "o/r", "a" * 40, tmp_path / "z.zip", 99),
        "write": lambda: github.post_review(42, "o/r", 7, "a" * 40, "Review", []),
    }


@pytest.mark.parametrize("call", ["get", "token_post", "code_exchange", "zipball", "write"])
def test_network_error_on_every_call_kind_becomes_github_error(
    clock, transport, monkeypatch, tmp_path, call
):
    monkeypatch.setattr(github, "app_jwt", lambda: "jwt")
    script = transport(httpx.ConnectError("[Errno 104] Connection reset by peer"))
    if call != "token_post":
        monkeypatch.setattr(github, "installation_token", lambda installation_id: "t")
    with pytest.raises(github.GitHubError) as raised:
        _calls(tmp_path)[call]()
    assert "could not be reached" in str(raised.value)
    assert raised.value.__cause__ is None
    # Reads (GET, token POST, zipball) are tried twice; the code exchange and writes once.
    assert len(script.requests) == (1 if call in ("code_exchange", "write") else 2)


def test_code_exchange_is_never_retried(clock, transport):
    script = transport(resp(503))
    with pytest.raises(github.GitHubError):
        github.exchange_user_code("one-time-code")
    assert len(script.requests) == 1 and clock.sleeps == []
