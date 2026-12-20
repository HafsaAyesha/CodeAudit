"""Module 8 Phase 3: every CodeAudit AST rule has a positive and a negative fixture.

Each positive fixture marks the lines that must be reported with `# BAD`; the rule must report
exactly those lines. Each negative fixture is the closest safe code and must report nothing.
Only the ast checks run here; the last tests run the whole StaticAnalyser to check canonical
rule IDs, source locations and CA-BUG-009, which needs M5's Repository Index.
"""

import ast
import re
import textwrap

import pytest

from app.business.rules.catalogue import RULES
from app.business.services.analysis.analysers import _ast_checks, static
from tests.support.analysers import context, found, write


def _tree(code: str) -> ast.Module:
    return ast.parse(textwrap.dedent(code).lstrip("\n"))


def reported(code: str, rule: str) -> set[int]:
    return {h.node.lineno for h in _ast_checks.check(_tree(code)) if h.rule_id == rule}


def marked(code: str) -> set[int]:
    lines = textwrap.dedent(code).lstrip("\n").splitlines()
    return {i for i, line in enumerate(lines, 1) if "# BAD" in line}


POSITIVE = {
    "CA-SEC-001": """
        def run(user_code, expr):
            eval(expr)  # BAD
            exec(user_code)  # BAD
            code = "x = " + expr
            exec(code)  # BAD
            compile(user_code, "<input>", "exec")  # BAD
    """,
    "CA-SEC-002": """
        def query(cur, name, uid):
            cur.execute(f"SELECT * FROM users WHERE name = '{name}'")  # BAD
            cur.execute("DELETE FROM t WHERE id = %s" % uid)  # BAD
            sql = "SELECT * FROM t WHERE id = " + uid
            cur.execute(sql)  # BAD
            cur.executemany("UPDATE t SET a = {}".format(name), [])  # BAD
    """,
    "CA-SEC-003": """
        import os
        import subprocess
        import subprocess as sp
        from os import system as shell

        def run(cmd, host):
            os.system(cmd)  # BAD
            subprocess.run(cmd, shell=True)  # BAD
            sp.Popen("ping " + host, shell=True)  # BAD
            shell(f"ls {host}")  # BAD
    """,
    "CA-SEC-004": """
        DB_PASSWORD = "Xq9-local-dev-pass"  # BAD

        def connect(api_key="Xq9-local-dev-key"):  # BAD
            return client(token="Xq9-local-dev-token")  # BAD
    """,
    "CA-SEC-005": """
        import marshal as m
        import pickle
        import yaml
        from pickle import loads

        def read(data, f):
            pickle.load(f)  # BAD
            loads(data)  # BAD
            m.loads(data)  # BAD
            yaml.load(data)  # BAD
            yaml.load(data, Loader=yaml.Loader)  # BAD
    """,
    "CA-SEC-006": """
        import hashlib
        from hashlib import sha1 as h

        def digest(data):
            hashlib.md5(data)  # BAD
            h(data)  # BAD
            hashlib.new("md5", data)  # BAD
    """,
    "CA-SEC-007": """
        import random
        import random as rnd
        from random import choice

        def make():
            token = random.choice("abcdef")  # BAD
            reset_password = rnd.randint(0, 999999)  # BAD
            nonce = choice("abcdef")  # BAD
            return dict(session=random.random())  # BAD
    """,
    "CA-SEC-008": """
        import httpx as hx
        import requests

        def fetch(url, session):
            requests.get(url, verify=False)  # BAD
            hx.Client(verify=False)  # BAD
            session.post(url, verify=False)  # BAD
    """,
    "CA-BUG-006": """
        def a(x):  # BAD
            if x:
                return 1

        def b(x):  # BAD
            if x:
                return 1
            return

        def outer():
            def inner(x):  # BAD
                if x:
                    return 1
            return inner
    """,
    "CA-BUG-007": """
        def f(x):
            return x
            print(x)  # BAD

        def g(xs):
            for x in xs:
                continue
                print(x)  # BAD

        def h(x):
            if x:
                raise ValueError(x)
            else:
                return 1
            print(x)  # BAD

        def k(x):
            try:
                return int(x)
            except ValueError:
                return 0
            print(x)  # BAD
    """,
    "CA-BUG-010": """
        def f(x):
            if x is "a":  # BAD
                return 1
            if x is not 1:  # BAD
                return 2
            return 0
    """,
    "CA-BUG-011": """
        def f():
            if True:  # BAD
                return 1
            while 0:  # BAD
                return 2
            if "":  # BAD
                return 3
            return 0
    """,
    "CA-REL-001": """
        def f(job):
            try:
                job()
            except:  # BAD
                raise
    """,
    "CA-REL-002": """
        def f(job):
            try:
                job()
            except ValueError:  # BAD
                pass
            try:
                job()
            except* KeyError:  # BAD
                ...
    """,
    "CA-REL-003": """
        import socket
        from sqlite3 import connect

        def f(path):
            fh = open(path)  # BAD
            data = fh.read()
            sock = socket.socket()  # BAD
            sock.connect(("localhost", 80))
            db = connect(path)  # BAD
            db.execute("select 1")
            return data
    """,
    "CA-REL-004": """
        def a(items=[]):  # BAD
            return items

        def b(*, seen={}):  # BAD
            return seen

        async def c(tags=set()):  # BAD
            return tags

        class K:
            def m(self, opts=dict()):  # BAD
                return opts
    """,
    "CA-REL-005": """
        def a(job):
            try:
                job()
            finally:
                return 1  # BAD

        def b(jobs):
            for job in jobs:
                try:
                    job()
                finally:
                    break  # BAD

        def c(job):
            try:
                job()
            except* ValueError:
                raise
            finally:
                if job:
                    return 0  # BAD
    """,
}

NEGATIVE = {
    "CA-SEC-001": """
        import ast

        def run(data):
            eval("1 + 1")
            code = "print(1)"
            exec(code)
            compile("x = 1", "<s>", "exec")
            return ast.literal_eval(data)
    """,
    "CA-SEC-002": """
        def query(cur, log, name, uid):
            cur.execute("SELECT * FROM users WHERE name = %s", (name,))
            cur.execute("SELECT 1")
            sql = "SELECT * FROM t WHERE id = ?"
            cur.execute(sql, (uid,))
            log.info(f"select happened for {name}")
    """,
    "CA-SEC-003": """
        import os
        import subprocess

        def run(cmd):
            os.system("uptime")
            subprocess.run(["ls", cmd])
            subprocess.run(cmd, shell=False)
            subprocess.run("uptime", shell=True)
    """,
    "CA-SEC-004": """
        import os

        PASSWORD_FIELD = "password"
        TOKEN_URL = "https://auth.example.com/token"
        password = os.environ["DB_PASSWORD"]
        secret = "changeme"
        api_key = ""
        name = "Xq9-local-dev-pass"
    """,
    "CA-SEC-005": """
        import json
        import yaml

        def read(data):
            json.loads(data)
            yaml.safe_load(data)
            yaml.load(data, Loader=yaml.SafeLoader)
            yaml.load(data, yaml.CSafeLoader)
    """,
    "CA-SEC-006": """
        import hashlib

        def digest(data):
            hashlib.sha256(data)
            hashlib.md5(data, usedforsecurity=False)
            hashlib.new("sha256", data)
    """,
    "CA-SEC-007": """
        import random
        import secrets

        def make(items):
            token = secrets.token_hex(16)
            dice = random.randint(1, 6)
            random.shuffle(items)
            return token, dice
    """,
    "CA-SEC-008": """
        import requests

        def fetch(url):
            requests.get(url)
            requests.get(url, verify=True)
            requests.get(url, verify="/etc/ssl/ca.pem")
    """,
    "CA-BUG-006": """
        def a(x):
            if x:
                return 1
            return 0

        def b(x):
            if x:
                return 1
            raise ValueError(x)

        def gen(x):
            if x:
                return
            yield 2

        def outer():
            def inner():
                return 1

            class Helper:
                def value(self):
                    return 2

            print(inner, Helper)
    """,
    "CA-BUG-007": """
        def f(x):
            if x:
                return 1
            print(x)
            while True:
                if x:
                    break
            print(x)
            try:
                return int(x)
            except ValueError:
                pass
            return 0
    """,
    "CA-BUG-010": """
        def f(x, y):
            if x is None or x is True or x is not False:
                return 1
            if x == "a" or x is y:
                return 2
            return 0
    """,
    "CA-BUG-011": """
        DEBUG = False

        def f(x):
            while True:
                if x:
                    break
            if DEBUG:
                return 1
            return 0
    """,
    "CA-REL-001": """
        def f(job, log):
            try:
                job()
            except Exception:
                log.exception("job failed")
            try:
                job()
            except (ValueError, KeyError):
                raise
    """,
    "CA-REL-002": """
        def f(job, log):
            try:
                job()
            except ValueError as exc:
                log.warning("bad value: %s", exc)
            try:
                job()
            except* KeyError:
                raise
    """,
    "CA-REL-003": """
        def f(path):
            with open(path) as fh:
                fh.read()
            fh = open(path)
            try:
                return fh.read()
            finally:
                fh.close()

        def g(path):
            return open(path)
    """,
    "CA-REL-004": """
        def a(items=None, pair=(), tags=frozenset(), name="x", count=0):
            return items, pair, tags, name, count
    """,
    "CA-REL-005": """
        def a(job):
            try:
                job()
            finally:
                def cleanup():
                    return 1

                class Closer:
                    def close(self):
                        return 2

                for _ in range(3):
                    break
                cleanup()
    """,
}

AST_RULES = sorted(POSITIVE)


def test_every_ast_rule_of_phase_3_has_both_fixtures():
    """The 17 rules CodeAudit checks on the AST (CA-BUG-009 is tested against the index)."""
    assert set(POSITIVE) == set(NEGATIVE)
    assert len(AST_RULES) == 17
    assert set(AST_RULES) <= static.STATIC_RULES


@pytest.mark.parametrize("rule", AST_RULES)
def test_positive_fixture_reports_exactly_the_marked_lines(rule):
    code = POSITIVE[rule]
    assert marked(code)
    assert reported(code, rule) == marked(code)


@pytest.mark.parametrize("rule", AST_RULES)
def test_negative_fixture_reports_nothing(rule):
    assert reported(NEGATIVE[rule], rule) == set()


def test_clean_module_has_no_ast_findings():
    code = """
        import hashlib
        import json
        import subprocess
        from pathlib import Path


        class Store:
            def __init__(self, root: Path, names=None):
                self.root = root
                self.names = list(names or [])

            def load(self, name: str) -> dict:
                with open(self.root / name) as fh:
                    return json.load(fh)

            def digest(self, data: bytes) -> str:
                return hashlib.sha256(data).hexdigest()

            def count(self) -> int:
                if not self.names:
                    return 0
                return len(self.names)


        def archive(path: str) -> None:
            try:
                subprocess.run(["tar", "czf", path + ".tgz", path], check=True)
            except subprocess.CalledProcessError as exc:
                raise RuntimeError(f"archive failed: {exc.returncode}") from exc
            finally:
                print("done")
    """
    assert _ast_checks.check(_tree(code)) == []


# AST infrastructure -------------------------------------------------------------------------


def test_import_aliases_normalise_call_names():
    tree = _tree(
        """
        import os.path
        import subprocess as sp
        from hashlib import md5, sha256 as strong
        from . import helpers
        from .local import thing
        from os import *

        def f():
            import json as sp
        """
    )
    aliases = _ast_checks.import_aliases(tree)
    # sp is bound to two modules, so which one a call means is unknown: not mapped.
    assert aliases == {"md5": "hashlib.md5", "strong": "hashlib.sha256"}
    assert _ast_checks.resolve("strong", aliases) == "hashlib.sha256"
    assert _ast_checks.resolve("md5().hexdigest", aliases) == "md5().hexdigest"
    assert _ast_checks.resolve("os.path.join", aliases) == "os.path.join"
    assert _ast_checks.resolve("", aliases) == ""


def test_dotted_names_only_for_plain_name_chains():
    def call(src: str) -> ast.expr:
        return ast.parse(src, mode="eval").body.func

    assert _ast_checks.dotted(call("os.path.join(a)")) == "os.path.join"
    assert _ast_checks.dotted(call("eval(x)")) == "eval"
    assert _ast_checks.dotted(call("get()().run(x)")) == ""
    assert _ast_checks.dotted(call("items[0].load(x)")) == ""


def test_hits_are_structured_records():
    code = """
        def q(cur, uid):
            sql = "SELECT * FROM t WHERE id = " + uid
            cur.execute(sql)
    """
    (hit,) = _ast_checks.check(_tree(code))
    assert hit.rule_id == "CA-SEC-002"
    assert isinstance(hit.node, ast.Call)
    assert hit.message.startswith("SQL built with string formatting in sql (line 2)")
    assert hit.detail == {"flow": {"name": "sql", "line": 2, "lines": [2]}}


def test_scope_limited_rules_ignore_nested_functions_and_classes():
    code = """
        def outer(flag):
            def inner():
                return 1

            class Box:
                def get(self):
                    return 2

            if flag:
                return inner
            return Box
    """
    assert reported(code, "CA-BUG-006") == set()
    # A nested scope's own inconsistency is reported on its def, not on the outer one.
    nested = """
        def outer():
            class Box:
                def get(self, x):
                    if x:
                        return 2
            return Box
    """
    assert reported(nested, "CA-BUG-006") == {3}


def test_the_ast_checks_never_import_or_run_the_code(tmp_path):
    """ATC-29."""
    marker = tmp_path / "ran"
    code = f"""
        import os
        open({str(marker)!r}, "w").close()
        os.system("touch {marker}")
    """
    _ast_checks.check(_tree(code))
    assert not marker.exists()


# Whole analyser: canonical IDs, locations and CA-BUG-009 ------------------------------------

LOCATED = """\
import subprocess as sp


def query(cur, name):
    cur.execute(
        f"SELECT * FROM t WHERE n = '{name}'"
    )


def pick(flag):
    if flag:
        return 1


def run(cmd):
    sp.call(cmd, shell=True)
"""


def test_findings_use_canonical_ids_and_accurate_locations(tmp_path):
    write(tmp_path, {"m.py": LOCATED})
    result = found("STATIC", context(tmp_path, architecture={}))
    canonical = {r.id for r in RULES}
    assert all(re.fullmatch(r"CA-(SEC|BUG|REL)-\d{3}", r) and r in canonical for r, _, _ in result)
    sql = result[("CA-SEC-002", "m.py", 5)]
    assert (sql.line_start, sql.line_end) == (5, 7)
    assert sql.evidence["snippet"]["start_line"] == 3
    assert "cur.execute(" in sql.evidence["snippet"]["code"]
    ret = result[("CA-BUG-006", "m.py", 10)]
    assert (ret.line_start, ret.line_end) == (10, 10)
    shell = result[("CA-SEC-003", "m.py", 16)]
    assert (shell.line_start, shell.line_end) == (16, 16)
    assert "subprocess.call(shell=True)" in shell.message
    assert "ast" in shell.evidence["sources"]


IMPORTS = """\
from shop.models import Item
from shop.models import Order
from shop import models
from shop.payments import charge
import shop.models
import shop.missing
import json
from requests import get
from . import models as m2
from .ghost import x
from .models import Item as I2, Nope
from shop.models import *
"""


def test_unresolved_local_imports_use_the_repository_index(tmp_path):
    write(
        tmp_path,
        {
            "shop/__init__.py": "",
            "shop/models.py": "class Item:\n    pass\n",
            "shop/use.py": IMPORTS,
        },
    )
    ctx = context(tmp_path, architecture={})
    result = {
        line: f.message
        for (rule, path, line), f in found("STATIC", ctx).items()
        if rule == "CA-BUG-009" and path == "shop/use.py"
    }
    assert result == {
        2: "Import of Order from shop.models, which defines no such name.",
        4: "Import of shop.payments, which does not exist in this repository.",
        6: "Import of shop.missing, which does not exist in this repository.",
        10: "Import of shop.ghost, which does not exist in this repository.",
        11: "Import of Nope from shop.models, which defines no such name.",
    }
