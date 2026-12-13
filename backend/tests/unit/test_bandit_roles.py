"""Module 8 Phase 5: every Bandit code has one documented role, and each role is tested.

Tier 1 (confirm-only) codes add "bandit:<code>" to a finding CodeAudit's own check made on the
same occurrence; they never create one. Tier 2 (independent) codes create findings for their
rule. The tier-2 cases are in test_static_engine.py (TIER2); this file checks the policy, the
confirm-only matrix, and the version pin that ties Bandit to the BO-3 results.
"""

import json
import re
import tomllib
from pathlib import Path

import pytest

from app.business.rules.catalogue import RULES_BY_ID
from app.business.services.analysis import aggregator
from app.business.services.analysis.analysers import static
from app.persistence.static_tools.runner import tool_versions
from tests.unit.test_analysers import CLEAN_TOOL_OUTPUT, context, found, write

BACKEND = Path(__file__).resolve().parents[2]

CONFIRM_ONLY = {
    "B102": "CA-SEC-001",
    "B307": "CA-SEC-001",
    "B602": "CA-SEC-003",
    "B605": "CA-SEC-003",
    "B311": "CA-SEC-007",
    "B608": "CA-SEC-002",
    "B105": "CA-SEC-004",
    "B106": "CA-SEC-004",
    "B107": "CA-SEC-004",
}
INDEPENDENT = {
    "B301": "CA-SEC-005",
    "B302": "CA-SEC-005",
    "B506": "CA-SEC-005",
    "B303": "CA-SEC-006",
    "B324": "CA-SEC-006",
    "B501": "CA-SEC-008",
}


def test_every_bandit_code_has_exactly_one_approved_role():
    assert set(static.CONFIRM_ONLY_BANDIT) == set(CONFIRM_ONLY)
    assert set(static.INDEPENDENT_BANDIT) == set(INDEPENDENT)
    assert static.BANDIT_RULES == {**CONFIRM_ONLY, **INDEPENDENT}
    assert not static.CONFIRM_ONLY_BANDIT & static.INDEPENDENT_BANDIT


def test_every_bandit_code_and_role_is_documented():
    doc = (BACKEND.parent / "docs" / "module8-static-analysis.md").read_text(encoding="utf-8")
    section = doc[doc.index("### Bandit roles") :]
    section = section[: section.index("\n## ")]
    for code, rule in {**CONFIRM_ONLY, **INDEPENDENT}.items():
        role = "Confirm-only" if code in CONFIRM_ONLY else "Independent"
        assert re.search(rf"\| {code} \| {rule} \| {role} \|", section), code


# Tier 1: one fixture, each code with a safe (constant or non-secret) and an unsafe form ---------

CONFIRM_CODE = """\
import os
import random
import subprocess


def b102(code):
    exec("print(1)")  # SAFE:B102
    exec(code)  # BAD:B102


def b307(expr):
    eval("1 + 1")  # SAFE:B307
    eval(expr)  # BAD:B307


def b602(cmd):
    subprocess.run("uptime", shell=True)  # SAFE:B602
    subprocess.run(cmd, shell=True)  # BAD:B602


def b605(cmd):
    os.system("ls")  # SAFE:B605
    os.system(cmd)  # BAD:B605


def b311():
    roll = random.randint(1, 6)  # SAFE:B311
    reset_token = random.getrandbits(64)  # BAD:B311
    return roll, reset_token


def b608(cur, log, ref):
    log.info("select %s from the menu" % ref)  # SAFE:B608
    cur.execute("SELECT * FROM t WHERE id = %s" % ref)  # BAD:B608


def b105():
    TOKEN_URL = "https://auth.example.com/token"  # SAFE:B105
    db_password = "Xq9-local-dev-pass"  # BAD:B105
    return TOKEN_URL, db_password


def b106(connect):
    connect(token_url="https://auth.example.com/token")  # SAFE:B106
    connect(password="Xq9-local-dev-pass")  # BAD:B106


def b107_safe(user, token_url="https://auth.example.com/token"):  # SAFE:B107
    return user, token_url


def b107_bad(user, password="Xq9-local-dev-pass"):  # BAD:B107
    return user, password
"""


def line_of(tag: str) -> int:
    return next(i for i, line in enumerate(CONFIRM_CODE.splitlines(), 1) if f"# {tag}" in line)


@pytest.fixture(scope="module")
def confirm(tmp_path_factory):
    root = write(tmp_path_factory.mktemp("confirm"), {"m.py": CONFIRM_CODE})
    raws = found("STATIC", context(root, architecture={}))
    return raws, aggregator.normalise({"STATIC": list(raws.values())}, {})


def test_bandit_reports_every_safe_and_unsafe_line(tmp_path):
    """The fixture exercises each confirm-only code: Bandit itself reports both lines, so a
    missing safe-line finding is CodeAudit's decision, not Bandit staying silent."""
    from app.persistence.static_tools.runner import run_module

    write(tmp_path, {"m.py": CONFIRM_CODE})
    out = json.loads(run_module("bandit", ["-f", "json", "-q", "m.py"], tmp_path))
    seen = {(r["test_id"], r["line_number"]) for r in out["results"]}
    for code in CONFIRM_ONLY:
        assert (code, line_of(f"BAD:{code}")) in seen, code
        assert (code, line_of(f"SAFE:{code}")) in seen, code


@pytest.mark.parametrize("code", sorted(CONFIRM_ONLY))
def test_confirm_only_unsafe_form_gives_one_finding_with_bandit_as_a_source(confirm, code):
    raws, normalised = confirm
    rule, line = CONFIRM_ONLY[code], line_of(f"BAD:{code}")
    on_line = [n for n in normalised if n.line_start == line and n.rule_id.startswith("CA-SEC")]
    assert [n.rule_id for n in on_line] == [rule]  # one finding, however many tools agree
    finding = on_line[0]
    assert finding.severity == RULES_BY_ID[rule].severity
    assert (finding.file_path, finding.line_start, finding.line_end) == ("m.py", line, line)
    sources = finding.evidence["sources"]
    assert sources[0] == "ast" and f"bandit:{code}" in sources
    assert len(sources) == len(set(sources))
    snippet = finding.evidence["snippet"]
    assert snippet["start_line"] <= line < snippet["start_line"] + len(snippet["code"].split("\n"))
    assert raws[(rule, "m.py", line)].message == finding.message


@pytest.mark.parametrize("code", sorted(CONFIRM_ONLY))
def test_confirm_only_safe_form_gives_no_finding(confirm, code):
    raws, _ = confirm
    line = line_of(f"SAFE:{code}")
    assert not [k for k in raws if k[2] == line], code


def test_confirm_only_code_never_creates_a_finding_alone(tmp_path, monkeypatch):
    """Bandit output alone, with no CodeAudit finding on that line, is dropped."""
    write(tmp_path, {"m.py": "x = 1\n"})
    results = [
        {
            "test_id": code,
            "filename": "m.py",
            "line_number": 1,
            "line_range": [1],
            "issue_text": f"bandit says {code}",
        }
        for code in sorted(CONFIRM_ONLY)
    ]

    def fake(module, args, cwd, ok_codes=(0, 1), timeout=None, **_):
        if module == "bandit":
            return json.dumps({"errors": [], "results": results})
        return CLEAN_TOOL_OUTPUT[module]

    monkeypatch.setattr(static, "run_module", fake)
    assert static.StaticAnalyser().run(context(tmp_path, architecture={})).findings == []


def test_independent_code_creates_a_finding_alone(tmp_path, monkeypatch):
    write(tmp_path, {"m.py": "x = 1\n"})

    def fake(module, args, cwd, ok_codes=(0, 1), timeout=None, **_):
        if module == "bandit":
            result = {
                "test_id": "B301",
                "filename": "m.py",
                "line_number": 1,
                "line_range": [1],
                "issue_text": "Pickle can be unsafe.",
            }
            return json.dumps({"errors": [], "results": [result]})
        return CLEAN_TOOL_OUTPUT[module]

    monkeypatch.setattr(static, "run_module", fake)
    (finding,) = static.StaticAnalyser().run(context(tmp_path, architecture={})).findings
    assert (finding.rule_id, finding.line_start) == ("CA-SEC-005", 1)
    assert finding.evidence["sources"] == ["bandit:B301"]


def test_tool_names_in_sources_are_never_redacted(confirm, tmp_path):
    # "secret" is a literal on a secret line; it must not turn "detect-secrets" into
    # "detect-***s" in the sources list.
    write(tmp_path, {"m.py": 'secret = "secret"\nkey = "Xq9-local-dev-pass"\n'})
    raws = found("STATIC", context(tmp_path, architecture={}))
    sources = {s for f in raws.values() for s in f.evidence["sources"]}
    assert "detect-secrets" in sources
    assert not [s for s in sources if "***" in s]


# Version control ----------------------------------------------------------------------------


def test_bandit_is_pinned_and_matches_the_recorded_bo3_evaluation():
    """A Bandit upgrade changes the installed version, so this fails until the tier-2 tests
    pass on it and BO-3 is run again and its results (pipeline/results) are committed."""
    project = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))
    pins = [d for d in project["project"]["dependencies"] if d.startswith("bandit")]
    assert len(pins) == 1 and pins[0].startswith("bandit==")
    pinned = pins[0].removeprefix("bandit==")
    assert tool_versions(("bandit",)) == {"bandit": pinned}
    for split in ("development", "heldout", "heldout_v2"):
        results = json.loads(
            (BACKEND / "pipeline" / "results" / f"static_{split}.json").read_text(encoding="utf-8")
        )
        assert results["versions"]["tools"]["bandit"] == pinned, split
