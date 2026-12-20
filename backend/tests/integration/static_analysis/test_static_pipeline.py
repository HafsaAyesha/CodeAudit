"""Module 8 inside the scan pipeline: M5 index -> M8 STATIC -> M7 orchestrator -> M13 aggregator.

These tests use the real StaticAnalyser (and its tools) rather than the fakes in
test_scans.py, so they show that parse failures, analyser failures, coverage, diff-aware
targets, aggregation and secret redaction work together. Each test checks one link, so a
failure points at it.
"""

import json

import pytest
from sqlalchemy import func, select

from app.business.services.analysis.analysers import static
from app.persistence.database.models import Finding, Scan
from app.persistence.database.models.scan import ScanAnalyserCoverage
from app.persistence.static_tools.runner import ToolError
from tests.functional.repository_integration.test_github import gh as gh  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_diff_scans import FILES, github_project, start
from tests.outside_scope.integration.test_diff_scans import repo_gh as repo_gh  # noqa: F401  (fixture)
from tests.outside_scope.integration.test_scans import (
    findings,
    inline_real,
    new_version,
    scan,
    upload_project,
)

assert inline_real  # fixture used by name below

SECRET = "S3cretPass99"
# A secret on line 3, and findings on lines 5 and 6 whose snippets include it.
APP = (
    b"import hashlib\n"
    b"\n"
    b'DB_PASSWORD = "S3cretPass99"\n'
    b"\n"
    b"def run(x):\n"
    b"    return eval(x), hashlib.md5(DB_PASSWORD.encode())\n"
)
CLEAN = b"def run(x):\n    return int(x)\n"
BROKEN = b"def run(x:\n    return eval(x)\n"


def coverage(db, analyser: str) -> dict[str, str]:
    db.expire_all()
    rows = db.scalars(
        select(ScanAnalyserCoverage).where(ScanAnalyserCoverage.analyser == analyser)
    ).all()
    latest = max(r.scan_id for r in rows)
    return {r.file_path: r.coverage_status for r in rows if r.scan_id == latest}


def by_rule(db) -> dict[str, Finding]:
    return {f.rule_id: f for f in findings(db)}


def test_static_findings_are_aggregated_once_and_redacted_everywhere(user_client, inline_real, db):
    project_id, _ = upload_project(user_client, {"app/a.py": APP, "app/broken.py": BROKEN})
    result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "COMPLETED_WITH_WARNINGS", result  # the parse failure
    assert [w["type"] for w in result["warnings"]] == ["PARSE_FAILED"]

    # M5 -> M7: the unparsable file is PARSE_FAILED, the other ANALYSED.
    assert coverage(db, "STATIC") == {"app/a.py": "ANALYSED", "app/broken.py": "PARSE_FAILED"}

    # M8 -> M13: one finding per defect, tool and AST sources merged, STATIC as analyser.
    rows = by_rule(db)
    assert {"CA-SEC-001", "CA-SEC-004", "CA-SEC-006"} <= set(rows)
    assert len([f for f in findings(db) if f.rule_id == "CA-SEC-001"]) == 1
    assert {"ast", "bandit:B307"} <= set(rows["CA-SEC-001"].evidence["sources"])
    assert rows["CA-SEC-001"].analysers == ["STATIC"]
    assert all(f.file_path == "app/a.py" for f in findings(db))

    # The secret is in no stored field, API response or export.
    assert_not_exposed(user_client, project_id, db)


def assert_not_exposed(user_client, project_id, db) -> None:
    stored = json.dumps(
        [[f.message, f.evidence, f.fingerprint] for f in findings(db)],
        default=str,
        ensure_ascii=False,
    )
    assert SECRET not in stored
    listing = user_client.get(f"/api/projects/{project_id}/findings")
    assert listing.json()["items"] and SECRET not in listing.text
    for item in listing.json()["items"]:
        detail = user_client.get(f"/api/projects/{project_id}/findings/{item['id']}")
        assert detail.status_code == 200 and SECRET not in detail.text
    for fmt in ("csv", "json"):
        exported = user_client.get(
            f"/api/projects/{project_id}/exports", params={"content": "findings", "format": fmt}
        )
        assert exported.status_code == 200
        assert SECRET not in exported.text


def test_secret_is_not_exposed_with_ca_sec_004_disabled(user_client, inline_real, db):
    # detect-secrets does not run, but the always-on AST detector still finds DB_PASSWORD,
    # so the md5 snippet, which shows line 3, is masked.
    code = APP.replace(b"\ndef run(x):", b"hashlib.md5(DB_PASSWORD.encode())\n\n\ndef run(x):")
    project_id, _ = upload_project(user_client, {"app/a.py": code})
    response = user_client.put(
        f"/api/projects/{project_id}/settings/rules",
        json={"enabled_analysers": ["STATIC"], "rule_settings": {"CA-SEC-004": {"enabled": False}}},
    )
    assert response.status_code == 200, response.text
    result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "COMPLETED", result
    rules = {f.rule_id for f in findings(db)}
    assert "CA-SEC-004" not in rules and {"CA-SEC-001", "CA-SEC-006"} <= rules
    md5 = next(f for f in findings(db) if f.rule_id == "CA-SEC-006" and f.line_start == 4)
    assert 'DB_PASSWORD = "***"' in md5.evidence["snippet"]["code"]
    assert_not_exposed(user_client, project_id, db)


def test_unquoted_secret_in_a_tool_error_is_masked_everywhere(
    user_client, inline_real, db, monkeypatch, caplog
):
    def broken_tool(*args, **kwargs):
        raise ToolError(f"bandit exited with code 2 near {SECRET}")

    monkeypatch.setattr(static, "run_module", broken_tool)
    project_id, _ = upload_project(user_client, {"app/a.py": APP})
    with caplog.at_level("DEBUG"):
        result = scan(user_client, project_id, ["STATIC", "SE_STANDARDS"])
    runs = {r["analyser"]: r for r in result["analyser_runs"]}
    assert runs["STATIC"]["status"] == "FAILED"
    assert runs["STATIC"]["error_message"] == "bandit exited with code 2 near ***"
    warning = next(w for w in result["warnings"] if w["type"] == "ANALYSER_FAILED")
    assert "near ***" in warning["message"]
    assert "bandit exited with code 2 near ***" in caplog.text
    assert SECRET not in caplog.text
    assert SECRET not in json.dumps(result)


def test_parse_failure_keeps_static_findings_open(user_client, inline_real, db):
    project_id, repo_id = upload_project(user_client, {"app/a.py": APP})
    scan(user_client, project_id, ["STATIC"])
    assert by_rule(db)["CA-SEC-001"].status == "OPEN"
    new_version(user_client, repo_id, {"app/a.py": BROKEN, "app/b.py": CLEAN})
    result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "COMPLETED_WITH_WARNINGS", result
    assert coverage(db, "STATIC")["app/a.py"] == "PARSE_FAILED"
    assert {f.status for f in findings(db)} == {"OPEN"}  # not Fixed: a.py was not analysed


def test_failed_static_run_does_not_fix_old_findings(user_client, inline_real, db, monkeypatch):
    project_id, repo_id = upload_project(user_client, {"app/a.py": APP})
    scan(user_client, project_id, ["STATIC", "SE_STANDARDS"])
    before = {f.id for f in findings(db) if "STATIC" in f.analysers}
    assert before

    def broken_tool(*args, **kwargs):
        raise ToolError("bandit exited with code 2: DB_PASSWORD = 'S3cretPass99'")

    monkeypatch.setattr(static, "run_module", broken_tool)
    new_version(user_client, repo_id, {"app/a.py": CLEAN})
    result = scan(user_client, project_id, ["STATIC", "SE_STANDARDS"])

    # M7: STATIC failed, the other analyser finished, the scan completed with a warning.
    runs = {r["analyser"]: r for r in result["analyser_runs"]}
    assert runs["STATIC"]["status"] == "FAILED"
    assert runs["SE_STANDARDS"]["status"] == "DONE"
    assert result["status"] == "COMPLETED_WITH_WARNINGS"
    warning = next(w for w in result["warnings"] if w["type"] == "ANALYSER_FAILED")
    assert "STATIC" in warning["message"]
    # Tool output quoting source code is masked in the run record and the warning.
    assert SECRET not in json.dumps(result)

    # M13: no coverage for STATIC in this scan, so its findings stay Open, not Fixed, and
    # no partial STATIC result was stored.
    db.expire_all()
    assert not db.scalars(
        select(ScanAnalyserCoverage).where(
            ScanAnalyserCoverage.analyser == "STATIC",
            ScanAnalyserCoverage.scan_id == db.scalar(select(func.max(Scan.id))),
        )
    ).all()
    rows = {f.id: f for f in findings(db)}
    assert all(rows[i].status == "OPEN" for i in before)


def test_a_successful_static_run_fixes_findings_it_no_longer_reports(user_client, inline_real, db):
    project_id, repo_id = upload_project(user_client, {"app/a.py": APP})
    scan(user_client, project_id, ["STATIC"])
    new_version(user_client, repo_id, {"app/a.py": CLEAN})
    result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "COMPLETED", result
    assert {f.status for f in findings(db)} == {"FIXED"}


@pytest.fixture
def secret_pr(monkeypatch):
    # The PR adds eval on line 2 of app/a.py, which also holds a default password on line 1.
    monkeypatch.setitem(
        FILES["b" * 40],
        "app/a.py",
        b'def run(x, password="S3cretPass99"):\n    return eval(x)\n',
    )


def test_diff_aware_static_scan_reports_changed_files_and_posts_no_secret(
    user_client,
    repo_gh,
    inline_real,
    secret_pr,
    db,  # noqa: F811
):
    project_id = github_project(user_client, comments=True)
    response = start(user_client, project_id, diff_mode="PULL_REQUEST", pr_number=42)
    assert response.status_code == 201, response.text
    body = user_client.get(f"/api/projects/{project_id}/scans/1").json()
    assert body["status"] == "COMPLETED", body
    # Only changed files produce findings (app/b.py has eval too but is unchanged), and
    # only they are covered, so findings in unchanged files can never be marked Fixed.
    assert {f.file_path for f in findings(db)} == {"app/a.py"}
    assert set(coverage(db, "STATIC")) == {"app/a.py", "app/c.py"}
    rules = {f.rule_id for f in findings(db)}
    assert {"CA-SEC-001", "CA-SEC-004"} <= rules
    posted = json.dumps([repo_gh.reviews, repo_gh.issue_comments])
    assert "CA-SEC-001" in posted
    assert SECRET not in posted


def test_exception_text_never_reaches_logs_or_records(
    user_client, inline_real, db, monkeypatch, caplog
):
    # A failure that is not a ToolError (here a crash inside a tool parser) carries a message
    # quoting source code. It is masked in the run record and the warning, and the log line,
    # at every level including debug, holds the stack but not the message.
    def crashing_tool(*args, **kwargs):
        raise ValueError(f"cannot parse output near DB_PASSWORD = '{SECRET}'")

    monkeypatch.setattr(static, "run_module", crashing_tool)
    project_id, _ = upload_project(user_client, {"app/a.py": APP})
    with caplog.at_level("DEBUG"):
        result = scan(user_client, project_id, ["STATIC", "SE_STANDARDS"])
    runs = {r["analyser"]: r for r in result["analyser_runs"]}
    assert runs["STATIC"]["status"] == "FAILED"
    assert "ValueError at:" in caplog.text  # the stack is still logged
    assert SECRET not in caplog.text
    assert SECRET not in json.dumps(result)
    assert all(SECRET not in json.dumps([f.message, f.evidence]) for f in findings(db))


def test_one_mutable_default_gives_one_finding_across_m8_and_m12(user_client, inline_real, db):
    code = (
        b'"""Cart helpers."""\n'
        b"\n"
        b"\n"
        b"def add(item, items=[]):\n"
        b'    """Add an item."""\n'
        b"    items.append(item)\n"
        b"    return items\n"
    )
    project_id, _ = upload_project(user_client, {"app/cart.py": code})
    result = scan(user_client, project_id, ["STATIC", "SE_STANDARDS"])
    runs = {r["analyser"]: r["status"] for r in result["analyser_runs"]}
    assert runs == {"STATIC": "DONE", "SE_STANDARDS": "DONE"}
    on_line = [f for f in findings(db) if f.file_path == "app/cart.py" and f.line_start == 4]
    mutable = [
        f
        for f in on_line
        if f.rule_id == "CA-REL-004"
        or any(w in f.message.lower() for w in ("mutable", "dangerous default", "w0102"))
    ]
    # Exactly one finding, CA-REL-004 from STATIC. Module 12 must never enable Pylint W0102
    # (dangerous-default-value); if it does, this test fails.
    assert [(f.rule_id, f.analysers) for f in mutable] == [("CA-REL-004", ["STATIC"])]


def test_every_rule_through_the_pipeline_and_api(user_client, inline_real, db):
    """ATC-97: Phase 9: the 24-rule matrix scanned end to end. Each positive file gives one stored
    finding with the catalogue category and severity, its location, message and evidence, and
    the API shows the same; no negative file gives anything."""
    from app.business.rules.catalogue import RULES_BY_ID
    from tests.unit.static_analysis.test_static_rule_matrix import CASES, STATIC_RULES, neg, pos

    files = {"pkg/__init__.py": b""}
    for rule, c in CASES.items():
        files[pos(rule)] = c["positive"].encode()
        files[neg(rule)] = c["negative"].encode()
    project_id, _ = upload_project(user_client, files)
    result = scan(user_client, project_id, ["STATIC"])
    assert result["status"] == "COMPLETED", result
    assert set(coverage(db, "STATIC").values()) == {"ANALYSED"}

    stored = findings(db)
    assert sorted((f.rule_id, f.file_path) for f in stored) == sorted(
        (rule, pos(rule)) for rule in STATIC_RULES
    )
    items = user_client.get(
        f"/api/projects/{project_id}/findings", params={"page_size": 100}
    ).json()["items"]
    shown = {item["rule_id"]: item for item in items}
    assert len(items) == 24
    for f in stored:
        rule, expected = RULES_BY_ID[f.rule_id], CASES[f.rule_id]
        assert (f.category, f.severity) == (rule.category, rule.severity), f.rule_id
        assert (f.line_start, f.line_end) == expected["lines"], f.rule_id
        assert expected["message"] in f.message, f.rule_id
        assert f.evidence["sources"] == expected["sources"], f.rule_id
        assert f.evidence["snippet"]["code"], f.rule_id
        assert f.analysers == ["STATIC"] and f.status == "OPEN"
        item = shown[f.rule_id]
        assert (item["category"], item["severity"]) == (rule.category, rule.severity)
        assert (item["file_path"], item["line_start"], item["line_end"]) == (
            f.file_path,
            f.line_start,
            f.line_end,
        )
        assert item["rule_name"] == rule.name and item["message"] == f.message
