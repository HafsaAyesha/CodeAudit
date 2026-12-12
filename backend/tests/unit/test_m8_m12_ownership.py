"""Bare except belongs to Module 8 (CA-REL-001), not to Module 12's PEP 8 rule (Phase 10 review).

Module 12 skips only pycodestyle E722. Its other PEP 8 codes, and Module 8's other
exception-handling rules, are unaffected.
"""

import textwrap

import pytest

from app.business.services.analysis.analysers import se_standards
from app.persistence.static_tools import libraries
from tests.unit.test_analysers import context, found, write

CODE = textwrap.dedent(
    '''\
    """Parsing helpers."""
    import logging


    def parse(text):
        """Parse a number."""
        try:
            return int(text)
        except:
            logging.warning("bad")
            raise


    def quiet(text):
        """Parse quietly."""
        try:
            return int(text)
        except ValueError:
            pass
        return 0


    def tolerant(text):
        """Parse tolerantly."""
        try:
            return int(text)
        except Exception:
            pass
        limit=10
        return limit
    '''
)


@pytest.fixture(scope="module")
def scanned(tmp_path_factory):
    root = write(tmp_path_factory.mktemp("own"), {"m.py": CODE})
    ctx = context(root, architecture={})
    return found("STATIC", ctx), found("SE_STANDARDS", ctx)


def test_pycodestyle_itself_still_reports_e722_on_this_code():
    # So the checks below show Module 12 skipping it, not pycodestyle missing it.
    hits = libraries.style_issues("m.py", CODE, se_standards.MAX_LINE_LENGTH)
    assert [line for line, _ in hits["E722"]] == [9]
    assert "E225" in hits


def test_only_e722_is_owned_elsewhere():
    assert {"E722"} == se_standards.STYLE_CODES_OWNED_ELSEWHERE


def test_one_bare_except_gives_exactly_one_finding(scanned):
    static, se = scanned
    on_line = [r for (r, _, line) in [*static, *se] if line == 9]
    assert on_line == ["CA-REL-001"]


def test_module12_keeps_its_other_style_codes(scanned):
    _, se = scanned
    codes = {f.evidence["code"] for (r, _, _), f in se.items() if r == "CA-SE-011"}
    assert "E225" in codes and "E722" not in codes


def test_other_exception_handling_findings_are_not_suppressed(scanned):
    static, _ = scanned
    rules = sorted((r, line) for (r, _, line) in static)
    # The swallowed ValueError and the swallowed Exception are still CA-REL-002.
    assert ("CA-REL-002", 18) in rules and ("CA-REL-002", 27) in rules
    assert [r for r in rules if r[0] == "CA-REL-001"] == [("CA-REL-001", 9)]
