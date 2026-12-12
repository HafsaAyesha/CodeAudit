"""Module 8 Phase 8: terminal-statement analysis, CA-BUG-007 after compound statements, and
CA-BUG-006 ignoring dead code.

This is not a general control-flow proof. `for` loops and ordinary `while` loops are assumed
to complete; only `while True` (or another truthy constant) without a break of its own is
treated as never completing.
"""

import ast
import textwrap

import pytest

from app.business.services.analysis.analysers import _ast_checks


def parse(code: str) -> ast.Module:
    return ast.parse(textwrap.dedent(code).lstrip("\n"))


def rules(code: str, rule: str) -> dict[int, str]:
    return {h.node.lineno: h.message for h in _ast_checks.check(parse(code)) if h.rule_id == rule}


def first_stmt(code: str) -> ast.stmt:
    """The first statement in the body of the first function."""
    return parse(code).body[0].body[0]  # type: ignore[attr-defined]


# Helpers ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "ends"),
    [
        ("def f():\n    return 1", True),
        ("def f():\n    raise ValueError", True),
        ("def f():\n    for x in y:\n        break", False),  # a for loop may complete
        ("def f(x):\n    if x:\n        return 1\n    else:\n        raise E", True),
        ("def f(x):\n    if x:\n        return 1", False),  # one branch returns
        ("def f(x):\n    if x:\n        return 1\n    else:\n        pass", False),
        ("def f(p):\n    with open(p) as fh:\n        return fh.read()", True),
        ("def f(p):\n    with open(p) as fh:\n        fh.read()", False),
        ("def f():\n    try:\n        g()\n    finally:\n        return 1", True),
        ("def f():\n    try:\n        return g()\n    except E:\n        raise", True),
        ("def f():\n    try:\n        return g()\n    except E:\n        pass", False),
        (
            "def f():\n    try:\n        g()\n    except E:\n        raise"
            "\n    else:\n        return 1",
            True,
        ),
        ("def f():\n    try:\n        g()\n    except* E:\n        raise", False),
        (
            "def f(x):\n    match x:\n        case 1:\n            return 1"
            "\n        case _:\n            return 2",
            True,
        ),
        (
            "def f(x):\n    match x:\n        case 1:\n            return 1"
            "\n        case y:\n            return 2",
            True,
        ),
        (
            "def f(x):\n    match x:\n        case 1:\n            return 1"
            "\n        case _ if x:\n            return 2",
            False,
        ),
        ("def f(x):\n    match x:\n        case 1:\n            return 1", False),
        ("def f():\n    while True:\n        g()", True),
        ("def f():\n    while 1:\n        g()", True),
        ("def f(x):\n    while True:\n        if x:\n            break", False),
        ("def f(x):\n    while x:\n        g()", False),  # ordinary while: may complete
    ],
)
def test_statement_ending_predicate(code, ends):
    assert _ast_checks._ends(first_stmt(code)) is ends


@pytest.mark.parametrize(
    ("code", "owned"),
    [
        ("while True:\n    break", True),
        ("while True:\n    if x:\n        break", True),
        ("while True:\n    try:\n        g()\n    finally:\n        break", True),
        ("while True:\n    for r in rows:\n        break", False),  # the inner loop's break
        ("while True:\n    while x:\n        break", False),
        ("while True:\n    for r in rows:\n        pass\n    else:\n        break", True),
        ("while True:\n    def g():\n        for r in rows:\n            break", False),
        ("while True:\n    class K:\n        pass", False),
    ],
)
def test_break_ownership(code, owned):
    loop = ast.parse(code).body[0]
    assert _ast_checks._own_breaks(loop) is owned  # type: ignore[arg-type]


def test_block_ending_and_live_prefix():
    body = parse("def f(x):\n    g()\n    return 1\n    h()\n    i()").body[0].body  # type: ignore[attr-defined]
    assert _ast_checks._ends_block(body)
    assert [s.lineno for s in _ast_checks._live_prefix(body)] == [2, 3]
    open_body = parse("def f(x):\n    g()\n    h()").body[0].body  # type: ignore[attr-defined]
    assert not _ast_checks._ends_block(open_body)
    assert _ast_checks._live_prefix(open_body) == open_body


# CA-BUG-007: the first statement after a construct that cannot complete --------------------

UNREACHABLE = {
    "both branches return": (
        """
        def f(x):
            if x:
                return 1
            else:
                return 2
            print(x)
        """,
        6,
        "if/else above (line 2)",
    ),
    "try/finally returns": (
        """
        def f():
            try:
                g()
            finally:
                return 1
            print()
        """,
        6,
        "try above (line 2)",
    ),
    "try/except re-raises": (
        """
        def f():
            try:
                return g()
            except ValueError:
                raise
            print()
        """,
        6,
        "try above (line 2)",
    ),
    "with returns": (
        """
        def f(p):
            with open(p) as fh:
                return fh.read()
            print()
        """,
        4,
        "with above (line 2)",
    ),
    "match with an unguarded default": (
        """
        def f(x):
            match x:
                case 1:
                    return "a"
                case _:
                    return "b"
            print()
        """,
        7,
        "match above (line 2)",
    ),
    "while True without an owned break": (
        """
        def f(rows):
            while True:
                for r in rows:
                    break
            print()
        """,
        5,
        "while True above (line 2)",
    ),
    "continue in a loop": (
        """
        def f(rows):
            for r in rows:
                continue
                print(r)
        """,
        4,
        "after continue",
    ),
    "break or continue in both branches": (
        """
        def f(rows):
            for r in rows:
                if r:
                    break
                else:
                    continue
                print(r)
        """,
        7,
        "if/else above (line 3)",
    ),
    "nested compound statements": (
        """
        def f(x):
            try:
                if x:
                    return 1
                else:
                    raise ValueError
            except ValueError:
                return 0
            print(x)
        """,
        9,
        "try above (line 2)",
    ),
}


@pytest.mark.parametrize("case", UNREACHABLE)
def test_dead_code_after_compound_statements(case):
    code, line, construct = UNREACHABLE[case]
    found = rules(code, "CA-BUG-007")
    assert set(found) == {line}
    assert construct in found[line]


REACHABLE = {
    "one branch returns": """
        def f(x):
            if x:
                return 1
            print(x)
            return 2
    """,
    "handler continues normally": """
        def f():
            try:
                return g()
            except ValueError:
                pass
            return 0
    """,
    "except* handler continues": """
        def f():
            try:
                return g()
            except* ValueError:
                pass
            return 0
    """,
    "while True with an owned break": """
        def f(rows):
            while True:
                if rows:
                    break
            return 1
    """,
    "while True broken from an inner loop's else": """
        def f(rows):
            while True:
                for r in rows:
                    pass
                else:
                    break
            return 1
    """,
    "match without a default": """
        def f(x):
            match x:
                case 1:
                    return "a"
            return "b"
    """,
    "match with a guarded default": """
        def f(x):
            match x:
                case _ if x:
                    return "a"
            return "b"
    """,
    "with that falls through": """
        def f(p):
            with open(p) as fh:
                data = fh.read()
            return data
    """,
    "for loop that always returns (assumed to complete)": """
        def f(rows):
            for r in rows:
                return r
            return None
    """,
    "ordinary while loop (assumed to complete)": """
        def f(x):
            while x:
                return 1
            return 2
    """,
}


@pytest.mark.parametrize("case", REACHABLE)
def test_reachable_code_is_not_reported(case):
    assert rules(REACHABLE[case], "CA-BUG-007") == {}


def test_only_the_first_dead_statement_is_reported():
    code = """
        def f():
            return 1
            a = 2
            b = 3
    """
    assert set(rules(code, "CA-BUG-007")) == {3}


# CA-BUG-006: dead code is not a return path ------------------------------------------------


@pytest.mark.parametrize(
    "code",
    [
        # Dead statement after a terminal if/else.
        """
        def f(x):
            if x:
                return 1
            else:
                return 2
            print()
        """,
        # Dead bare return after a value return.
        """
        def f(x):
            return 1
            return
        """,
        # Dead bare return after if/else that returns or raises.
        """
        def f(x):
            if x:
                return 1
            else:
                raise ValueError(x)
            return
        """,
        # Dead bare return after while True with no owned break.
        """
        def f(x):
            while True:
                if x:
                    return 1
            return
        """,
        # Dead bare return inside a branch, after a raise.
        """
        def f(x):
            if x:
                raise ValueError(x)
                return
            return 1
        """,
    ],
)
def test_dead_code_does_not_cause_an_inconsistent_return(code):
    assert rules(code, "CA-BUG-006") == {}


@pytest.mark.parametrize(
    "code",
    [
        """
        def f(x):
            if x:
                return 1
        """,
        """
        def f(x):
            if x:
                return 1
            return
        """,
        """
        def f(rows):
            for r in rows:
                return r
        """,
    ],
)
def test_live_inconsistent_returns_are_still_reported(code):
    assert set(rules(code, "CA-BUG-006")) == {1}


def test_a_dead_yield_still_makes_a_generator():
    # Python makes any function containing yield a generator, even if the yield cannot run.
    code = """
        def f(x):
            if x:
                return 1
            return
            yield
    """
    assert rules(code, "CA-BUG-006") == {}
