"""evidence["sources"] lists each detection mechanism once (Phase 10 review).

Module 8 keeps one finding per rule per line. A second occurrence of the same rule on that
line, or a second report from the same tool, used to append the source name again, so
`eval(a) + eval(b)` gave ["ast", "ast", "bandit:B307", "bandit:B307"]. Sources name
detectors, not occurrences, so each is now listed once in first-seen order. Line numbers,
snippets, anchors and fingerprints are unchanged.
"""

import textwrap

import pytest

from app.business.services.analysis import aggregator
from app.business.services.analysis.analysers.static import _add_source
from tests.unit.test_analysers import context, found, write

CODE = """\
import hashlib
import pickle


def single(a):
    return eval(a)


def double(a, b):
    return eval(a) + eval(b)


def loads(blob, other):
    return pickle.loads(blob), pickle.loads(other)


def get(cur, a, flag):
    if flag:
        q = f"SELECT * FROM t WHERE a = {a}"
    else:
        q = f"SELECT * FROM u WHERE a = {a}"
    cur.execute(q)


DB_PASSWORD = "Xq7pL2vN9rT4wZ"
"""


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    root = write(tmp_path_factory.mktemp("sources"), {"m.py": textwrap.dedent(CODE)})
    return {
        (r, line): f for (r, _, line), f in found("STATIC", context(root, architecture={})).items()
    }


def test_a_single_occurrence_keeps_its_evidence(result):
    f = result[("CA-SEC-001", 6)]
    assert f.evidence["sources"] == ["ast", "bandit:B307"]
    assert (f.line_start, f.line_end) == (6, 6)
    assert f.evidence["snippet"]["start_line"] == 4
    assert f.anchor == "single|return eval(a)|"


def test_two_occurrences_on_one_line_give_one_finding_listing_each_source_once(result):
    on_line = [k for k in result if k == ("CA-SEC-001", 10)]
    assert on_line == [("CA-SEC-001", 10)]
    f = result[("CA-SEC-001", 10)]
    assert f.evidence["sources"] == ["ast", "bandit:B307"]
    assert (f.line_start, f.line_end) == (10, 10)
    assert f.anchor == "double|return eval(a) + eval(b)|"


def test_repeated_reports_from_the_same_tool_are_listed_once(result):
    assert result[("CA-SEC-005", 14)].evidence["sources"] == ["ast", "bandit:B301"]


def test_bandit_b608_on_two_flow_lines_is_listed_once(result):
    f = result[("CA-SEC-002", 22)]
    assert f.evidence["flow"]["lines"] == [19, 21]
    assert f.evidence["sources"] == ["ast", "bandit:B608"]


def test_distinct_sources_are_all_kept_in_first_seen_order(result):
    assert result[("CA-SEC-004", 25)].evidence["sources"] == [
        "ast",
        "bandit:B105",
        "detect-secrets",
    ]


def test_fingerprints_do_not_depend_on_the_source_list(result):
    findings = list(result.values())
    normalised = {
        n.rule_id + str(n.line_start): n for n in aggregator.normalise({"STATIC": findings}, {})
    }
    for (rule, line), f in result.items():
        n = normalised[rule + str(line)]
        assert n.fingerprint == aggregator.fingerprint(rule, "m.py", f.anchor, 0)
        assert n.evidence["sources"] == f.evidence["sources"]


def test_add_source_keeps_order_and_adds_each_name_once():
    evidence: dict = {}
    for source in ["ast", "bandit:B307", "ast", "bandit:B307", "detect-secrets", "ast"]:
        _add_source(evidence, source)
    assert evidence["sources"] == ["ast", "bandit:B307", "detect-secrets"]
