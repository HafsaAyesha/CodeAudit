"""Module 8 Phase 4: the redaction boundary, field by field, and its documented limits.

The scan-level paths (database, API, exports, PR comments, run records, warnings and logs)
are in tests/integration/static_analysis/test_static_pipeline.py.
"""

import json
import logging
import textwrap
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from app.business.services.analysis import redaction
from app.business.services.analysis.analysers import static
from app.business.services.analysis.base import RawFinding
from app.business.workflows import fix_validation
from tests.support.analysers import context, write

SECRET = "S3cretPass99"
TOKEN = "ghp_aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789"
ENTROPY = "9f8e7d6c5b4a39281706f5e4d3c2b1a0"
CODE = textwrap.dedent(
    f"""\
    import hashlib

    DB_PASSWORD = "{SECRET}"
    # deploy token: {TOKEN}
    CHECKSUMS = ["{ENTROPY}"]


    def run(x):
        return eval(x), hashlib.md5(DB_PASSWORD.encode())
    """
)


def text_of(findings) -> str:
    return json.dumps(
        [[f.message, f.anchor, f.evidence] for f in findings], default=str, ensure_ascii=False
    )


@pytest.fixture
def ctx(tmp_path):
    return context(write(tmp_path, {"m.py": CODE}), architecture={})


def planted(ctx) -> RawFinding:
    """A finding from any analyser that quotes the secret in every field it has."""
    return RawFinding(
        rule_id="CA-SE-001",
        file_path="m.py",
        line_start=3,
        line_end=9,
        message=f"Constant {SECRET} is long",
        anchor=f'|DB_PASSWORD = "{SECRET}"|',
        evidence={
            "snippet": ctx.snippet("m.py", 3, 9),
            "by_analyser": {"X": {"snippet": ctx.snippet("m.py", 1, 5), "note": [SECRET]}},
            "flow": {"text": f"value {SECRET} reaches eval"},
        },
    )


@pytest.mark.parametrize("field", ["message", "anchor", "snippet", "nested"])
def test_each_field_is_redacted(ctx, field):
    """ATC-89."""
    finding = planted(ctx)
    redaction.redact(ctx.index, {"SE_STANDARDS": [finding]})
    value = {
        "message": finding.message,
        "anchor": finding.anchor,
        "snippet": finding.evidence["snippet"]["code"],
        "nested": json.dumps([finding.evidence["by_analyser"], finding.evidence["flow"]]),
    }[field]
    assert SECRET not in value
    assert redaction.MASK in value


def test_tool_error_text_is_redacted_quoted_or_not(ctx):
    raw = f"bandit failed near DB_PASSWORD = '{SECRET}' and again at {SECRET}"
    masked = redaction.redact_text(ctx.index, raw)
    assert SECRET not in masked
    assert masked.startswith("bandit failed near DB_PASSWORD = '***'")
    # Without an index only quoted text can be recognised.
    assert redaction.redact_text(None, raw) == (
        f"bandit failed near DB_PASSWORD = '***' and again at {SECRET}"
    )


def test_crash_frames_name_the_type_but_not_the_message():
    try:
        raise ValueError(f"cannot parse {SECRET}")
    except ValueError as exc:
        text = redaction.frames(exc)
    assert text.startswith("\nValueError at:\n")
    assert "test_redaction.py" in text
    assert SECRET not in text


def test_ca_sec_004_on_identifies_named_literals_and_secrets_in_comments(ctx):
    findings = static.StaticAnalyser().run(ctx).findings
    probe = planted(ctx)
    redaction.redact(ctx.index, {"STATIC": findings, "SE_STANDARDS": [probe]})
    text = text_of([*findings, probe])
    assert SECRET not in text and TOKEN not in text
    # detect-secrets' entropy results count only on a line with a secret-looking name, so a
    # high-entropy string with no such name is never identified: the documented limit.
    assert ENTROPY in text


def test_ca_sec_004_off_keeps_the_ast_detector_and_has_the_documented_limit(tmp_path):
    """With CA-SEC-004 disabled, detect-secrets does not run. The always-on AST detector
    still finds the named literal, but a token in a comment and a high-entropy string with no
    secret-looking name are not identified, so a snippet that shows them is not masked. This
    is the documented limit (docs/module8-static-analysis.md, Redaction)."""
    ctx = context(
        write(tmp_path, {"m.py": CODE}),
        architecture={},
        rule_settings={"CA-SEC-004": {"enabled": False}},
    )
    findings = static.StaticAnalyser().run(ctx).findings
    redaction.redact(ctx.index, {"STATIC": findings})
    assert not [f for f in findings if f.rule_id == "CA-SEC-004"]
    # md5 on line 9 has a snippet from line 7; widen one to cover lines 3 to 5.
    probe = planted(ctx)
    redaction.redact(ctx.index, {"STATIC": findings, "SE_STANDARDS": [probe]})
    text = text_of([*findings, probe])
    assert SECRET not in text
    assert TOKEN in text and ENTROPY in text  # not identified: the documented limit


def test_fix_validation_redacts_findings_before_comparing_them(ctx):
    scan = SimpleNamespace(
        config_snapshot={"rule_settings": {}, "thresholds": {}, "architecture": {}},
        selected_analysers=["STATIC"],
    )
    ctx_root = ctx.root
    normalised = fix_validation._analyse(ctx_root, ctx.index, ["m.py"], scan)
    assert {"CA-SEC-001", "CA-SEC-004", "CA-SEC-006"} <= {n.rule_id for n in normalised}
    text = json.dumps([asdict(n) for n in normalised], default=str)
    assert SECRET not in text and TOKEN not in text


def test_fix_validation_analyser_failure_is_redacted(ctx, monkeypatch, caplog):
    def crash(*args, **kwargs):
        raise ValueError(f"cannot parse output near {SECRET}")

    monkeypatch.setattr(static, "run_module", crash)
    scan = SimpleNamespace(
        config_snapshot={"rule_settings": {}, "thresholds": {}, "architecture": {}},
        selected_analysers=["STATIC"],
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(fix_validation.AnalyserFailed) as raised:
        fix_validation._analyse(ctx.root, ctx.index, ["m.py"], scan)
    assert SECRET not in str(raised.value)
    assert "ValueError at:" in caplog.text
    assert SECRET not in caplog.text


def test_a_crashed_validation_logs_and_stores_no_exception_text(monkeypatch, caplog):
    stored = []
    monkeypatch.setattr(fix_validation, "fail", lambda uow, vid, reason: stored.append(reason))
    try:
        raise KeyError(f"DB_PASSWORD = '{SECRET}'")
    except KeyError as exc:
        with caplog.at_level(logging.DEBUG):
            fix_validation.crashed(None, 7, exc)
    assert stored == ["Internal error: KeyError"]
    assert "KeyError at:" in caplog.text
    assert SECRET not in caplog.text


def test_redaction_is_idempotent(ctx):
    once = planted(ctx)
    redaction.redact(ctx.index, {"SE_STANDARDS": [once]})
    twice = planted(ctx)
    redaction.redact(ctx.index, {"SE_STANDARDS": [twice]})
    redaction.redact(ctx.index, {"SE_STANDARDS": [twice]})
    assert text_of([twice]) == text_of([once])
    assert 'DB_PASSWORD = "***"' in once.evidence["snippet"]["code"]


def test_a_secret_comment_is_hidden_even_beside_or_with_quotes(tmp_path):
    code = (
        "import hashlib\n"
        f"NAME = 'svc'  # token {TOKEN}\n"
        f"# it's Bob's token: {TOKEN}\n"
        "hashlib.md5(NAME)\n"
    )
    ctx = context(write(tmp_path, {"m.py": code}), architecture={})
    findings = static.StaticAnalyser().run(ctx).findings
    redaction.redact(ctx.index, {"STATIC": findings})
    md5 = next(f for f in findings if f.rule_id == "CA-SEC-006")
    assert TOKEN not in text_of(findings)
    # Line 2 is the secret line (detect-secrets reports a value once per file); the same
    # token on line 3 is masked as a known value.
    assert md5.evidence["snippet"]["start_line"] == 2
    assert md5.evidence["snippet"]["code"].split("\n")[:2] == [
        "NAME = '***'  # ***",
        "# it's Bob's token: ***",
    ]
