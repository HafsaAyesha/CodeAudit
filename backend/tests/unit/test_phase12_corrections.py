"""Phase 12 corrections: CA-REL-003 unassigned resources, CA-SEC-004 placeholders, CA-SEC-002
constant SQL composition, CA-SEC-007 identifier words, and the recorded BO-3 label fix.

Every example here was written for these tests. None is taken from a held-out split."""

import ast
import copy
import json
import textwrap
from pathlib import Path

import pytest

from app.business.rules.catalogue import RULES
from app.business.services.analysis import aggregator
from app.business.services.analysis.analysers import _ast_checks
from app.business.services.evaluation import static_eval as ev
from tests.unit.test_analysers import context, found, write

RESULTS = Path(__file__).resolve().parents[2] / "pipeline" / "results"
DATA = Path(__file__).resolve().parents[2] / "pipeline" / "data" / "static_eval"
SEVERITY = {r.id: r.severity for r in RULES}


def lines(code: str, rule: str) -> list[int]:
    tree = ast.parse(textwrap.dedent(code))
    return sorted(h.node.lineno for h in _ast_checks.check(tree) if h.rule_id == rule)


def analyse(tmp_path, code: str) -> dict:
    write(tmp_path, {"m.py": textwrap.dedent(code)})
    result = found("STATIC", context(tmp_path, architecture={}))
    return {(rule, line): f for (rule, _, line), f in result.items()}


# CA-REL-003: a resource that is never given a name ---------------------------------------

LEAKS = {
    "method on the result": """
        def head(name):
            return open(name).readline()
    """,
    "argument to a function in a return": """
        import csv

        def rows(name):
            return list(csv.reader(open(name, newline="")))
    """,
    "keyword argument": """
        def dump(text, name, writer):
            writer(text, stream=open(name, "w"))
    """,
    "discarded": """
        def create(name):
            open(name, "x")
    """,
    "inside a loop": """
        def sizes(names):
            total = 0
            for name in names:
                total += len(open(name, "rb").read())
            return total
    """,
    "inside a comprehension": """
        def texts(names):
            return {n: open(n).read() for n in names}
    """,
    "io.open alias": """
        from io import open as io_open

        def first(name):
            return io_open(name, encoding="utf-8").read(1)
    """,
    "socket chain": """
        import socket

        def hello(addr):
            socket.socket().connect(addr)
    """,
    "sqlite chain": """
        import sqlite3

        def version(db):
            return sqlite3.connect(db).execute("select sqlite_version()").fetchone()
    """,
    "argument to a function in an assignment": """
        import json

        class Config:
            def __init__(self, name):
                self.values = json.load(open(name))
    """,
    "inside try with a handler (read can raise)": """
        def safe_read(name):
            try:
                return open(name).read()
            except OSError:
                return ""
    """,
}

SAFE = {
    "with block": """
        def head(name):
            with open(name) as fh:
                return fh.readline()
    """,
    "closing() in a with": """
        import contextlib
        import sqlite3

        def version(db):
            with contextlib.closing(sqlite3.connect(db)) as conn:
                return conn.execute("select 1").fetchone()
    """,
    "wrapper in a with": """
        import io

        def text(name):
            with io.TextIOWrapper(open(name, "rb"), encoding="utf-8") as fh:
                return fh.read()
    """,
    "returned to the caller": """
        def open_log(name):
            return open(name, "a")
    """,
    "wrapper class returned to the caller": """
        import io

        def reader(name):
            return io.BufferedReader(open(name, "rb"))
    """,
    "wrapper class handed to the owning object": """
        import io

        class Log:
            def __init__(self, name):
                self.stream = io.TextIOWrapper(open(name, "ab"))
    """,
    "wrapper class kept in a local": """
        import gzip

        def lines(name):
            archive = gzip.GzipFile(fileobj=open(name, "rb"))
            with archive:
                return archive.readlines()
    """,
    "touch with close": """
        def touch(name):
            open(name, "a").close()
    """,
    "named and released (unchanged)": """
        def write(name, text):
            fh = open(name, "w")
            try:
                fh.write(text)
            finally:
                fh.close()
    """,
    "pathlib, not a resource call": """
        from pathlib import Path

        def text(name):
            return Path(name).read_text()
    """,
    "an archive's own open method": """
        def member(archive, name):
            return archive.open(name).read()
    """,
}


@pytest.mark.parametrize("name", LEAKS)
def test_unassigned_resource_that_leaks_is_reported(name):
    assert len(lines(LEAKS[name], "CA-REL-003")) == 1, name


@pytest.mark.parametrize("name", SAFE)
def test_unassigned_resource_that_is_managed_is_not_reported(name):
    assert lines(SAFE[name], "CA-REL-003") == [], name


def test_unassigned_resource_finding_is_complete(tmp_path):
    code = """
        import json


        def load(name):
            return json.load(open(name, encoding="utf-8"))
    """
    result = analyse(tmp_path, code)
    rel = [k for k in result if k[0] == "CA-REL-003"]
    assert rel == [("CA-REL-003", 6)]
    finding = result[("CA-REL-003", 6)]
    assert finding.evidence["sources"] == ["ast"]
    assert finding.line_end == 6
    assert "open(name" in finding.anchor
    assert "passed to another call" in finding.message
    [normalised] = [n for n in aggregator.normalise({"STATIC": [finding]}, {})]
    assert normalised.severity == SEVERITY["CA-REL-003"]


def test_named_and_unnamed_resources_on_one_line_give_one_finding(tmp_path):
    code = """
        def both(a, b):
            fh = open(a); data = open(b).read()
            fh.close()
            return data
    """
    result = analyse(tmp_path, code)
    assert [k for k in result if k[0] == "CA-REL-003"] == [("CA-REL-003", 3)]


# CA-SEC-004: instructional placeholders ---------------------------------------------------

PLACEHOLDERS = [
    "<your-api-key>",
    "<API_TOKEN>",
    "${DB_PASSWORD}",
    "{{ secret_key }}",
    "{api_key}",
    "%(password)s",
    "********",
    "xxxx-xxxx-xxxx",
    "your-api-key",
    "YOUR_SECRET_TOKEN",
    "api_key_here",
    "your_password_goes_here",
    "replace-me",
    "changeme",
    "insert_your_key",
]
REAL = [
    "Hx9!vQ2rLm7#",
    "password123!x",
    "my-token-a8f3c1",
    "yourpassword1",
    "s3cr3t_v4lue_here9",
    "<b>Kd93jfQ</b>a",
]


@pytest.mark.parametrize("value", PLACEHOLDERS)
def test_placeholders_are_not_secrets(value):
    assert _ast_checks.is_placeholder(value)
    assert lines(f"API_KEY = {value!r}\n", "CA-SEC-004") == []


@pytest.mark.parametrize("value", REAL)
def test_real_secrets_are_still_reported(value):
    assert not _ast_checks.is_placeholder(value)
    assert lines(f"API_KEY = {value!r}\n", "CA-SEC-004") == [1]


def test_reported_secret_is_masked_everywhere(tmp_path):
    result = analyse(tmp_path, 'SERVICE_PASSWORD = "Qz8vLp2wXk"\nPLACEHOLDER_KEY = "<your-key>"\n')
    finding = result[("CA-SEC-004", 1)]
    text = json.dumps([finding.message, finding.anchor, finding.evidence], default=str)
    assert "Qz8vLp2wXk" not in text
    assert ("CA-SEC-004", 2) not in result


# CA-SEC-002: constant SQL composition -----------------------------------------------------

CONSTANT_SQL = {
    "module constant + constant": """
        TABLE_QUERY = "SELECT id, name FROM teams"

        def teams(cur):
            cur.execute(TABLE_QUERY + " ORDER BY name")
    """,
    "module constant in an f-string": """
        COLUMNS = "id, name"

        def teams(cur):
            cur.execute(f"SELECT {COLUMNS} FROM teams")
    """,
    "module constants with format": """
        COLUMNS = "id, name"
        TABLE = "teams"

        def teams(cur):
            cur.execute("SELECT {} FROM {}".format(COLUMNS, TABLE))
    """,
    "module constant with %": """
        TABLE = "teams"

        def count(cur):
            cur.execute("SELECT COUNT(*) FROM %s" % TABLE)
    """,
    "local constants composed in a variable": """
        def teams(cur):
            base = "SELECT id FROM teams"
            order = " ORDER BY id"
            query = base + order
            cur.execute(query)
    """,
}

DYNAMIC_SQL = {
    "parameter added to a module constant": """
        BASE = "SELECT id FROM teams"

        def team(cur, name):
            cur.execute(BASE + " WHERE name = '" + name + "'")
    """,
    "module name reassigned through global": """
        QUERY = "SELECT id FROM teams"

        def narrow(cur, extra):
            global QUERY
            QUERY = QUERY + extra
            cur.execute(QUERY + " WHERE id > 0")
    """,
    "module name from a call": """
        import os

        TABLE = os.environ.get("TABLE", "teams")

        def count(cur):
            cur.execute("SELECT COUNT(*) FROM " + TABLE)
    """,
    "imported name": """
        from settings import TABLE

        def count(cur):
            cur.execute(f"SELECT COUNT(*) FROM {TABLE}")
    """,
    "local shadowing a module constant": """
        TABLE = "teams"

        def count(cur, TABLE):
            cur.execute("SELECT COUNT(*) FROM " + TABLE)
    """,
    "variable composed from a parameter": """
        def team(cur, name):
            where = " WHERE name = '" + name + "'"
            query = "SELECT id FROM teams" + where
            cur.execute(query)
    """,
    "attribute in an f-string": """
        def team(cur, req):
            cur.execute(f"SELECT id FROM teams WHERE name = '{req.name}'")
    """,
}


@pytest.mark.parametrize("name", CONSTANT_SQL)
def test_constant_sql_composition_is_not_reported(name):
    assert lines(CONSTANT_SQL[name], "CA-SEC-002") == [], name


@pytest.mark.parametrize("name", DYNAMIC_SQL)
def test_dynamic_sql_construction_is_still_reported(name):
    assert len(lines(DYNAMIC_SQL[name], "CA-SEC-002")) == 1, name


def test_constant_composition_leaves_other_rules_alone():
    # The fix is for SQL only: a module constant passed to eval is still non-constant input
    # for CA-SEC-001, exactly as before.
    code = 'EXPR = "1 + 1"\n\n\ndef f():\n    return eval(EXPR)\n'
    assert lines(code, "CA-SEC-001") == [5]


# CA-SEC-007: identifier words -------------------------------------------------------------

SECURITY = [
    "session_id",
    "sessionKey",
    "API_KEY",
    "apikey",
    "authToken",
    "reset_tokens",
    "csrf_token",
    "otp",
    "nonce_value",
    "password",
    "user_salt",
    "client_secret",
    "skeleton_key",
]
UNRELATED = [
    "keyboard_layout",
    "monkey",
    "turkey_count",
    "tokenizer",
    "passport_no",
    "keystroke_delay",
    "hockey_score",
    "secretary",
    "salty",
    "session_count_estimate_x",
]


@pytest.mark.parametrize("name", SECURITY)
def test_security_identifiers_are_recognised(name):
    assert _ast_checks.security_name(name)
    assert lines(f"import random\n\n{name} = random.random()\n", "CA-SEC-007") == [3]


@pytest.mark.parametrize("name", UNRELATED)
def test_unrelated_identifiers_are_not_security_names(name):
    if name == "session_count_estimate_x":  # "session" is a whole word: still reported
        assert _ast_checks.security_name(name)
        return
    assert not _ast_checks.security_name(name)
    assert lines(f"import random\n\n{name} = random.random()\n", "CA-SEC-007") == []


def test_identifier_words():
    assert _ast_checks.identifier_words("sessionKey") == ["session", "key"]
    assert _ast_checks.identifier_words("API_TOKEN2") == ["api", "token", "2"]
    assert _ast_checks.identifier_words("self.csrfToken") == ["self", "csrf", "token"]


def test_sec007_finding_keeps_its_sources(tmp_path):
    result = analyse(
        tmp_path,
        "import random\n\n\ndef f():\n    api_token = random.random()\n    return api_token\n",
    )
    finding = result[("CA-SEC-007", 5)]
    assert finding.evidence["sources"] == ["ast", "bandit:B311"]
    [normalised] = aggregator.normalise({"STATIC": [finding]}, {})
    assert normalised.severity == SEVERITY["CA-SEC-007"]


# The recorded BO-3 label correction -------------------------------------------------------


def test_label_correction_turns_the_recorded_fp_into_a_tp():
    recorded = json.loads((RESULTS / "static_heldout_v2.json").read_text())
    before = copy.deepcopy(recorded)
    fixes = json.loads((DATA / "heldout_v2.corrections.json").read_text())
    corrected = ev.apply_label_corrections(recorded, fixes["corrections"])
    assert recorded == before  # the recorded result is not changed
    bug006 = corrected["per_rule"]["CA-BUG-006"]
    assert (bug006["tp"], bug006["fp"], bug006["positives"]) == (11, 1, 11)
    o = corrected["overall"]
    assert (o["tp"], o["fn"], o["fp"], o["tn"]) == (232, 11, 11, 11362)
    assert {"rule": "CA-BUG-006", "file": "rel005_p03.py", "kind": "FP"} not in corrected["errors"]
    assert corrected["bo3"]["status"] == "Not Met"
    assert [f["scope"] for f in corrected["bo3"]["failures"]] == ["CA-BUG-008", "CA-REL-003"]
    assert fixes["dataset_sha256"] == recorded["versions"]["dataset_sha256"]


def test_the_corrected_result_file_matches_a_fresh_derivation():
    recorded = json.loads((RESULTS / "static_heldout_v2.json").read_text())
    fixes = json.loads((DATA / "heldout_v2.corrections.json").read_text())
    saved = json.loads((RESULTS / "static_heldout_v2_corrected.json").read_text())
    assert saved == ev.apply_label_corrections(recorded, fixes["corrections"])


def test_the_original_result_is_unchanged():
    recorded = json.loads((RESULTS / "static_heldout_v2.json").read_text())
    o = recorded["overall"]
    assert (o["tp"], o["fn"], o["fp"], o["tn"]) == (231, 11, 12, 11362)
    assert recorded["final"] is True and recorded["bo3"]["status"] == "Not Met"


def test_removing_a_label_and_a_missed_addition():
    result = {
        "per_rule": {
            "R": {
                "tp": 2,
                "fn": 1,
                "fp": 0,
                "tn": 7,
                "in_scope_tp": 2,
                "in_scope_fn": 1,
                "lookalike_fp": 0,
                "lookalike_n": 1,
                "lookalike_fp_rate": 0.0,
            },
        },
        "overall": {"lookalike_fp": 0, "lookalike_n": 1},
        "errors": [{"rule": "R", "file": "b.py", "kind": "FN"}],
    }
    out = ev.apply_label_corrections(
        result, [{"file": "b.py", "remove": ["R"]}, {"file": "c.py", "add": ["R"]}]
    )
    r = out["per_rule"]["R"]
    # b.py: an FN becomes a TN; c.py: a TN becomes an FN.
    assert (r["tp"], r["fn"], r["fp"], r["tn"]) == (2, 1, 0, 7)
    assert out["errors"] == [{"rule": "R", "file": "c.py", "kind": "FN"}]
