"""Module 8 Phase 7: the limited, intra-procedural reaching-value analysis (_flow.py) and its
use by CA-SEC-001, 002 and 003.

It is not taint analysis: one scope, plain and augmented assignments, no second variable, no
call into another function. Unknown values (parameters, globals, unpacking, loop and
comprehension variables) are never treated as constant.
"""

import ast
import textwrap

import pytest

from app.business.services.analysis.analysers import _ast_checks
from app.business.services.analysis.analysers._flow import OUTSIDE, reaching_values
from tests.unit.test_analysers import context, found, write


def hits(code: str, rule: str) -> dict[int, _ast_checks.Hit]:
    tree = ast.parse(textwrap.dedent(code).lstrip("\n"))
    return {h.node.lineno: h for h in _ast_checks.check(tree) if h.rule_id == rule}


def reaching(code: str, name: str, line: int) -> set[int | None]:
    """Lines of the definitions of name that reach its uses on line (None: from outside)."""
    tree = ast.parse(textwrap.dedent(code).lstrip("\n"))
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    uses = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Name)
        and n.id == name
        and n.lineno == line
        and isinstance(n.ctx, ast.Load)
    ]
    assert uses
    return {d.line for use in uses for d in reaching_values(use, parents)}


# CA-SEC-002: the approved variable-based SQL example ---------------------------------------


def test_approved_example_reports_on_the_execution_line_with_flow():
    code = """
        def find(cur, name):
            query = f"SELECT * FROM users WHERE name = '{name}'"
            log(query)
            cur.execute(query)
    """
    ((line, hit),) = hits(code, "CA-SEC-002").items()
    assert line == 4
    assert hit.detail == {"flow": {"name": "query", "line": 2, "lines": [2]}}
    assert "query (line 2)" in hit.message


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        # constant assignment
        ('q = "SELECT * FROM t"\ncur.execute(q)', {}),
        # non-constant assignment
        ('q = "SELECT * FROM t WHERE id = " + uid\ncur.execute(q)', {2: [1]}),
        # reassignment before the sink: the safe value replaces it
        ('q = f"SELECT {uid}"\nq = "SELECT 1"\ncur.execute(q)', {}),
        # reassignment after the sink does not reach it
        ('q = "SELECT 1"\ncur.execute(q)\nq = f"SELECT {uid}"', {}),
        # += with non-constant text
        ('q = "SELECT * FROM t"\nq += " WHERE id = " + uid\ncur.execute(q)', {3: [2]}),
        # += with constant text only
        ('q = "SELECT * FROM t"\nq += " WHERE id = 1"\ncur.execute(q)', {}),
        # += after a formatted start: the flow names the formatting line
        ('q = f"SELECT * FROM {table}"\nq += " LIMIT 1"\ncur.execute(q)', {3: [1]}),
        # parameterised query
        ('q = "SELECT * FROM t WHERE id = %s"\ncur.execute(q, (uid,))', {}),
        # a parameter is unknown, but no formatting is visible: not CA-SEC-002
        ("cur.execute(table)", {}),
    ],
)
def test_sql_through_a_variable(code, expected):
    body = "def f(cur, uid, table):\n" + textwrap.indent(code, "    ") + "\n"
    found_ = {
        line - 1: [n - 1 for n in h.detail["flow"]["lines"]]
        for line, h in hits(body, "CA-SEC-002").items()
    }
    assert found_ == expected


def test_branch_assignments_reach_and_flow_lists_every_unsafe_line():
    code = """
        def f(cur, a, b, mode):
            if mode:
                q = f"SELECT * FROM t WHERE a = {a}"
            elif b:
                q = "SELECT * FROM t WHERE b = %s" % b
            else:
                q = "SELECT 1"
            cur.execute(q)
    """
    assert hits(code, "CA-SEC-002")[8].detail["flow"] == {"name": "q", "line": 3, "lines": [3, 5]}


# Reaching values: structure ------------------------------------------------------------------


def test_branches_that_return_or_raise_do_not_reach():
    code = """
        def f(x, flag):
            c = x
            if flag:
                c = "a"
                return c
            elif x:
                c = "b"
                raise ValueError(c)
            run(c)
    """
    assert reaching(code, "c", 9) == {2}


def test_match_merges_cases_and_falls_through_without_a_default():
    code = """
        def f(x, y):
            c = "a"
            match y:
                case 1:
                    c = x
                case [c, *_]:
                    pass
            run(c)
    """
    # case 1 assigns on line 5; the capture pattern binds c at the match (line 3): unknown.
    assert reaching(code, "c", 8) == {2, 3, 5}


def test_loop_assignment_reaches_an_earlier_use_by_fixed_point():
    code = """
        def f(xs):
            c = "ls"
            while xs:
                run(c)
                c = xs.pop()
                d = c
                c = d
            run(c)
    """
    # The back edge carries every state seen in the body, so line 5 is included too: a safe
    # over-approximation ("may"), never an under-approximation.
    assert reaching(code, "c", 4) == {2, 5, 7}
    assert reaching(code, "c", 8) == {2, 5, 7}


def test_loop_fixed_point_terminates_on_deeply_nested_loops():
    body = "c = 'x'\n"
    for depth in range(12):
        body += "    " * depth + f"for i{depth} in xs:\n"
    body += "    " * 12 + "run(c)\n" + "    " * 12 + "c = c + 'y'\n"
    code = "def f(xs):\n" + textwrap.indent(body, "    ")
    assert reaching(code, "c", 15) == {2, 16}


def test_for_target_and_with_and_unpacking_are_unknown():
    code = """
        def f(xs, cm, pair):
            c = "a"
            for c in xs:
                pass
            run(c)
            with cm as c:
                run(c)
            c, d = pair
            run(c)
    """
    assert reaching(code, "c", 5) == {2, 3}  # the loop may not run
    assert reaching(code, "c", 7) == {6}
    assert reaching(code, "c", 9) == {8}


def test_try_except_else_finally():
    code = """
        def f(x):
            c = "a"
            try:
                c = x
                c = "b"
            except ValueError:
                run(c)
                c = "c"
            else:
                run(c)
            finally:
                run(c)
            run(c)
    """
    assert reaching(code, "c", 7) == {2, 4, 5}  # a handler sees every state of the body
    assert reaching(code, "c", 10) == {5}  # else: the body finished
    assert reaching(code, "c", 12) == {2, 4, 5, 8}  # finally: normal and exception paths
    assert reaching(code, "c", 13) == {5, 8}


def test_exception_handler_name_is_unknown():
    code = """
        def f():
            e = "x"
            try:
                pass
            except ValueError as e:
                run(e)
    """
    assert reaching(code, "e", 6) == {5}


def test_augmented_assignment_extends_every_prior_value():
    code = """
        def f(x, flag):
            c = "a"
            if flag:
                c = x
            c += "b"
            run(c)
    """
    tree = ast.parse(textwrap.dedent(code).lstrip("\n"))
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    use = next(
        n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "c" and n.lineno == 6
    )
    (aug,) = reaching_values(use, parents)
    assert aug.line == 5 and {p.line for p in aug.priors} == {2, 4}


# Scopes ----------------------------------------------------------------------------------------


def test_nested_functions_are_other_scopes():
    code = """
        def outer(x):
            c = "ls"
            def inner():
                c = x
                return c
            run(c)
            def uses():
                run(c)
    """
    assert reaching(code, "c", 6) == {2}  # inner's assignment binds inner
    assert reaching(code, "c", 5) == {4}
    assert reaching(code, "c", 8) == {None}  # a closure variable is outside its scope


def test_class_body_is_its_own_scope():
    code = """
        class K:
            c = "ls"
            run(c)
            def m(self):
                run(c)
    """
    assert reaching(code, "c", 3) == {2}
    assert reaching(code, "c", 5) == {None}  # a class attribute is not a local of m


def test_module_level_statements_and_globals():
    code = """
        c = "ls"
        run(c)
        def f():
            run(c)
        def g():
            global c
            c = "x"
            run(c)
    """
    assert reaching(code, "c", 2) == {1}
    assert reaching(code, "c", 4) == {None}  # a global used in a function: unknown
    assert reaching(code, "c", 8) == {7}


def test_parameters_are_unknown():
    assert reaching("def f(c):\n    run(c)\n", "c", 2) == {None}


def test_lambda_and_comprehension_variables_are_unknown():
    code = """
        def f(cs):
            c = "ls"
            g = lambda c: run(c)
            out = [run(c) for c in cs]
            first = [run(c) for _ in c]
    """
    assert reaching(code, "c", 3) == {None}
    assert reaching(code, "c", 4) == {None}  # the comprehension's own c, not line 2
    assert reaching(code, "c", 5) == {2}  # the first iterable is evaluated outside


def test_first_iterable_of_a_comprehension_that_rebinds_the_name_is_outside():
    code = """
        def f(g, xs):
            c = "ls"
            a = [run(c) for c in g(c)]
            b = [run(c) for x in xs for c in g(c)]
    """
    # Line 3: g(c) is the first iterable, evaluated in f, so line 2 reaches it; run(c) is
    # the comprehension's own c.
    assert reaching(code, "c", 3) == {2, None}
    # Line 4: the second iterable is evaluated inside the comprehension, where c is its own
    # variable.
    assert reaching(code, "c", 4) == {None}


# CA-SEC-001 and 003: constant suppression only when every reaching value is constant ---------


@pytest.mark.parametrize(
    ("body", "reported"),
    [
        ('c = "ls"\nos.system(c)', False),
        ('c = "ls"\nc += " -la"\nos.system(c)', False),
        ('c = "ls"\nif flag:\n    c = "pwd"\nos.system(c)', False),
        ('c = "ls"\nif flag:\n    c = x\nos.system(c)', True),  # one unknown branch
        ("os.system(x)", True),  # parameter
        ("os.system(CMD)", True),  # global: unknown, even if the module sets it constant
        ('c = "ls"\nc += x\nos.system(c)', True),
        ("c = get_command()\nos.system(c)", True),  # a call result is unknown
        ('c, d = "ls", "pwd"\nos.system(c)', True),  # unpacking is unknown
        ('c = "ls"\nos.system(c)\nc = x', False),  # the later assignment does not reach
        ('c = "ls"\n[os.system(c) for c in xs]', True),  # comprehension variable
        ('code = "print(1)"\nexec(code)', False),
        ('code = "print(1)"\nfor code in xs:\n    pass\nexec(code)', True),
    ],
)
def test_constant_suppression(body, reported):
    code = "import os\nCMD = 'ls'\ndef f(x, xs, flag):\n" + textwrap.indent(body, "    ")
    lines = set(hits(code, "CA-SEC-003")) | set(hits(code, "CA-SEC-001"))
    assert bool(lines) is reported


# Bandit B608 correlation ---------------------------------------------------------------------


def test_bandit_on_the_construction_line_merges_into_the_execution_finding(tmp_path):
    write(
        tmp_path,
        {
            "m.py": textwrap.dedent(
                """\
                def find(cur, ref):
                    q = "SELECT * FROM orders WHERE ref = '%s'" % ref
                    cur.execute(q)


                def grow(cur, ref):
                    q = "SELECT * FROM orders"
                    q += " WHERE ref = '%s'" % ref
                    cur.execute(q)


                def note(log, ref):
                    log.info("select * from orders where ref = %s" % ref)
                """
            )
        },
    )
    result = found("STATIC", context(tmp_path, architecture={}))
    sql = {line: f for (rule, _, line), f in result.items() if rule == "CA-SEC-002"}
    assert set(sql) == {3, 9}  # execution lines only, no finding on line 2, 8 or 13
    assert sql[3].evidence["flow"]["lines"] == [2]
    assert sql[9].evidence["flow"]["lines"] == [8]
    # Bandit reports line 2 (merged into the line 3 finding, once) and line 13 (SQL-like text
    # in a log call that reaches no execute: not merged anywhere). It does not recognise the
    # fragment on line 8, so the line 9 finding has only CodeAudit's source.
    assert sql[3].evidence["sources"] == ["ast", "bandit:B608"]
    assert sql[9].evidence["sources"] == ["ast"]


def test_bandit_on_the_execution_line_joins_the_same_finding(tmp_path):
    write(
        tmp_path,
        {"m.py": 'def find(cur, ref):\n    cur.execute("SELECT * FROM t WHERE id = %s" % ref)\n'},
    )
    result = found("STATIC", context(tmp_path, architecture={}))
    (finding,) = [f for (rule, _, _), f in result.items() if rule == "CA-SEC-002"]
    assert finding.line_start == 2
    assert finding.evidence["sources"] == ["ast", "bandit:B608"]
    assert "flow" not in finding.evidence


def test_reaching_values_never_follows_a_second_variable_or_a_call():
    # Documented limit (LI-2): one step back in one scope.
    code = """
        def build(x):
            return f"SELECT * FROM t WHERE a = {x}"

        def f(cur, x):
            a = f"SELECT * FROM t WHERE a = {x}"
            b = a
            cur.execute(b)
            cur.execute(build(x))
    """
    assert hits(code, "CA-SEC-002") == {}
    assert OUTSIDE.line is None
