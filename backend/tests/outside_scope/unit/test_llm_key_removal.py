"""SEC-3, SEC-4 engineering safeguard: provider error text shown in a fix card and recorded in
``llm_requests`` never carries the caller's key or anything shaped like a key.

The whole flow is in ``tests/outside_scope/integration/test_llm_credentials.py``; these are the
cases.
"""

import httpx
import pytest

from app.persistence.llm import http as llm_http
from app.persistence.llm.base import OTHER_ERROR, QUOTA_EXCEEDED, RATE_LIMITED, without_key


@pytest.mark.parametrize(
    "text",
    [
        "Bad request for key my-own-key-1234.",
        "Header was Authorization: Bearer abcdefgh12345",
        "Key AIzaSyD-0123456789abcdef is not allowed here",
        "Key sk-proj-0123456789abcdef is not allowed here",
        "Key sk-ant-api03-0123456789 is not allowed here",
    ],
)
def test_without_key_removes_the_callers_key_and_key_shapes(text):
    out = without_key(text, "my-own-key-1234")
    assert "[key removed]" in out
    for secret in ("my-own-key-1234", "abcdefgh12345", "AIzaSyD-01", "sk-proj-01", "sk-ant-api"):
        assert secret not in out


def test_without_key_keeps_ordinary_text():
    text = "Resource has been exhausted (e.g. check quota). Ask for more tokens."
    assert without_key(text, None) == text
    assert without_key("short key abc", "abc") == "short key abc"  # under 8: never a real key


def _response(status: int, body, key_header: tuple[str, str]) -> httpx.Response:
    request = httpx.Request("POST", "https://provider.test/v1", headers=[key_header])
    if isinstance(body, str):
        return httpx.Response(status, text=body, request=request)
    return httpx.Response(status, json=body, request=request)


@pytest.mark.parametrize(
    ("status", "quota", "kind"),
    [
        (400, False, OTHER_ERROR),
        (429, False, RATE_LIMITED),
        (429, True, QUOTA_EXCEEDED),
        (500, False, OTHER_ERROR),
    ],
)
@pytest.mark.parametrize(
    "header",
    [("x-goog-api-key", "plain-key-value-77"), ("authorization", "Bearer plain-key-value-77")],
)
@pytest.mark.parametrize("as_text", [False, True])
def test_httpx_adapters_drop_the_sent_key_from_provider_text(status, quota, kind, header, as_text):
    echo = "The key plain-key-value-77 was refused."
    body = echo if as_text else {"error": {"message": echo}}
    with pytest.raises(llm_http.ProviderError) as err:
        llm_http.raise_for("Provider", _response(status, body, header), quota=quota)
    assert err.value.kind == kind
    assert "plain-key-value-77" not in err.value.message
    assert "[key removed]" in err.value.message
