"""Module 8 detection logic: the review's edge cases for each corrected gap.

Most tests run only the ast checks (fast and independent of tool versions). Tests that need
Bandit, Pylint or detect-secrets run the whole StaticAnalyser on a temporary repository.
"""

import ast
import textwrap
import time

import pytest

from app.business.services.analysis.analysers import _ast_checks, static
from app.business.services.analysis.analysers._flow import reaching_values
from app.persistence.static_tools.runner import TOOL_TIMEOUT_SECONDS, ToolError
from tests.unit.test_analysers import CLEAN_TOOL_OUTPUT, context, found, write


def hits(code: str) -> dict[tuple[str, int], _ast_checks.Hit]:
    tree = ast.parse(textwrap.dedent(code))
    return {(h.rule_id, h.node.lineno): h for h in _ast_checks.check(tree)}


def rules(code: str, rule: str) -> set[int]:
    return {line for r, line in hits(code) if r == rule}


def analyse(tmp_path, code: str, **ctx_args):
    write(tmp_path, {"m.py": textwrap.dedent(code)})
    return {
        (r, line): f
        for (r, _, line), f in found(
            "STATIC", context(tmp_path, architecture={}, **ctx_args)
        ).items()
    }


# GAP 1: reaching values respect scope, order and branches ---------------------------------


def test_sql_built_in_a_variable_is_reported_on_the_execute_line():
    found_hits = hits(
        """
        def get(cur, ref):
            q = f"SELECT * FROM orders WHERE ref = {ref}"
            cur.execute(q)
        """
    )
    hit = found_hits[("CA-SEC-002", 4)]
    assert hit.detail == {"flow": {"name": "q", "line": 3, "lines": [3]}}
    assert "in q (line 3)" in hit.message


def test_reassignment_replaces_the_earlier_value():
    code = """
    def get(cur, ref):
        q = f"SELECT * FROM t WHERE id = {ref}"
        q = "SELECT 1"
        cur.execute(q)
    """
    assert rules(code, "CA-SEC-002") == set()
    code = """
    def get(cur, ref):
        q = "SELECT 1"
        q = f"SELECT * FROM t WHERE id = {ref}"
        cur.execute(q)
    """
    assert hits(code)[("CA-SEC-002", 5)].detail["flow"]["line"] == 4


def test_a_branch_assignment_that_may_reach_is_reported():
    code = """
    def get(cur, ref, safe):
        if safe:
            q = "SELECT 1"
        else:
            q = f"SELECT * FROM t WHERE id = {ref}"
        cur.execute(q)
    """
    assert hits(code)[("CA-SEC-002", 7)].detail["flow"] == {
        "name": "q",
        "line": 6,
        "lines": [6],
    }


def test_a_branch_that_returns_does_not_reach():
    code = """
    def get(cur, ref, preview):
        q = "SELECT 1"
        if preview:
            q = f"SELECT * FROM t WHERE id = {ref}"
            return q
        cur.execute(q)
    """
    assert rules(code, "CA-SEC-002") == set()


def test_an_assignment_after_the_use_does_not_reach_unless_a_loop_carries_it():
    after = """
    def get(cur, ref):
        q = "SELECT 1"
        cur.execute(q)
        q = f"SELECT * FROM t WHERE id = {ref}"
    """
    assert rules(after, "CA-SEC-002") == set()
    loop = """
    def get(cur, refs):
        q = "SELECT 1"
        for ref in refs:
            cur.execute(q)
            q = f"SELECT * FROM t WHERE id = {ref}"
    """
    assert rules(loop, "CA-SEC-002") == {5}


def test_nested_function_and_class_bodies_are_other_scopes():
    code = """
    def outer(cur, ref):
        q = "SELECT 1"

        def inner():
            q = f"SELECT * FROM t WHERE id = {ref}"
            return q

        class Holder:
            q = f"SELECT * FROM t WHERE id = {ref}"

        cur.execute(q)

    def own(cur, ref):
        def inner():
            q = f"SELECT * FROM t WHERE id = {ref}"
            cur.execute(q)
        return inner
    """
    assert rules(code, "CA-SEC-002") == {17}


def test_augmented_assignment_extends_the_earlier_value():
    code = """
    def get(cur, ref):
        q = "SELECT * FROM t"
        q += f" WHERE id = {ref}"
        cur.execute(q)
    """
    assert hits(code)[("CA-SEC-002", 5)].detail["flow"]["line"] == 4
    constant = """
    import os
    def ls(extra):
        c = "ls"
        c += " -l"
        os.system(c)
        d = "ls "
        d += extra
        os.system(d)
    """
    assert rules(constant, "CA-SEC-003") == {9}


def test_module_level_code_is_its_own_scope():
    code = """
    import os
    TABLE = input()
    q = f"SELECT * FROM {TABLE}"
    cur.execute(q)
    CMD = "ls"
    os.system(CMD)

    def later(cur):
        cur.execute(q)  # a global: not followed into the function (LI-2)
    """
    assert rules(code, "CA-SEC-002") == {5}
    assert rules(code, "CA-SEC-003") == set()


def test_constant_variables_are_not_unsafe_execution():
    code = """
    import os, subprocess
    def run(user_code, cmd):
        expr = "1 + 1"
        eval(expr)
        eval(user_code)
        c = "ls -l"
        os.system(c)
        subprocess.run(c, shell=True)
        os.system(cmd)
        subprocess.getoutput(cmd)
        subprocess.getoutput("uptime")
    """
    assert rules(code, "CA-SEC-001") == {6}
    assert rules(code, "CA-SEC-003") == {10, 11}


def test_exception_handlers_see_every_value_from_the_try_body():
    code = """
    def get(cur, ref):
        q = "SELECT 1"
        try:
            q = f"SELECT * FROM t WHERE id = {ref}"
            check(q)
            q = "SELECT 2"
        except ValueError:
            cur.execute(q)
    """
    assert rules(code, "CA-SEC-002") == {9}


def test_reaching_values_reports_outside_for_parameters():
    tree = ast.parse("def f(cmd):\n    run(cmd)\n")
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    use = next(n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "cmd")
    (only,) = reaching_values(use, parents)
    assert only.value is None and only.line is None


# GAP 3: a resource counts as released only on every path ---------------------------------


@pytest.mark.parametrize(
    "body",
    [
        # The review's example: closed in finally, but only when should_close is true.
        """
        fh = open(path)
        if should_close:
            try:
                pass
            finally:
                fh.close()
        return fh.read()
        """,
        # Closed by hand without finally: an exception in read() leaks it.
        """
        fh = open(path)
        data = fh.read()
        fh.close()
        return data
        """,
        # Something runs between open and the try that would close it.
        """
        fh = open(path)
        header = fh.readline()
        try:
            return fh.read()
        finally:
            fh.close()
        """,
        # The close is in a nested function that may never run.
        """
        fh = open(path)
        def cleanup():
            fh.close()
        try:
            return fh.read()
        finally:
            pass
        """,
        # The finally closes something else, or closes conditionally.
        """
        fh = open(path)
        try:
            return fh.read()
        finally:
            if fh:
                fh.close()
        """,
        # Closed before it is even opened again.
        """
        fh = open(path)
        fh.close()
        fh = open(path)
        return fh.read()
        """,
    ],
)
def test_resource_not_released_on_every_path_is_reported(body):
    code = "def read(path, should_close=False):\n" + textwrap.indent(textwrap.dedent(body), "    ")
    assert rules(code, "CA-REL-003")


@pytest.mark.parametrize(
    "body",
    [
        """
        fh = open(path)
        try:
            return fh.read()
        finally:
            fh.close()
        """,
        """
        try:
            fh = open(path)
            return fh.read()
        finally:
            fh.close()
        """,
        """
        fh = open(path)
        return fh
        """,
        """
        fh = open(path)
        self.fh = fh
        """,
        """
        self.fh = open(path)
        """,
        """
        fh = open(path)
        with contextlib.closing(fh):
            return fh.read()
        """,
        """
        fh = open(path)
        with fh:
            return fh.read()
        """,
        """
        return open(path).read()
        """,
    ],
)
def test_resource_released_or_handed_over_is_not_reported(body):
    code = "def read(self, path):\n" + textwrap.indent(textwrap.dedent(body), "    ")
    assert not rules(code, "CA-REL-003")


def test_same_name_in_another_function_does_not_release_it():
    code = """
    def leaks(p):
        fh = open(p)
        return fh.read()

    def safe(p):
        fh = open(p)
        try:
            return fh.read()
        finally:
            fh.close()
    """
    assert rules(code, "CA-REL-003") == {3}


# GAP 2: code after a statement that never completes -------------------------------------


@pytest.mark.parametrize(
    ("code", "line"),
    [
        ("def f(x):\n    if x:\n        return 1\n    else:\n        return 2\n    print(x)\n", 6),
        ("def f():\n    try:\n        g()\n    finally:\n        return 1\n    print()\n", 6),
        (
            "def f():\n    try:\n        return g()\n    except ValueError:\n        raise\n"
            "    print()\n",
            6,
        ),
        (
            "def f(rows):\n    while True:\n        for r in rows:\n            break\n"
            "    print()\n",
            5,
        ),
        (
            "def f(x):\n    match x:\n        case 1:\n            return 'a'\n"
            "        case _:\n            return 'b'\n    print()\n",
            7,
        ),
        (
            "def f(rows):\n    for r in rows:\n        if r:\n            break\n"
            "        else:\n            continue\n        print(r)\n",
            7,
        ),
        ("def f(rows):\n    for r in rows:\n        continue\n        print(r)\n", 4),
        ("def f(p):\n    with open(p) as fh:\n        return fh.read()\n    print()\n", 4),
    ],
)
def test_unreachable_after_compound_statements(code, line):
    assert line in rules(code, "CA-BUG-007")
    assert not rules(code, "CA-BUG-006")


@pytest.mark.parametrize(
    "code",
    [
        "def f(x):\n    if x:\n        return 1\n    print(x)\n    return 2\n",
        "def f():\n    try:\n        return g()\n    except ValueError:\n        pass\n"
        "    return 0\n",
        "def f(rows):\n    while True:\n        if rows:\n            break\n    return 1\n",
        "def f(x):\n    match x:\n        case 1:\n            return 'a'\n    return 'b'\n",
        "def f(x):\n    match x:\n        case _ if x:\n            return 'a'\n    return 'b'\n",
    ],
)
def test_reachable_code_after_compound_statements(code):
    assert not rules(code, "CA-BUG-007")


def test_dead_code_does_not_cause_an_inconsistent_return():
    code = "def f(x):\n    if x:\n        return 1\n    else:\n        return 2\n    print()\n"
    assert rules(code, "CA-BUG-007") == {6}
    assert rules(code, "CA-BUG-006") == set()


# Bandit B102, B605 and B311 only confirm the AST checks ------------------------------------


def test_bandit_codes_only_confirm_ast_findings(tmp_path):
    result = analyse(
        tmp_path,
        """
        import os
        import random


        def run(code, cmd):
            exec("print(1)")
            os.system("ls")
            n = random.randint(1, 6)
            exec(code)
            os.system(cmd)
            reset_token = random.getrandbits(64)
            return n, reset_token
        """,
    )
    assert ("CA-SEC-001", 7) not in result
    assert ("CA-SEC-003", 8) not in result
    assert ("CA-SEC-007", 9) not in result
    assert result[("CA-SEC-001", 10)].evidence["sources"] == ["ast", "bandit:B102"]
    assert result[("CA-SEC-003", 11)].evidence["sources"] == ["ast", "bandit:B605"]
    assert result[("CA-SEC-007", 12)].evidence["sources"] == ["ast", "bandit:B311"]


def test_bandit_sql_line_merges_into_the_execute_finding(tmp_path):
    result = analyse(
        tmp_path,
        """
        def get(cur, ref):
            q = "SELECT * FROM orders WHERE ref = '%s'" % ref
            cur.execute(q)
            cur.execute("SELECT * FROM t WHERE id = %s" % ref)
        """,
    )
    separate = result[("CA-SEC-002", 4)]
    assert separate.evidence["flow"]["line"] == 3
    assert "bandit:B608" in separate.evidence["sources"]
    assert ("CA-SEC-002", 3) not in result
    assert result[("CA-SEC-002", 5)].evidence["sources"] == ["ast", "bandit:B608"]


# GAP 6: tools never run past the scan's deadline ------------------------------------------


def test_tool_timeouts_are_bounded_by_the_deadline(tmp_path, monkeypatch):
    write(tmp_path, {"m.py": "x = 1\n"})
    seen: list[int] = []

    def fake(module, args, cwd, ok_codes=(0, 1), timeout=TOOL_TIMEOUT_SECONDS, **_):
        seen.append(timeout)
        return CLEAN_TOOL_OUTPUT[module]

    monkeypatch.setattr(static, "run_module", fake)
    ctx = context(tmp_path, architecture={})
    ctx.deadline = time.monotonic() + 100
    static.StaticAnalyser().run(ctx)
    assert seen and all(0 < t <= 100 for t in seen)

    ctx.deadline = None
    seen.clear()
    static.StaticAnalyser().run(ctx)
    assert seen and all(t == TOOL_TIMEOUT_SECONDS for t in seen)


def test_no_tool_starts_after_the_deadline(tmp_path, monkeypatch):
    write(tmp_path, {"m.py": "x = 1\n"})
    monkeypatch.setattr(static, "run_module", lambda *a, **k: pytest.fail("tool started"))
    ctx = context(tmp_path, architecture={})
    ctx.deadline = time.monotonic() - 1
    with pytest.raises(ToolError, match="deadline"):
        static.StaticAnalyser().run(ctx)


# Redaction: no field of any finding keeps a secret ---------------------------------------

SECRETS = ("S3cretPass99", "ghp_aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789", "MIIEowIBAAKCAQEA")
SECRET_CODE = '''
import hashlib

password = "S3cretPass99"
# deploy token: ghp_aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789
PRIVATE_KEY = """-----BEGIN RSA PRIVATE KEY-----
MIIEowIBAAKCAQEAxyz
-----END RSA PRIVATE KEY-----"""
hashlib.md5(password)
connect(password="S3cretPass99")
'''


def _all_text(findings) -> str:
    import json

    return json.dumps(
        [[f.message, f.anchor, f.evidence] for f in findings], default=str, ensure_ascii=False
    )


@pytest.mark.parametrize("secret_rule_enabled", [True, False])
def test_secrets_are_redacted_from_every_field(tmp_path, secret_rule_enabled):
    settings = {} if secret_rule_enabled else {"CA-SEC-004": {"enabled": False}}
    result = analyse(tmp_path, SECRET_CODE, rule_settings=settings)
    assert ("CA-SEC-006", 9) in result  # its snippet covers the key and the password
    text = _all_text(result.values())
    for secret in SECRETS:
        assert secret not in text
    if secret_rule_enabled:
        assert ("CA-SEC-004", 4) in result
        assert "***" in result[("CA-SEC-004", 4)].evidence["snippet"]["code"]


def test_redaction_covers_other_analysers_and_tool_errors(tmp_path):
    from app.business.services.analysis import redaction
    from app.business.services.analysis.base import RawFinding

    ctx = context(write(tmp_path, {"m.py": SECRET_CODE}), architecture={})
    other = RawFinding(
        rule_id="CA-SE-001",
        file_path="m.py",
        line_start=4,
        line_end=10,
        message="Long block mentions S3cretPass99",
        anchor='|password = "S3cretPass99"|',
        evidence={"snippet": ctx.snippet("m.py", 4, 10), "nested": [{"text": "S3cretPass99"}]},
    )
    # Without Module 8's results only assignments, keywords and defaults are known secrets.
    redaction.redact(ctx.index, {"SE_STANDARDS": [other]})
    assert "S3cretPass99" not in _all_text([other])
    assert "MIIEowIBAAKCAQEA" not in _all_text([other])
    # With them (as in a scan), detect-secrets also marks the token in the comment.
    other.evidence = {"snippet": ctx.snippet("m.py", 4, 10)}
    statics = static.StaticAnalyser().run(ctx).findings
    redaction.redact(ctx.index, {"STATIC": statics, "SE_STANDARDS": [other]})
    for secret in SECRETS:
        assert secret not in _all_text([other])
    assert redaction.HIDDEN_LINE in other.evidence["snippet"]["code"]
    assert redaction.mask_strings("pylint crashed on: key = 'abc123'") == (
        "pylint crashed on: key = '***'"
    )


# GAP 4: the six correctness rules that had no test ---------------------------------------

CODE_DEFECTS = """\
def f(a, b):
    return a + b


def g(a):
    return a


def h(**kw):
    return kw


def bad(flag):
    x = "abc"
    x.uppercase()
    f(1)
    g(a=1, c=2)
    if flag:
        v = 1
    print(v)
    if 0:
        pass
    return 1
    y = 2


def good(flag):
    x = "abc"
    x.upper()
    f(1, 2)
    h(c=2)
    if flag:
        w = 1
    else:
        w = 2
    print(w)
    while True:
        break
    if flag:
        return 1
    z = 2
    return z
"""


@pytest.mark.parametrize(
    ("rule", "line"),
    [
        ("CA-BUG-002", 15),
        ("CA-BUG-003", 16),
        ("CA-BUG-004", 17),
        ("CA-BUG-008", 20),
        ("CA-BUG-011", 21),
        ("CA-BUG-007", 24),
    ],
)
def test_code_defect_rules(tmp_path_factory, rule, line):
    result = _code_defects(tmp_path_factory)
    assert (rule, line) in result
    # Nothing of these rules in good(), lines 27 to 43.
    assert not [k for k in result if k[0] == rule and k[1] >= 27]


_CODE_DEFECTS_RESULT: dict = {}


def _code_defects(tmp_path_factory):
    if not _CODE_DEFECTS_RESULT:
        _CODE_DEFECTS_RESULT.update(analyse(tmp_path_factory.mktemp("defects"), CODE_DEFECTS))
    return _CODE_DEFECTS_RESULT


# Module boundaries: M8 against M11 (architecture) and M12 (SE standards) -------------------


def test_static_does_not_overlap_architecture_or_se_standards(tmp_path):
    from app.business.rules.catalogue import RULES

    write(
        tmp_path,
        {
            "app/__init__.py": "",
            "app/api/__init__.py": "",
            "app/api/views.py": "def show():\n    return 1\n",
            "app/db/__init__.py": "",
            "app/db/models.py": (
                "from app.api.views import show\n"  # exists, but DB may not use API
                "from app.db.missing import thing\n"  # does not exist
                "\n\n"
                "def add(x, items=[]):\n"
                '    """Add x."""\n'
                "    items.append(x)\n"
                "    return items, show, thing\n"
            ),
        },
    )
    ctx = context(tmp_path)
    m = "app/db/models.py"
    statics = {(r, line) for r, p, line in found("STATIC", ctx) if p == m}
    arch = {(r, line) for r, p, line in found("ARCHITECTURE", ctx) if p == m}
    se = found("SE_STANDARDS", ctx)
    # CA-BUG-009 is about imports that do not resolve, never about allowed directions...
    assert ("CA-BUG-009", 2) in statics and ("CA-BUG-009", 1) not in statics
    # ...and M11 judges directions between modules that exist, never unresolved ones.
    assert ("CA-ARCH-001", 1) in arch and not [k for k in arch if k[1] == 2]
    # Mutable defaults belong to M8 (CA-REL-004) only; no M12 rule covers them.
    assert ("CA-REL-004", 5) in statics
    assert not [
        f
        for (_, p, line), f in se.items()
        if p == m and line == 5 and "default" in f.message.lower()
    ]
    mutable = [r.id for r in RULES if "mutable" in f"{r.name} {r.description}".lower()]
    assert mutable == ["CA-REL-004"]


# Rules owned by CodeAudit's own checks, not by a tool's version ----------------------------


def test_hardcoded_secrets_in_keywords_defaults_and_dicts():
    code = """
    def login(user, password="admin12345"):
        return connect(user, password="hunter2hunter2")

    CONFIG = {"password": "pr0dPassw0rd!", "user": "app"}
    PASSWORD_FIELD = "password"
    TOKEN_URL = "https://auth.example.com/token"
    FORM = {"password": ""}
    """
    assert rules(code, "CA-SEC-004") == {2, 3, 5}


def test_constant_shell_true_is_not_reported(tmp_path):
    result = analyse(
        tmp_path,
        """
        import subprocess


        def uptime(cmd):
            subprocess.run("uptime", shell=True)
            subprocess.run(cmd, shell=True)
        """,
    )
    assert ("CA-SEC-003", 6) not in result
    assert result[("CA-SEC-003", 7)].evidence["sources"] == ["ast", "bandit:B602"]


def test_return_in_a_function_defined_in_finally_is_not_lost():
    code = """
    def f(job):
        try:
            job()
        finally:
            def cleanup():
                return 1
            cleanup()
    """
    assert rules(code, "CA-REL-005") == set()


def test_imported_name_missing_from_an_existing_module(tmp_path):
    write(
        tmp_path,
        {
            "shop/__init__.py": "",
            "shop/utils.py": "import json as js\nfrom os import path\nhelper = 1\n",
            "shop/star.py": "from os.path import *\n",
            "shop/use.py": (
                "from shop.utils import helper, js, path, missing\n"
                "from shop.star import anything\n"
                "from shop import utils\n"
            ),
        },
    )
    result = found("STATIC", context(tmp_path, architecture={}))
    hit = result[("CA-BUG-009", "shop/use.py", 1)]
    assert hit.message == "Import of missing from shop.utils, which defines no such name."
    assert not [k for k in result if k[0] == "CA-BUG-009" and k[2] != 1]


# BO-3 evaluation and PER-5 benchmark scripts ----------------------------------------------


def test_evaluation_scores_each_rule_per_file():
    from app.business.services.evaluation.static_eval import evaluate

    cases = {
        "sec001_bad.py": {"expect": ["CA-SEC-001"], "code": "def f(x):\n    return eval(x)\n"},
        "sec001_good_const.py": {"expect": [], "code": "def f():\n    return eval('1')\n"},
        "rel001_bad.py": {
            "expect": ["CA-REL-001"],  # also swallowed: an unlabelled CA-REL-002 is an FP
            "code": "def f(x):\n    try:\n        return int(x)\n    except:\n        pass\n",
        },
    }
    result = evaluate(cases)
    sec = result["per_rule"]["CA-SEC-001"]
    assert (sec["tp"], sec["fn"], sec["fp"], sec["tn"]) == (1, 0, 0, 2)
    assert sec["lookalike_n"] == 1 and sec["lookalike_fp"] == 0
    assert result["per_rule"]["CA-REL-002"]["fp"] == 1
    assert {"rule": "CA-REL-002", "file": "rel001_bad.py", "kind": "FP"} in result["errors"]


def test_benchmark_repository_matches_per5():
    from pipeline.bench_static import repository

    files = repository()
    assert len(files) == 300
    assert 120 <= sum(c.count("\n") for c in files.values()) / len(files) <= 180


# Acceptance tests from the owner's verification of 9 Dec 2026 ------------------------------

# Tier 2: Bandit is an independent source for these codes. shelve.open and cryptography's
# MD5 are not in the AST lists, so Bandit alone creates those findings; the others are found
# by both and merged into one finding.
TIER2 = """
import hashlib
import marshal
import shelve

import requests
import yaml
from cryptography.hazmat.primitives import hashes


def flagged(path, data, url):
    db = shelve.open(path)
    obj = marshal.loads(data)
    cfg = yaml.load(data)
    digest = hashes.Hash(hashes.MD5())
    weak = hashlib.md5(data)
    page = requests.get(url, verify=False)
    return db, obj, cfg, digest, weak, page


def clean(data, url):
    cfg = yaml.load(data, Loader=yaml.SafeLoader)
    digest = hashes.Hash(hashes.SHA256())
    strong = hashlib.sha256(data)
    page = requests.get(url, timeout=5)
    return cfg, digest, strong, page
"""
TIER2_SECURITY = ("CA-SEC-005", "CA-SEC-006", "CA-SEC-008")


@pytest.fixture(scope="module")
def tier2(tmp_path_factory):
    return analyse(tmp_path_factory.mktemp("tier2"), TIER2)


@pytest.mark.parametrize(
    ("code", "rule", "line", "sources"),
    [
        ("B301", "CA-SEC-005", 12, ["bandit:B301"]),
        ("B302", "CA-SEC-005", 13, ["ast", "bandit:B302"]),
        ("B506", "CA-SEC-005", 14, ["ast", "bandit:B506"]),
        ("B303", "CA-SEC-006", 15, ["bandit:B303"]),
        ("B324", "CA-SEC-006", 16, ["ast", "bandit:B324"]),
        ("B501", "CA-SEC-008", 17, ["ast", "bandit:B501"]),
    ],
)
def test_independent_bandit_codes_create_one_normalised_finding(tier2, code, rule, line, sources):
    from app.business.rules.catalogue import RULES_BY_ID
    from app.business.services.analysis import aggregator

    raw = tier2[(rule, line)]
    assert raw.evidence["sources"] == sources
    assert (raw.file_path, raw.line_start) == ("m.py", line)
    assert raw.evidence["snippet"]["start_line"] <= line
    normalised = [
        n for n in aggregator.normalise({"STATIC": list(tier2.values())}, {}) if n.rule_id == rule
    ]
    one = [n for n in normalised if n.line_start == line]
    assert len(one) == 1
    assert one[0].severity == RULES_BY_ID[rule].severity
    assert one[0].category == "Security"
    assert one[0].file_path == "m.py"
    assert one[0].analysers == ["STATIC"]


def test_independent_bandit_codes_leave_safe_calls_alone(tier2):
    assert not [k for k in tier2 if k[0] in TIER2_SECURITY and k[1] >= 21]


# CA-REL-003 supported patterns: the edge cases the guide promises -------------------------


def test_resource_alias_is_a_documented_false_positive():
    # Release through another name is not followed, so this is reported (Phase 6 limit).
    code = """
    def read(path):
        fh = open(path)
        alias = fh
        try:
            return alias.read()
        finally:
            alias.close()
    """
    assert rules(code, "CA-REL-003") == {3}


def test_reassigned_resource_reports_the_one_that_leaks():
    code = """
    def read(path, other, flag):
        fh = open(path)
        if flag:
            fh = open(other)
        try:
            return fh.read()
        finally:
            fh.close()
    """
    # Line 3 leaks when flag is true. Line 5 is closed by the finally, but an open() whose
    # next statement is not a supported release form is reported (documented limit).
    assert rules(code, "CA-REL-003") == {3, 5}


def test_exception_during_acquisition():
    # open() inside the try whose finally closes it: nothing was acquired if open() raised.
    inside = """
    def read(path):
        try:
            fh = open(path)
            return fh.read()
        finally:
            fh.close()
    """
    assert rules(inside, "CA-REL-003") == set()
    # The None-guarded form closes conditionally, which is not a supported pattern.
    guarded = """
    def read(path):
        fh = None
        try:
            fh = open(path)
            return fh.read()
        finally:
            if fh is not None:
                fh.close()
    """
    assert rules(guarded, "CA-REL-003") == {5}


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("fh = open(path)\nreturn fh\n", set()),  # the caller owns it
        ("fh = open(path)\nself.fh = fh\n", set()),  # the object owns it
        ("fh = open(path)\nreturn Reader(fh)\n", {2}),  # receivers are not followed
        ("fh = open(path)\nself.handles.append(fh)\n", {2}),  # nor containers
    ],
)
def test_ownership_transfer(body, expected):
    code = "def read(self, path):\n" + textwrap.indent(body, "    ")
    assert rules(code, "CA-REL-003") == expected


# Redaction: every detect-secrets plugin family, in a comment that only detect-secrets sees ---

# Values are joined at run time so no complete credential-shaped string sits in the source.
PLUGIN_SECRETS = {
    "AWS Access Key": "AKIA" + "IOSFODNN7EXAMPLQ",
    "Azure Storage Account access key": "AccountKey="
    + "lJzRc1YdHaAA2KCNJJ1tkYwF/+mKK6Ygw0NGe170Xu592euJv2wYUtBlV8z+qnlcNQSnIYVTkLWntUOWLZ4Q4qd==",
    "Basic Auth Credentials": "https://admin:" + "hunter2pass@db.example.com/x",
    "Discord Bot Token": "MTk4NjIyNDgzNDcxOTI1MjQ4" + ".Cl2FMQ." + "ZnCjm1XVW7vRze4b7Cq4se7kKWs",
    "GitHub Token": "ghp_" + "aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "GitLab Token": "glpat-" + "aBcDeFgHiJkLmNoPqRsT",
    "IBM Cloud IAM Key": "ibm_cloud_iam_api_key = '"
    + "aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789-_aBcDeF'",
    "JSON Web Token": "eyJhbGciOiJIUzI1NiJ9"
    + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0"
    + ".dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    "NPM tokens": "//registry.npmjs.org/:_authToken="
    + "npm_"
    + "aBcDeFgHiJkLmNoPqRsTuVwXyZ0123456789",
    "OpenAI Token": "sk-" + "aBcDeFgHiJkLmNoPqRsT" + "T3BlbkFJ" + "aBcDeFgHiJkLmNoPqRsT",
    "Private Key": "-----BEGIN RSA " + "PRIVATE KEY-----",
    "PyPI Token": "pypi-" + "AgEIcHlwaS5vcmc" + "J" * 72,
    "Secret Keyword": "password = '" + "S3cretPass99'",
    "Slack Token": "xox" + "b-1234567890-1234567890123-aBcDeFgHiJkLmNoPqRsTuVwX",
    "Stripe Access Key": "sk_" + "live_" + "aBcDeFgHiJkLmNoPqRsTuVwX",
    "Telegram Bot Token": "110201543:" + "AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsawq",
    "Base64 High Entropy String": "api_token = '" + "Zm9vYmFyYmF6cXV4cXV1eDEyMzQ1Njc4OTBhYmNkZWY='",
}


@pytest.fixture(scope="module")
def plugin_scan(tmp_path_factory):
    root = tmp_path_factory.mktemp("plugins")
    files = {
        f"s{i:02}.py": f"# {value}\ndef run(x):\n    return eval(x)\n"
        for i, value in enumerate(PLUGIN_SECRETS.values())
    }
    write(root, files)
    ctx = context(root, architecture={})
    return found("STATIC", ctx)


@pytest.mark.parametrize("plugin", list(PLUGIN_SECRETS))
def test_each_detect_secrets_family_is_found_and_masked(plugin_scan, plugin):
    path = f"s{list(PLUGIN_SECRETS).index(plugin):02}.py"
    secret = PLUGIN_SECRETS[plugin]
    finding = plugin_scan[("CA-SEC-004", path, 1)]
    assert "detect-secrets" in finding.evidence["sources"]
    # The eval finding two lines below shows the comment in its snippet: masked there too.
    neighbour = plugin_scan[("CA-SEC-001", path, 3)]
    text = _all_text([finding, neighbour])
    value = secret.split("= '")[-1].split(":", 1)[-1] if plugin != "Private Key" else secret
    assert value not in text, plugin


def test_detect_secrets_never_verifies_over_the_network(tmp_path, monkeypatch):
    seen: list[list[str]] = []

    def fake(module, args, cwd, ok_codes=(0, 1), timeout=TOOL_TIMEOUT_SECONDS, **_):
        seen.append([module, *args])
        return CLEAN_TOOL_OUTPUT[module]

    monkeypatch.setattr(static, "run_module", fake)
    static.StaticAnalyser().run(context(write(tmp_path, {"m.py": "x = 1\n"}), architecture={}))
    calls = [a for a in seen if a[0] == "detect_secrets"]
    assert calls and all("--no-verify" in a for a in calls)


def test_fingerprint_does_not_depend_on_the_secret(tmp_path):
    from app.business.services.analysis import aggregator, redaction

    def fingerprints(secret: str) -> dict[str, str]:
        root = tmp_path / secret
        ctx = context(write(root, {"m.py": f'DB_PASSWORD = "{secret}"\n'}), architecture={})
        raws = static.StaticAnalyser().run(ctx).findings
        redaction.redact(ctx.index, {"STATIC": raws})
        assert all(secret not in r.anchor for r in raws)
        return {n.rule_id: n.fingerprint for n in aggregator.normalise({"STATIC": raws}, {})}

    first = fingerprints("S3cretPass99")
    assert "CA-SEC-004" in first
    # Rotating the secret keeps the identity: the fingerprint input holds no secret.
    assert fingerprints("An0therPass77") == first


def test_per5_acceptance_lists_every_deviation():
    from pipeline.bench_static import deviations

    run = {
        "files": 300,
        "total_seconds": 16.5,
        "skipped": {"ML": "No trained model is installed on this server."},
        "failures": {},
        "machine": {"cpus_available": 2, "memory_limit_mb": None, "python": "3.12.3"},
    }
    assert deviations(run) == [
        "ML skipped: No trained model is installed on this server.",
        "memory limit None MB, not 4096 MB",
    ]
    run["skipped"] = {}
    run["machine"]["memory_limit_mb"] = 4096
    assert deviations(run) == []
    run["failures"] = {"ML": "MemoryError: "}
    run["total_seconds"] = 601
    assert deviations(run) == ["ML failed: MemoryError: ", "took 601 s, over 600 s"]
