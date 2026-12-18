"""FR6.11 open Pull Request listing across GitHub's pages (M6 Phase 6A re-check).

FR6.11: "list the repository's open Pull Requests whose base is the project's branch". GitHub
returns at most 100 per page ("List pull requests", `per_page` and `page`), so a repository with
more than 100 open Pull Requests needs further pages. The client stops after 5 pages (500 Pull
Requests): that cap is our safeguard, not an SRS limit."""

import httpx
import pytest

from app.persistence.github import client as github


def pull(number: int) -> dict:
    return {
        "number": number,
        "title": f"PR {number}",
        "state": "open",
        "user": {"login": "dev"},
        "head": {"ref": f"feature/{number}", "sha": f"{number:040d}"},
        "base": {"ref": "main", "sha": "b" * 40},
        "updated_at": "2026-12-01T10:00:00Z",
    }


class Pages:
    """GitHub's pull list for `total` open Pull Requests on `main`, 100 a page."""

    def __init__(self, total: int) -> None:
        self.total = total
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        params = request.url.params
        page, per_page = int(params["page"]), int(params["per_page"])
        start = (page - 1) * per_page
        numbers = range(start + 1, min(start + per_page, self.total) + 1)
        return httpx.Response(200, json=[pull(n) for n in numbers])


@pytest.fixture
def pages(monkeypatch):
    monkeypatch.setattr(github, "installation_token", lambda installation_id: "t")

    def use(total: int) -> Pages:
        fake = Pages(total)
        github.set_transport(httpx.MockTransport(fake))
        return fake

    yield use
    github.set_transport(None)


def test_open_pull_requests_on_later_pages_are_listed(pages):
    fake = pages(150)
    pulls = github.list_pull_requests(42, "acme-labs/payments-api", "main")
    assert [p.number for p in pulls] == list(range(1, 151))
    assert [r.url.params["page"] for r in fake.requests] == ["1", "2"]
    for r in fake.requests:  # every page asks for open Pull Requests on the project's branch
        assert (r.url.params["state"], r.url.params["base"], r.url.params["per_page"]) == (
            "open",
            "main",
            "100",
        )


def test_a_full_last_page_reads_one_more_page(pages):
    fake = pages(100)
    assert len(github.list_pull_requests(42, "acme-labs/payments-api", "main")) == 100
    assert [r.url.params["page"] for r in fake.requests] == ["1", "2"]


def test_listing_stops_after_five_pages(pages):
    """Our safeguard: at most 500 Pull Requests are listed."""
    fake = pages(650)
    assert len(github.list_pull_requests(42, "acme-labs/payments-api", "main")) == 500
    assert len(fake.requests) == 5
