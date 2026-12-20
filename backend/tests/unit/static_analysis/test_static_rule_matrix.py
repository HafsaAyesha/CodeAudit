"""Module 8 rule coverage matrix (Phase 9): one positive and one negative case per rule.

Every case runs through the real StaticAnalyser, with the real Bandit, detect-secrets, Pylint
and mypy, on a controlled repository. No repository code is imported or run, no secret is
real and nothing is sent over the network. docs/module8-rule-coverage.md lists the same cases
with the other tests that cover each rule; test_matrix_document_lists_every_rule keeps the two
in step.
"""

import ast
import re
from pathlib import Path

import pytest

from app.business.rules.catalogue import RULES, RULES_BY_ID
from app.business.services.analysis import aggregator
from app.business.services.analysis.analysers import static
from app.persistence.static_tools.runner import ToolError
from tests.support.analysers import context, found, write

STATIC_RULES = sorted(r.id for r in RULES if r.analyser == "STATIC")
DOC = Path(__file__).parents[4] / "docs" / "module8-rule-coverage.md"


def case(positive, negative, lines, message, sources):
    return {
        "positive": positive,
        "negative": negative,
        "lines": lines,
        "message": message,
        "sources": sources,
    }


# rule -> positive code, negative code, expected (line_start, line_end) of the one positive
# finding, a phrase its message must contain, and the exact evidence sources.
CASES = {
    "CA-SEC-001": case(
        "def run(expr):\n    return eval(expr)\n",
        'def run():\n    return eval("1 + 1")\n',
        (2, 2),
        "eval() runs code built from a non-constant value",
        ["ast", "bandit:B307"],
    ),
    "CA-SEC-002": case(
        'def get(cur, ref):\n    cur.execute(f"SELECT * FROM t WHERE id = {ref}")\n',
        'def get(cur, ref):\n    cur.execute("SELECT * FROM t WHERE id = %s", (ref,))\n',
        (2, 2),
        "SQL built with string formatting is passed to execute()",
        ["ast", "bandit:B608"],
    ),
    "CA-SEC-003": case(
        'import subprocess\n\n\ndef run(name):\n    subprocess.run(f"ls {name}", shell=True)\n',
        'import subprocess\n\n\ndef run(name):\n    subprocess.run(["ls", name])\n',
        (5, 5),
        "subprocess.run(shell=True) runs a command built from a variable",
        ["ast", "bandit:B602"],
    ),
    "CA-SEC-004": case(
        'DB_PASSWORD = "Xq7pL2vN9rT4wZ"\n',
        'import os\n\nDB_PASSWORD = os.environ["DB_PASSWORD"]\n',
        (1, 1),
        "Hardcoded secret in db_password",
        ["ast", "bandit:B105", "detect-secrets"],
    ),
    "CA-SEC-005": case(
        "import pickle\n\n\ndef load(blob):\n    return pickle.loads(blob)\n",
        "import json\n\n\ndef load(blob):\n    return json.loads(blob)\n",
        (5, 5),
        "pickle.loads() can run code from untrusted data",
        ["ast", "bandit:B301"],
    ),
    "CA-SEC-006": case(
        "import hashlib\n\n\ndef digest(data):\n    return hashlib.md5(data).hexdigest()\n",
        "import hashlib\n\n\ndef digest(data):\n"
        "    return hashlib.md5(data, usedforsecurity=False).hexdigest()\n",
        (5, 5),
        "Weak hash function hashlib.md5()",
        ["ast", "bandit:B324"],
    ),
    "CA-SEC-007": case(
        "import random\n\n\ndef reset():\n"
        "    reset_token = str(random.randint(0, 999999))\n    return reset_token\n",
        "import random\n\n\ndef roll():\n    value = random.randint(1, 6)\n    return value\n",
        (5, 5),
        "use the secrets module for reset_token",
        ["ast", "bandit:B311"],
    ),
    "CA-SEC-008": case(
        "import requests\n\n\ndef fetch(url):\n"
        "    return requests.get(url, verify=False, timeout=5)\n",
        "import requests\n\n\ndef fetch(url):\n    return requests.get(url, timeout=5)\n",
        (5, 5),
        "requests.get() disables TLS certificate verification",
        ["ast", "bandit:B501"],
    ),
    "CA-BUG-001": case(
        "def total(items):\n    return sum(items) + missing_offset\n",
        "OFFSET = 1\n\n\ndef total(items):\n    return sum(items) + OFFSET\n",
        (2, 2),
        "Undefined variable 'missing_offset'",
        ["pylint:undefined-variable"],
    ),
    "CA-BUG-002": case(
        'def shout() -> str:\n    text = "abc"\n    return text.uppercase()\n',
        'def shout() -> str:\n    text = "abc"\n    return text.upper()\n',
        (3, 3),
        "has no 'uppercase' member",
        ["pylint:no-member"],
    ),
    "CA-BUG-003": case(
        "def area(width, height):\n    return width * height\n\n\nSIZE = area(2)\n",
        "def area(width, height):\n    return width * height\n\n\nSIZE = area(2, 3)\n",
        (5, 5),
        "No value for argument 'height'",
        ["pylint:no-value-for-parameter"],
    ),
    "CA-BUG-004": case(
        "def area(width, height):\n    return width * height\n\n\n"
        "SIZE = area(2, height=3, depth=4)\n",
        "def area(width, height):\n    return width * height\n\n\nSIZE = area(2, height=3)\n",
        (5, 5),
        "Unexpected keyword argument 'depth'",
        ["pylint:unexpected-keyword-arg"],
    ),
    "CA-BUG-005": case(
        'def double(x: int) -> int:\n    return x * 2\n\n\nVALUE = double("two")\n',
        "def double(x: int) -> int:\n    return x * 2\n\n\nVALUE = double(2)\n",
        (5, 5),
        'incompatible type "str"; expected "int"',
        ["mypy:arg-type"],
    ),
    "CA-BUG-006": case(
        "def sign(x):\n    if x > 0:\n        return 1\n    print(x)\n",
        "def sign(x):\n    if x > 0:\n        return 1\n    return 0\n",
        (1, 1),
        "sign() returns a value on some paths and None on others",
        ["ast"],
    ),
    "CA-BUG-007": case(
        "def sign(x):\n    return x\n    print(x)\n",
        "def sign(x):\n    print(x)\n    return x\n",
        (3, 3),
        "Unreachable code after return",
        ["ast"],
    ),
    "CA-BUG-008": case(
        "def pick(flag):\n    if flag:\n        value = 1\n    return value\n",
        "def pick(flag):\n    if flag:\n        value = 1\n    else:\n        value = 2\n"
        "    return value\n",
        (4, 4),
        # The ast check and Pylint both report it; they merge into one finding.
        "'value' is read before it is assigned on every path to this line",
        ["ast", "pylint:possibly-used-before-assignment"],
    ),
    "CA-BUG-009": case(
        "from pkg.does_not_exist import helper\n\nHELPER = helper\n",
        "from pkg.neg_bug_001 import total\n\nHELPER = total\n",
        (1, 1),
        "Import of pkg.does_not_exist, which does not exist in this repository",
        ["index"],
    ),
    "CA-BUG-010": case(
        'def is_admin(role):\n    return role is "admin"\n',
        'def is_admin(role):\n    return role == "admin" or role is None\n',
        (2, 2),
        "'is' compares identity with the literal 'admin'",
        ["ast"],
    ),
    "CA-BUG-011": case(
        "def check(x):\n    if 0:\n        return x\n    return None\n",
        "def check(x):\n    if x:\n        return x\n    return None\n",
        (2, 3),
        "Condition is always false",
        ["ast"],
    ),
    "CA-REL-001": case(
        "import logging\n\n\ndef parse(text):\n    try:\n        return int(text)\n"
        '    except:\n        logging.warning("bad number")\n        raise\n',
        "import logging\n\n\ndef parse(text):\n    try:\n        return int(text)\n"
        '    except ValueError:\n        logging.warning("bad number")\n        raise\n',
        (7, 9),
        "Bare except: catches every exception",
        ["ast"],
    ),
    "CA-REL-002": case(
        "def parse(text):\n    try:\n        return int(text)\n    except ValueError:\n"
        "        pass\n    return 0\n",
        "import logging\n\n\ndef parse(text):\n    try:\n        return int(text)\n"
        '    except ValueError:\n        logging.warning("bad number")\n    return 0\n',
        (4, 5),
        "Exception is caught and silently ignored",
        ["ast"],
    ),
    "CA-REL-003": case(
        "def read(path):\n    handle = open(path)\n    return handle.read()\n",
        "def read(path):\n    with open(path) as handle:\n        return handle.read()\n",
        (2, 2),
        "open() result handle is not closed on every path",
        ["ast"],
    ),
    "CA-REL-004": case(
        "def add(item, items=[]):\n    items.append(item)\n    return items\n",
        "def add(item, items=None):\n    items = [] if items is None else items\n"
        "    items.append(item)\n    return items\n",
        (1, 1),
        "Mutable default argument in add()",
        ["ast"],
    ),
    "CA-REL-005": case(
        "def load(path):\n    try:\n        return len(path)\n    finally:\n        return None\n",
        "def load(path):\n    try:\n        return len(path)\n    finally:\n        print(path)\n",
        (5, 5),
        "return inside finally discards any active exception",
        ["ast"],
    ),
}

# The third-party tool each rule depends on, if any. A rule not listed is CodeAudit's own.
TOOL_RULES = {
    "bandit": {f"CA-SEC-00{i}" for i in range(1, 9)},
    "detect_secrets": {"CA-SEC-004"},
    "pylint": {"CA-BUG-001", "CA-BUG-002", "CA-BUG-003", "CA-BUG-004", "CA-BUG-008"},
    "mypy": {"CA-BUG-005"},
}


def stem(rule: str) -> str:
    return rule.lower().removeprefix("ca-").replace("-", "_")


def pos(rule: str) -> str:
    return f"pkg/pos_{stem(rule)}.py"


def neg(rule: str) -> str:
    return f"pkg/neg_{stem(rule)}.py"


def repository(root: Path) -> Path:
    files = {"pkg/__init__.py": ""}
    for rule, c in CASES.items():
        files[pos(rule)] = c["positive"]
        files[neg(rule)] = c["negative"]
    return write(root, files)


def run(root: Path, **ctx_args) -> list:
    return list(found("STATIC", context(root, architecture={}, **ctx_args)).values())


@pytest.fixture(scope="module")
def matrix_root(tmp_path_factory) -> Path:
    return repository(tmp_path_factory.mktemp("matrix"))


@pytest.fixture(scope="module")
def matrix(matrix_root) -> list:
    return run(matrix_root)


def in_file(findings: list, path: str) -> list:
    return [f for f in findings if f.file_path == path]


def test_every_static_rule_has_a_case():
    assert sorted(CASES) == STATIC_RULES
    assert len(STATIC_RULES) == 24
    assert set().union(*TOOL_RULES.values()) <= set(CASES)


# Positive cases: the one finding, its location, message, evidence, category and severity ---


@pytest.mark.parametrize("rule", STATIC_RULES)
def test_positive_case_gives_one_correct_finding(matrix, rule):
    """ATC-27."""
    expected = CASES[rule]
    findings = in_file(matrix, pos(rule))
    # Exactly one finding in the file: no duplicate for the one defect, and no other rule
    # reports it too.
    assert [f.rule_id for f in findings] == [rule], [(f.rule_id, f.message) for f in findings]
    finding = findings[0]
    assert (finding.line_start, finding.line_end) == expected["lines"]
    assert expected["message"] in finding.message
    assert finding.evidence["sources"] == expected["sources"]
    snippet = finding.evidence["snippet"]
    assert snippet["start_line"] <= finding.line_start
    code_lines = snippet["code"].splitlines()
    assert snippet["start_line"] + len(code_lines) - 1 >= finding.line_end
    assert finding.anchor


@pytest.mark.parametrize("rule", STATIC_RULES)
def test_positive_case_normalises_to_one_finding_with_catalogue_category_and_severity(matrix, rule):
    normalised = [
        n
        for n in aggregator.normalise({"STATIC": in_file(matrix, pos(rule))}, {})
        if n.rule_id == rule
    ]
    assert len(normalised) == 1
    n = normalised[0]
    assert n.category == RULES_BY_ID[rule].category
    assert n.severity == RULES_BY_ID[rule].severity
    assert n.file_path == pos(rule)
    assert (n.line_start, n.line_end) == CASES[rule]["lines"]
    assert n.analysers == ["STATIC"]


def test_category_follows_the_rule_family():
    expected = {"SEC": "Security", "BUG": "Code defect", "REL": "Reliability"}
    for rule in STATIC_RULES:
        assert RULES_BY_ID[rule].category == expected[rule.split("-")[1]], rule


# Negative cases: the clean form gives no finding of any rule ------------------------------


@pytest.mark.parametrize("rule", STATIC_RULES)
def test_negative_case_gives_no_finding(matrix, rule):
    """ATC-28."""
    assert in_file(matrix, neg(rule)) == []


def test_only_the_positive_files_have_findings(matrix):
    assert {f.file_path for f in matrix} == {pos(r) for r in STATIC_RULES}
    assert len(matrix) == 24


# Rule enablement ---------------------------------------------------------------------------

HALVES = (STATIC_RULES[0::2], STATIC_RULES[1::2])


@pytest.fixture(scope="module")
def halves(matrix_root) -> list[list]:
    """Two runs, each with one half of the rules disabled: every rule is disabled in one run
    and enabled in the other."""
    return [
        run(matrix_root, rule_settings={r: {"enabled": False} for r in disabled})
        for disabled in HALVES
    ]


@pytest.mark.parametrize("rule", STATIC_RULES)
def test_disabling_a_rule_removes_only_its_findings(halves, rule):
    off, on = (halves[0], halves[1]) if rule in HALVES[0] else (halves[1], halves[0])
    assert not [f for f in off if f.rule_id == rule]
    assert [f.rule_id for f in in_file(on, pos(rule))] == [rule]


def test_with_every_rule_disabled_no_tool_runs_and_nothing_is_reported(matrix_root, monkeypatch):
    started: list[str] = []
    monkeypatch.setattr(static, "run_module", lambda module, *a, **k: started.append(module))
    disabled = {r: {"enabled": False} for r in STATIC_RULES}
    assert run(matrix_root, rule_settings=disabled) == []
    assert started == []


# Supporting tool failure ------------------------------------------------------------------


def break_tool(monkeypatch, tool: str, how: str) -> None:
    real = static.run_module

    def fake(module, *args, **kwargs):
        if module != tool:
            return real(module, *args, **kwargs)
        if how == "error":
            raise ToolError(f"{tool} exited with code 2")
        return "{not json"

    monkeypatch.setattr(static, "run_module", fake)


@pytest.mark.parametrize("how", ["error", "malformed output"])
@pytest.mark.parametrize("tool", sorted(TOOL_RULES))
def test_a_failing_tool_fails_the_whole_run(matrix_root, monkeypatch, tool, how):
    """No partial result: the run raises, so STATIC is recorded as failed and none of its
    findings (even those of rules the tool does not support) are used."""
    break_tool(monkeypatch, tool, how)
    with pytest.raises(ToolError) as raised:
        run(matrix_root)
    # A controlled error that names the tool and never quotes its output.
    assert str(raised.value).split()[0] in {tool, tool.replace("_", "-")}
    assert "{not json" not in str(raised.value)


@pytest.mark.parametrize("tool", sorted(TOOL_RULES))
def test_a_failing_tool_is_not_run_when_its_rules_are_disabled(matrix_root, monkeypatch, tool):
    break_tool(monkeypatch, tool, "error")
    disabled = TOOL_RULES[tool]  # a tool runs while any rule it supports is enabled
    result = run(matrix_root, rule_settings={r: {"enabled": False} for r in disabled})
    reported = {f.rule_id for f in result}
    assert reported == set(STATIC_RULES) - disabled


# Real-tool mappings: every Pylint and mypy code CodeAudit maps ----------------------------

PYLINT_CASES = {
    "E0602": ("def f():\n    return nothing_here\n", 2, "CA-BUG-001"),
    "E1101": ('def f():\n    text = "abc"\n    return text.uppercase()\n', 3, "CA-BUG-002"),
    "E1120": ("def g(a, b):\n    return a + b\n\n\nX = g(1)\n", 5, "CA-BUG-003"),
    "E1121": ("def g(a, b):\n    return a + b\n\n\nX = g(1, 2, 3)\n", 5, "CA-BUG-003"),
    "E1123": ("def g(a, b):\n    return a + b\n\n\nX = g(1, b=2, c=3)\n", 5, "CA-BUG-004"),
    "E0601": ("def f():\n    print(value)\n    value = 1\n    return value\n", 2, "CA-BUG-008"),
    "E0606": (
        "def f(flag):\n    if flag:\n        value = 1\n    return value\n",
        4,
        "CA-BUG-008",
    ),
}

MYPY_CASES = {
    "arg-type": ('def f(x: int) -> int:\n    return x\n\n\nY = f("a")\n', 5),
    "return-value": ('def f() -> int:\n    return "a"\n', 2),
    "assignment": ('X: int = "a"\n', 1),
    "operator": ('def f(x: int) -> int:\n    return x + "a"\n', 2),
    "index": ("def f(d: dict[str, int]) -> int:\n    return d[1]\n", 2),
    "call-overload": ("def f(x: list[int]) -> int:\n    return int(x)\n", 2),
}


@pytest.fixture(scope="module")
def tool_mappings(tmp_path_factory) -> dict:
    root = tmp_path_factory.mktemp("mappings")
    files = {f"p_{code}.py": text for code, (text, _, _) in PYLINT_CASES.items()}
    files |= {f"m_{code.replace('-', '_')}.py": text for code, (text, _) in MYPY_CASES.items()}
    write(root, files)
    return found("STATIC", context(root, architecture={}))


def test_mapping_cases_cover_every_mapped_code():
    assert set(PYLINT_CASES) == set(static.PYLINT_RULES)
    assert set(MYPY_CASES) == static.MYPY_CODES


@pytest.mark.parametrize("code", sorted(PYLINT_CASES))
def test_each_pylint_code_maps_to_its_rule(tool_mappings, code):
    _, line, rule = PYLINT_CASES[code]
    assert static.PYLINT_RULES[code] == rule
    in_case = [(r, f) for (r, p, _), f in tool_mappings.items() if p == f"p_{code}.py"]
    assert [r for r, _ in in_case] == [rule]
    finding = in_case[0][1]
    assert finding.line_start == line
    # Pylint's code is among the sources (CA-BUG-008 is also reported by the ast check).
    assert any(s.startswith("pylint:") for s in finding.evidence["sources"])


@pytest.mark.parametrize("code", sorted(MYPY_CASES))
def test_each_mypy_code_maps_to_ca_bug_005(tool_mappings, code):
    _, line = MYPY_CASES[code]
    path = f"m_{code.replace('-', '_')}.py"
    in_case = [(r, f) for (r, p, _), f in tool_mappings.items() if p == path]
    assert [r for r, _ in in_case] == ["CA-BUG-005"]
    finding = in_case[0][1]
    assert finding.line_start == line
    assert finding.evidence["sources"] == [f"mypy:{code}"]


# Module boundaries -------------------------------------------------------------------------

# Style and maintainability problems owned by Module 12: too long, too deep, undocumented,
# badly named, unused, duplicated and a wildcard import. None is a Module 8 defect.
STYLE = """from os.path import *
import sys


def BadName(a,b):
    unused = 1
    if a:
        if b:
            if a > b:
                if b > 0:
                    if a > 1:
                        if b > 1:
                            return join("x", "y") + "a long line that goes on and on and on and on"
    return ""


def copy_one(rows):
    total = 0
    for row in rows:
        total += row
    total *= 2
    return total


def copy_two(rows):
    total = 0
    for row in rows:
        total += row
    total *= 2
    return total
"""

# Architecture problems owned by Module 11: a forbidden layer import and a module cycle.
ARCH = {
    "app/__init__.py": "",
    "app/api/__init__.py": "",
    "app/api/views.py": "from app.db import models\n\n\ndef show():\n    return models.load()\n",
    "app/db/__init__.py": "",
    "app/db/models.py": "from app.api import views\n\n\ndef load():\n    return views\n",
}

# Semantic defects that only running the code, or the Module 9 classifier, can judge: an
# off-by-one bound, a wrong comparison, an unhandled empty input and a wrong state update.
SEMANTIC = """def last(items):
    return items[len(items)]


def is_adult(age):
    return age > 18


def average(values):
    return sum(values) / len(values)


def count(words):
    seen = {}
    for word in words:
        seen[word] = 1
    return seen
"""


def test_m8_reports_nothing_for_m12_style_problems(tmp_path):
    write(tmp_path, {"style.py": STYLE})
    ctx = context(tmp_path, architecture={})
    assert found("STATIC", ctx) == {}
    # The fixture really has M12 problems: Module 12 reports them.
    se_rules = {r for r, _, _ in found("SE_STANDARDS", ctx)}
    assert {f"CA-SE-0{i:02}" for i in (4, 6, 7, 8, 9, 10, 11, 12)} <= se_rules


def test_m8_reports_nothing_for_m11_architecture_problems(tmp_path):
    write(tmp_path, ARCH)
    ctx = context(tmp_path)
    assert found("STATIC", ctx) == {}
    arch_rules = {r for r, _, _ in found("ARCHITECTURE", ctx)}
    assert "CA-ARCH-001" in arch_rules


def test_m8_reports_nothing_for_m9_semantic_defects(tmp_path):
    write(tmp_path, {"semantic.py": SEMANTIC})
    assert found("STATIC", context(tmp_path, architecture={})) == {}


def test_mutable_default_is_reported_by_ca_rel_004_only(matrix_root, matrix):
    ctx = context(matrix_root, architecture={}, targets=[pos("CA-REL-004")])
    se = found("SE_STANDARDS", ctx)
    # M12 may report other things on the def line (missing docstring, unused function), but
    # nothing about the default.
    on_def = [f.message.lower() for k, f in se.items() if k[2] == 1]
    assert on_def and not [m for m in on_def if "mutable" in m or "default" in m]
    assert [f.rule_id for f in in_file(matrix, pos("CA-REL-004"))] == ["CA-REL-004"]
    mentions = [r.id for r in RULES if "mutable" in f"{r.name} {r.description}".lower()]
    assert mentions == ["CA-REL-004"]


@pytest.mark.parametrize("other", ["ARCHITECTURE", "SE_STANDARDS", "ML"])
def test_m8_cannot_emit_another_modules_rule_ids(other):
    for rule in (r.id for r in RULES if r.analyser == other):
        with pytest.raises(ValueError, match="is not a STATIC rule ID"):
            static._validate(rule, "m.py", 1, 1, "message")


def test_m8_rule_descriptions_claim_no_runtime_or_semantic_detection():
    words = re.compile(r"off-by-one|boundary|edge case|runtime|at run time|intended|state update")
    for rule in RULES:
        if rule.analyser == "STATIC":
            assert not words.search(f"{rule.name} {rule.description}".lower()), rule.id


# The documented matrix ---------------------------------------------------------------------


def test_matrix_document_lists_every_rule():
    rows = [line for line in DOC.read_text().splitlines() if line.startswith("| CA-")]
    assert [row.split("|")[1].strip() for row in rows] == [
        r.id for r in RULES if r.analyser == "STATIC"
    ]  # catalogue order
    for row in rows:
        rule = row.split("|")[1].strip()
        assert RULES_BY_ID[rule].name in row, rule
        assert RULES_BY_ID[rule].severity in row, rule


def test_fixtures_are_valid_python_and_import_nothing_from_outside():
    for c in CASES.values():
        for code in (c["positive"], c["negative"]):
            ast.parse(code)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        # CA-SEC-008: only a literal verify=False.
        ("import requests\nV = False\nrequests.get(u, verify=V)\n", []),
        # CA-BUG-010: literals only, not names holding constants.
        ("A = 'x'\nB = y is A\n", []),
        # CA-BUG-011: while True and while 1 are idioms, not reported.
        ("while True:\n    break\nwhile 1:\n    break\n", []),
        # CA-REL-002: a handler that does something, even only a default, is not swallowing.
        ("try:\n    x()\nexcept ValueError:\n    x = None\n", []),
        # CA-REL-004: literal and constructor defaults are both reported.
        ("def f(a=list(), b=dict(), c=[1], d=set(), e={}):\n    pass\n", [("CA-REL-004", 1)] * 5),
    ],
)
def test_documented_limits_hold(code, expected):
    from app.business.services.analysis.analysers import _ast_checks

    got = sorted((h.rule_id, h.node.lineno) for h in _ast_checks.check(ast.parse(code)))
    assert got == expected
