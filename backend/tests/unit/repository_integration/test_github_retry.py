"""GitHub error classification and the one retry for read calls (M6 Phase 5A, FR10.6).

Table 2.20, GitHub API Error or Rate Limit: "Retry once; stop if the job's execution limit
would be passed; then fail with GitHub's message." Waits follow GitHub's "Rate limits for the
REST API". A fake clock replaces ``_now``/``_sleep``, so nothing waits for real."""

import json
from collections.abc import Callable

import httpx
import pytest

from app.core.config import get_settings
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
    """ATC-18."""
    script = transport(resp(429, {"retry-after": "2"}), ok())
    assert read()["sha"] == "a" * 40
    assert clock.sleeps == [2.0]
    assert len(script.requests) == 2


def test_get_fails_after_two_429s(clock, transport):
    """ATC-19."""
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
        "write": lambda: github.post_review(
            42, "o/r", 7, "a" * 40, "Review", [], marker="<!-- m -->"
        ),
    }


# What each call says when GitHub can't be reached: reads say so; the code exchange and a write
# whose result can't be checked say what the user should do (M6 Phase 5B).
NETWORK_MESSAGES = {
    "get": "could not be reached",
    "token_post": "could not be reached",
    "zipball": "could not be reached",
    "code_exchange": "GitHub authorization could not be completed. Try again.",
    "write": "couldn't confirm it",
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
    assert NETWORK_MESSAGES[call] in str(raised.value)
    assert raised.value.__cause__ is None
    # Reads (GET, token POST, zipball) are tried twice. The code exchange is sent once; the
    # write once too, because the check that would allow a retry couldn't reach GitHub either.
    sent = [r for r in script.requests if call in ("get", "zipball") or r.method == "POST"]
    assert len(sent) == (1 if call in ("code_exchange", "write") else 2)


def test_code_exchange_is_never_retried(clock, transport):
    script = transport(resp(503))
    with pytest.raises(github.GitHubError):
        github.exchange_user_code("one-time-code")
    assert len(script.requests) == 1 and clock.sleeps == []


# ------------------------------------------------------------------ writes (M6 Phase 5B)
#
# A confirmed rate limit is retried once after the wait. A timeout, a network error or a 5xx
# is ambiguous: GitHub is checked first, and only what is provably ours is used.

BASE = "a" * 40
NEW = "c" * 40  # the commit create_fix_pull_request creates
BOT = "codeaudit-app[bot]"
MARKER = "<!-- codeaudit-scan:7 -->"
OTHER_MARKER = "<!-- codeaudit-scan:6 -->"


class FakeRepo:
    """GitHub for the repository o/r, holding branches, PRs, reviews and PR comments.

    `fail[key]` is a list of what the next POSTs of that kind do: "lost" (GitHub does it, then
    the answer is lost in a timeout), "timeout" (nothing done), or a Response to return
    instead. Keys: tree, commit, ref, pull, review, comment. `unreadable` holds the lists
    that answer 500: ref_get, pull_list, review_list, comment_list."""

    def __init__(
        self, full_name: str = "o/r", base: str = BASE, files: dict[str, str] | None = None
    ) -> None:
        self.full_name, self.base, self.files = full_name, base, files or {}
        self.refs: dict[str, str] = {}
        self.pulls: list[dict] = []
        self.reviews: list[dict] = []
        self.comments: list[dict] = []
        self.fail: dict[str, list] = {}
        self.unreadable: set[str] = set()
        self.requests: list[tuple[str, str]] = []

    def posts(self, key: str) -> int:
        return sum(1 for method, k in self.requests if method == "POST" and k == key)

    @staticmethod
    def _key(path: str) -> str:
        for suffix, key in (
            ("/git/trees", "tree"),
            ("/git/commits", "commit"),
            ("/git/refs", "ref"),
            ("/pulls", "pull"),
            ("/reviews", "review"),
            ("/comments", "comment"),
        ):
            if path.endswith(suffix):
                return key
        if "/git/ref/heads/" in path:
            return "ref_get"
        return path

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix(f"/repos/{self.full_name}")
        key = self._key(path)
        self.requests.append((request.method, key))
        if request.method == "GET":
            return self._read(key, path, request)
        action = (self.fail.get(key) or [None]).pop(0) if self.fail.get(key) else None
        if isinstance(action, httpx.Response):
            return action
        if action == "timeout":
            raise httpx.ReadTimeout("timed out")
        created = self._create(key, json.loads(request.content))
        if action == "lost":
            raise httpx.ReadTimeout("timed out")
        return created

    def _read(self, key: str, path: str, request: httpx.Request) -> httpx.Response:
        if path == f"/git/commits/{self.base}":
            return httpx.Response(200, json={"sha": self.base, "tree": {"sha": "tree0"}})
        if path.startswith("/branches/"):  # the FR9.15 check before any write
            exists = path.removeprefix("/branches/") in self.refs
            return httpx.Response(200, json={}) if exists else resp(404, message="Not Found")
        if path.startswith("/contents/"):
            return httpx.Response(200, content=self.files[path.removeprefix("/contents/")])
        lists = {"ref_get": "ref_get", "pull": "pull_list", "review": "review_list"}
        if lists.get(key, "comment_list" if key == "comment" else None) in self.unreadable:
            return resp(500)
        if key == "ref_get":
            branch = path.split("/git/ref/heads/", 1)[1]
            sha = self.refs.get(branch)
            if sha is None:
                return resp(404, message="Not Found")
            return httpx.Response(200, json={"ref": f"refs/heads/{branch}", "object": {"sha": sha}})
        if key == "pull":
            head = request.url.params["head"].split(":", 1)[1]
            base = request.url.params["base"]
            return httpx.Response(
                200,
                json=[
                    p for p in self.pulls if p["head"]["ref"] == head and p["base"]["ref"] == base
                ],
            )
        items = self.reviews if key == "review" else self.comments
        page, per_page = int(request.url.params["page"]), int(request.url.params["per_page"])
        return httpx.Response(200, json=items[(page - 1) * per_page : page * per_page])

    def _create(self, key: str, body: dict) -> httpx.Response:
        if key == "tree":
            return httpx.Response(201, json={"sha": "tree1"})
        if key == "commit":
            return httpx.Response(201, json={"sha": NEW})
        if key == "ref":
            branch = body["ref"].removeprefix("refs/heads/")
            if branch in self.refs:
                return resp(422, message="Reference already exists")
            self.refs[branch] = body["sha"]
            return httpx.Response(201, json={"ref": body["ref"], "object": {"sha": body["sha"]}})
        if key == "pull":
            number = len(self.pulls) + 5
            pull = pull_json(number, body["head"], self.refs[body["head"]], self.full_name)
            self.pulls.append(pull)
            return httpx.Response(201, json=pull)
        if key == "review":
            review = {
                "id": 100 + len(self.reviews),
                "user": {"login": BOT},
                "commit_id": body["commit_id"],
                "body": body["body"],
            }
            self.reviews.append(review)
            return httpx.Response(200, json=review)
        comment = {"id": 200 + len(self.comments), "user": {"login": BOT}, "body": body["body"]}
        self.comments.append(comment)
        return httpx.Response(201, json=comment)


def pull_json(number: int, branch: str, sha: str, repo: str = "o/r") -> dict:
    return {
        "number": number,
        "html_url": f"https://github.com/{repo}/pull/{number}",
        "head": {"ref": branch, "sha": sha},
        "base": {"ref": "main", "repo": {"full_name": repo}},
    }


@pytest.fixture
def repo(clock, token, monkeypatch):
    monkeypatch.setattr(get_settings(), "github_app_slug", "codeaudit-app")
    fake = FakeRepo()
    github.set_transport(httpx.MockTransport(fake))
    yield fake
    github.set_transport(None)


def deliver() -> github.CreatedPull:
    return github.create_fix_pull_request(
        42, "o/r", BASE, "main", "codeaudit/fix", "Fix", "Body", {"a.py": "x = 1\n"}, "Fix"
    )


def review(comments: list[dict] | None = None) -> github.PostedReview:
    return github.post_review(
        42, "o/r", 7, "b" * 40, f"Findings\n\n{MARKER}", comments or [], marker=MARKER
    )


def test_tree_and_commit_are_retried_once_after_an_unclear_failure(repo):
    repo.fail = {"tree": ["lost"], "commit": [resp(502)]}
    assert deliver().number == 5
    assert (repo.posts("tree"), repo.posts("commit")) == (2, 2)  # content-addressed: safe


def test_ref_timeout_where_our_branch_exists_continues(repo):
    repo.fail = {"ref": ["lost"]}
    assert deliver().number == 5
    assert repo.posts("ref") == 1 and repo.refs == {"codeaudit/fix": NEW}


def test_ref_timeout_with_nothing_created_retries_once(repo):
    repo.fail = {"ref": ["timeout"]}
    deliver()
    assert repo.posts("ref") == 2 and repo.refs == {"codeaudit/fix": NEW}


def test_branch_pointing_elsewhere_is_refused_not_adopted(repo):
    repo.refs["codeaudit/fix"] = "d" * 40  # someone else's branch appeared meanwhile
    repo.fail = {"ref": ["timeout"]}
    with pytest.raises(github.GitHubError) as raised:
        deliver()
    assert str(raised.value) == "Branch already exists." and raised.value.status == 422
    assert repo.posts("ref") == 1 and repo.posts("pull") == 0
    assert repo.refs == {"codeaudit/fix": "d" * 40}


def test_ref_check_unreadable_means_no_retry(repo):
    repo.fail = {"ref": ["timeout"]}
    repo.unreadable = {"ref_get"}
    with pytest.raises(github.GitHubError, match="couldn't confirm it") as raised:
        deliver()
    assert repo.posts("ref") == 1 and repo.posts("pull") == 0
    assert raised.value.branch_created is False


def test_pr_open_timeout_where_the_pr_exists_makes_no_second_pr(repo):
    repo.fail = {"pull": ["lost"]}
    pr = deliver()
    assert (pr.number, pr.url) == (5, "https://github.com/o/r/pull/5")
    assert repo.posts("pull") == 1 and len(repo.pulls) == 1


def test_pr_open_timeout_with_nothing_created_retries_once(repo):
    repo.fail = {"pull": ["timeout"]}
    assert deliver().number == 5
    assert repo.posts("pull") == 2 and len(repo.pulls) == 1


def test_open_pr_with_another_head_sha_is_not_adopted(repo):
    repo.pulls.append(pull_json(9, "codeaudit/fix", "e" * 40))
    repo.fail = {"pull": ["timeout"]}
    with pytest.raises(github.GitHubError) as raised:
        deliver()
    assert str(raised.value) == (
        "GitHub may have created the Pull Request, but CodeAudit couldn't confirm it. Check "
        "the repository before trying again."
    )
    assert repo.posts("pull") == 1 and raised.value.branch_created is True


@pytest.mark.parametrize(
    "found",
    [
        [pull_json(8, "codeaudit/fix", NEW), pull_json(9, "codeaudit/fix", NEW)],  # several
        [pull_json(8, "codeaudit/fix", NEW, repo="fork/r")],  # another base repository
    ],
)
def test_ambiguous_pr_matches_are_not_adopted(repo, found):
    repo.pulls += found
    repo.fail = {"pull": ["timeout"]}
    with pytest.raises(github.GitHubError, match="couldn't confirm it"):
        deliver()
    assert repo.posts("pull") == 1


def test_pr_list_unreadable_means_no_retry(repo):
    repo.fail = {"pull": ["timeout"]}
    repo.unreadable = {"pull_list"}
    with pytest.raises(github.GitHubError, match="couldn't confirm it") as raised:
        deliver()
    assert repo.posts("pull") == 1 and raised.value.branch_created is True


def test_final_error_keeps_http_status_and_github_message(repo):
    repo.fail = {"pull": [resp(503, message="Service unavailable")] * 2}
    with pytest.raises(github.GitHubError) as raised:
        deliver()
    error = raised.value
    assert str(error) == "GitHub could not open the pull request (HTTP 503): Service unavailable."
    assert error.http_status == 503 and error.temporary and error.branch_created
    assert repo.posts("pull") == 2 and repo.pulls == []


def test_confirmed_rate_limit_on_a_write_is_retried_once(repo, clock):
    limited = resp(403, {"retry-after": "7"}, "You have exceeded a secondary rate limit.")
    repo.fail = {"pull": [limited]}
    assert deliver().number == 5
    assert repo.posts("pull") == 2 and clock.sleeps == [7.0]
    # A rate limit is no unclear failure: GitHub wasn't asked whether the PR exists.
    assert ("GET", "pull") not in repo.requests


def test_two_rate_limits_on_a_write_fail_with_the_rate_limit_message(repo, clock):
    limited = resp(429, {"retry-after": "3"})
    repo.fail = {"ref": [limited, limited]}
    with pytest.raises(github.GitHubError) as raised:
        deliver()
    assert str(raised.value) == github.RATE_LIMITED and raised.value.http_status == 429
    assert repo.posts("ref") == 2 and repo.refs == {}


def test_plain_403_on_a_write_is_a_permission_error_not_retried(repo):
    repo.fail = {"tree": [resp(403, message="Resource not accessible by integration")]}
    with pytest.raises(github.GitHubError, match="not allowed to create the commit"):
        deliver()
    assert repo.posts("tree") == 1


def test_write_never_waits_past_the_deadline(repo, clock):
    repo.fail = {"pull": [resp(429, {"retry-after": "120"})]}
    with github.deadline(clock.t + 60), pytest.raises(github.GitHubError) as raised:
        deliver()
    assert str(raised.value) == github.RATE_LIMITED
    assert repo.posts("pull") == 1 and clock.sleeps == []


def test_review_timeout_where_our_review_exists_makes_no_second_review(repo):
    repo.fail = {"review": ["lost"]}
    assert review().review_id == 100
    assert repo.posts("review") == 1 and len(repo.reviews) == 1


def test_review_timeout_with_nothing_posted_retries_once(repo):
    repo.fail = {"review": ["timeout"]}
    assert review().review_id == 100
    assert repo.posts("review") == 2 and len(repo.reviews) == 1


def test_review_by_another_user_is_not_adopted(repo):
    repo.reviews.append(
        {"id": 50, "user": {"login": "sara"}, "commit_id": "b" * 40, "body": f"x\n{MARKER}"}
    )
    repo.fail = {"review": ["timeout"]}
    assert review().review_id == 101  # a new review, not sara's
    assert repo.posts("review") == 2


def test_older_review_with_the_same_text_is_not_adopted(repo):
    repo.reviews.append(
        {
            "id": 50,
            "user": {"login": BOT},
            "commit_id": "b" * 40,
            "body": f"Findings\n\n{OTHER_MARKER}",
        }
    )
    repo.fail = {"review": ["timeout"]}
    assert review().review_id == 101
    assert repo.posts("review") == 2


def test_our_review_is_found_on_a_later_page(repo):
    repo.reviews += [
        {"id": i, "user": {"login": "sara"}, "commit_id": "b" * 40, "body": "lgtm"}
        for i in range(1, 101)
    ]
    repo.fail = {"review": ["lost"]}
    assert review().review_id == 200  # GitHub's 101st review, on page 2
    assert repo.posts("review") == 1


def test_review_list_unreadable_means_no_retry(repo):
    repo.fail = {"review": ["timeout"]}
    repo.unreadable = {"review_list"}
    with pytest.raises(github.GitHubError, match="couldn't confirm it"):
        review()
    assert repo.posts("review") == 1


def test_fallback_comment_timeout_where_ours_exists_makes_no_second_comment(repo):
    inline = [{"path": "a.py", "line": 3, "side": "RIGHT", "body": "eval"}]
    repo.fail = {"review": [resp(422, message="Line could not be resolved")], "comment": ["lost"]}
    assert review(inline).issue_comment_id == 200
    assert repo.posts("comment") == 1 and len(repo.comments) == 1


def test_fallback_comment_with_another_scan_marker_is_not_adopted(repo):
    repo.comments.append({"id": 150, "user": {"login": BOT}, "body": f"Old\n{OTHER_MARKER}"})
    inline = [{"path": "a.py", "line": 3, "side": "RIGHT", "body": "eval"}]
    repo.fail = {
        "review": [resp(422, message="Line could not be resolved")],
        "comment": ["timeout"],
    }
    assert review(inline).issue_comment_id == 201
    assert repo.posts("comment") == 2


@pytest.mark.parametrize(
    ("answer", "ours"),
    [
        ({"object": {"sha": NEW}}, True),
        ({"object": {"sha": "d" * 40}}, False),
        ({}, False),
    ],
)
def test_our_branch(answer, ours):
    assert github._our_branch(answer, NEW) is ours


def test_our_pull_needs_our_head_sha_and_base_repository():
    assert github._our_pull(pull_json(5, "b", NEW), NEW, "o/r")
    assert github._our_pull(pull_json(5, "b", NEW, repo="O/R"), NEW, "o/r")  # case-insensitive
    assert not github._our_pull(pull_json(5, "b", "e" * 40), NEW, "o/r")
    assert not github._our_pull(pull_json(5, "b", NEW, repo="fork/r"), NEW, "o/r")
    assert not github._our_pull({}, NEW, "o/r")


def test_our_review_and_our_comment_need_the_bot_and_the_marker():
    mine = {"user": {"login": BOT}, "commit_id": NEW, "body": f"x\n{MARKER}"}
    assert github._our_review(mine, BOT, NEW, MARKER)
    assert not github._our_review({**mine, "user": {"login": "sara"}}, BOT, NEW, MARKER)
    assert not github._our_review({**mine, "commit_id": BASE}, BOT, NEW, MARKER)
    assert not github._our_review(mine, BOT, NEW, OTHER_MARKER)
    assert github._our_comment(mine, BOT, MARKER)
    assert not github._our_comment({**mine, "user": None}, BOT, MARKER)
    assert not github._our_comment({**mine, "body": None}, BOT, MARKER)


def test_code_exchange_5xx_asks_to_try_again(clock, transport):
    script = transport(resp(502))
    with pytest.raises(github.GitHubError) as raised:
        github.exchange_user_code("one-time-code")
    assert str(raised.value) == "GitHub authorization could not be completed. Try again."
    assert raised.value.http_status == 502 and len(script.requests) == 1


def test_code_exchange_after_a_confirmed_rate_limit_is_retried_once(clock, transport):
    script = transport(resp(429, {"retry-after": "2"}), ok({"access_token": "ghu_x"}))
    assert github.exchange_user_code("one-time-code") == "ghu_x"
    assert len(script.requests) == 2 and clock.sleeps == [2.0]
