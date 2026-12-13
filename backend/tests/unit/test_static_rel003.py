"""Module 8 Phase 6: CA-REL-003 supported resource-release patterns and their documented limits.

CA-REL-003 is a supported-pattern check, not resource-lifetime analysis. `x = <resource>()`
is not reported only when the very next protection is one of the approved patterns; every
other form is reported. The limits below are pinned so a change to them fails a test.
"""

import ast
import textwrap

import pytest

from app.business.rules.catalogue import RULES_BY_ID
from app.business.services.analysis.analysers import _ast_checks

RULE = "CA-REL-003"

# The four supported acquisitions, written plainly and through import aliases.
RESOURCES = {
    "open": ("", "open(path)"),
    "io.open": ("import io\n", "io.open(path)"),
    "socket.socket": ("import socket\n", "socket.socket()"),
    "sqlite3.connect": ("import sqlite3\n", "sqlite3.connect(path)"),
    "aliased io.open": ("from io import open as io_open\n", "io_open(path)"),
    "aliased socket": ("import socket as so\n", "so.socket()"),
    "aliased sqlite3": ("from sqlite3 import connect\n", "connect(path)"),
}


def reported(imports: str, body: str, acquire: str, params: str = "self, path") -> set[int]:
    """Lines of CA-REL-003 in `def f(params):` + body, numbered from the def line as 1."""
    code = (
        imports
        + f"def f({params}):\n"
        + textwrap.indent(textwrap.dedent(body).strip("\n").replace("ACQUIRE", acquire), "    ")
    )
    offset = imports.count("\n")
    tree = ast.parse(code)
    return {h.node.lineno - offset for h in _ast_checks.check(tree) if h.rule_id == RULE}


# Approved patterns: each is a negative (not reported) for every resource --------------------

PROTECTED = {
    "close in finally (try follows)": """
        x = ACQUIRE
        try:
            x.send(b"")
        finally:
            x.close()
    """,
    "close in finally (acquired in the try)": """
        try:
            x = ACQUIRE
            x.send(b"")
        finally:
            x.close()
    """,
    "with the variable": """
        x = ACQUIRE
        with x:
            x.send(b"")
    """,
    "with as": """
        with ACQUIRE as x:
            x.send(b"")
    """,
    "closing()": """
        x = ACQUIRE
        with contextlib.closing(x):
            x.send(b"")
    """,
    "closing() around the call": """
        with contextlib.closing(ACQUIRE) as x:
            x.send(b"")
    """,
    "return": """
        x = ACQUIRE
        return x
    """,
    "yield": """
        x = ACQUIRE
        yield x
    """,
    "owning object": """
        x = ACQUIRE
        self.conn = x
    """,
    "annotated assignment": """
        x: object = ACQUIRE
        with x:
            x.send(b"")
    """,
}

# Not protected: each is a positive (reported on the acquisition line, line 2) -------------

UNPROTECTED = {
    "never released": """
        x = ACQUIRE
        x.send(b"")
    """,
    "close without finally": """
        x = ACQUIRE
        x.send(b"")
        x.close()
    """,
    "close only in a branch": """
        x = ACQUIRE
        if self:
            x.close()
    """,
    "conditional close in finally": """
        x = ACQUIRE
        try:
            x.send(b"")
        finally:
            if self:
                x.close()
    """,
    "close in a nested function": """
        x = ACQUIRE
        def cleanup():
            x.close()
        cleanup()
    """,
    "statement between acquisition and protection": """
        x = ACQUIRE
        x.send(b"hello")
        try:
            x.send(b"")
        finally:
            x.close()
    """,
    "statement between acquisition and with": """
        x = ACQUIRE
        x.send(b"hello")
        with x:
            x.send(b"")
    """,
    "finally closes another resource": """
        x = ACQUIRE
        try:
            x.send(b"")
        finally:
            self.other.close()
    """,
}


@pytest.mark.parametrize("resource", RESOURCES)
@pytest.mark.parametrize("pattern", PROTECTED)
def test_approved_pattern_is_not_reported(resource, pattern):
    imports, acquire = RESOURCES[resource]
    assert reported("import contextlib\n" + imports, PROTECTED[pattern], acquire) == set()


@pytest.mark.parametrize("resource", RESOURCES)
@pytest.mark.parametrize("pattern", UNPROTECTED)
def test_unprotected_form_is_reported_on_the_acquisition_line(resource, pattern):
    imports, acquire = RESOURCES[resource]
    assert reported(imports, UNPROTECTED[pattern], acquire) == {2}


def test_other_calls_are_not_resources():
    body = """
        x = ACQUIRE
        x.read()
    """
    for call in ("io.StringIO()", "pathlib.Path(path)", "self.open(path)", "requests.get(path)"):
        assert reported("import io\nimport pathlib\n", body, call) == set(), call


def test_same_variable_name_in_separate_functions():
    code = textwrap.dedent(
        """\
        def leaks(path):
            fh = open(path)
            return fh.read()


        def safe(path):
            fh = open(path)
            try:
                return fh.read()
            finally:
                fh.close()
        """
    )
    hits = {h.node.lineno for h in _ast_checks.check(ast.parse(code)) if h.rule_id == RULE}
    assert hits == {2}


def test_exception_during_acquisition():
    # Acquired inside the try whose finally closes it: not reported. If open() raised, `fh`
    # would be unbound in finally; that NameError is CA-BUG-008's concern, not this rule's.
    inside = """
        try:
            fh = ACQUIRE
            return fh.read()
        finally:
            fh.close()
    """
    assert reported("", inside, "open(path)") == set()
    # Two acquisitions in one try: if the second raises, the first is closed by finally, but
    # the second has no close of its own and is reported.
    two = """
        a = ACQUIRE
        try:
            b = open(path + ".bak")
            return a.read() + b.read()
        finally:
            a.close()
    """
    assert reported("", two, "open(path)") == {4}


# Documented limits: each is pinned, false positive or false negative -----------------------


def test_limit_alias_is_reported():
    body = """
        x = ACQUIRE
        y = x
        try:
            return y.read()
        finally:
            y.close()
    """
    assert reported("", body, "open(path)") == {2}  # false positive


def test_limit_branch_reassignment():
    body = """
        x = ACQUIRE
        if self:
            x = open(path + ".alt")
        try:
            return x.read()
        finally:
            x.close()
    """
    # Line 2 really leaks when the branch runs. Line 4 is closed by the finally, but its
    # next statement is not a protection, so it is reported too (false positive).
    assert reported("", body, "open(path)") == {2, 4}


def test_limit_none_guarded_close_is_reported():
    body = """
        x = None
        try:
            x = ACQUIRE
            return x.read()
        finally:
            if x is not None:
                x.close()
    """
    assert reported("", body, "open(path)") == {4}  # false positive


@pytest.mark.parametrize(
    ("transfer", "expected"),
    [
        ("return Reader(x)", {2}),  # constructor: not followed (false positive if it closes)
        ("self.handles.append(x)", {2}),  # container: not followed
        ("self.handles[path] = x", {2}),  # container item: not an owning object
        ("register(x)", {2}),  # any other call
    ],
)
def test_limit_ownership_transfer_into_constructors_and_containers(transfer, expected):
    body = f"""
        x = ACQUIRE
        {transfer}
    """
    assert reported("", body, "open(path)") == expected


def test_limit_caller_side_cleanup_is_not_followed():
    code = textwrap.dedent(
        """\
        def open_log(path):
            fh = open(path)
            return fh


        def caller(path):
            fh = open_log(path)
            return fh.read()
        """
    )
    # open_log hands the file to its caller, so it is not reported; the caller never closes
    # it, but open_log() is not a known resource call (false negative).
    hits = {h.node.lineno for h in _ast_checks.check(ast.parse(code)) if h.rule_id == RULE}
    assert hits == set()


def test_limit_exception_paths_outside_the_supported_pattern():
    # Closed on every path by except + else, but that is not a supported pattern: reported.
    handled = """
        x = ACQUIRE
        try:
            data = x.read()
        except OSError:
            x.close()
            raise
        else:
            x.close()
        return data
    """
    assert reported("", handled, "open(path)") == {2}  # false positive
    # A resource used inline is reported (Phase 12 correction): it is never closed.
    inline = """
        return ACQUIRE.read()
    """
    assert reported("", inline, "open(path)") == {2}
    # Passed to a class it is taken as handed over, so it is not checked.
    wrapped = """
        return Reader(ACQUIRE)
    """
    assert reported("", wrapped, "open(path)") == set()  # false negative if Reader leaks it


def test_rule_description_states_the_limits():
    description = RULES_BY_ID[RULE].description.lower()
    assert "supported pattern" in description
    for limit in ("alias", "constructor", "container", "caller"):
        assert limit in description, limit
