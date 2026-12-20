"""Static Analysis module (Module 8, FR13): security, bug and reliability rules.

Combines checks written against the ast with Bandit and detect-secrets (security), Pylint
(undefined names, attributes and call arguments) and mypy (type mismatches). Third-party tools
run as separate processes on the snapshot; see app.persistence.static_tools.runner.
"""

import ast
import json
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from app.business.rules.catalogue import RULES
from app.business.services.analysis import redaction
from app.business.services.analysis.analysers import _ast_checks
from app.business.services.analysis.base import (
    Analyser,
    AnalyserResult,
    AnalysisContext,
    RawFinding,
    anchor_for,
    node_lines,
)
from app.persistence.filesystem import workspace as fs
from app.persistence.static_tools.runner import (
    TOOL_TIMEOUT_SECONDS,
    ToolError,
    chunks,
    empty_config,
    run_module,
    write_config,
)

BANDIT_RULES = {
    "B102": "CA-SEC-001",  # exec
    "B307": "CA-SEC-001",  # eval
    "B608": "CA-SEC-002",
    "B602": "CA-SEC-003",
    "B605": "CA-SEC-003",
    "B105": "CA-SEC-004",
    "B106": "CA-SEC-004",
    "B107": "CA-SEC-004",
    "B301": "CA-SEC-005",
    "B302": "CA-SEC-005",
    "B506": "CA-SEC-005",
    "B303": "CA-SEC-006",
    "B324": "CA-SEC-006",
    "B311": "CA-SEC-007",
    "B501": "CA-SEC-008",
}
# Bandit codes that only confirm a finding CodeAudit's own check already made on the same
# line (or, for B608, on the line its evidence.flow points to). They never create a finding.
# Bandit reports every exec and eval (B102, B307), every shell call (B602, B605), every use of
# random (B311), SQL-looking text built anywhere, even in a log message (B608), and any
# string assigned to a name containing "token" or "pass" (B105 to B107), so on their own they
# include exec("print(1)"), os.system("ls"), a dice roll and TOKEN_URL = "https://...". The
# rules are defined by the AST checks (owner decision, 9 Dec 2026: only non-constant input
# counts), which keeps their behaviour the same whatever Bandit version is installed.
# B301, B302, B506 (deserialisation), B303, B324 (hashes) and B501 (TLS) still create
# findings: they cover APIs the AST check does not list, such as pandas.read_pickle.
CONFIRM_ONLY_BANDIT = {"B102", "B307", "B602", "B605", "B311", "B608", "B105", "B106", "B107"}
# Tier 2: independent sources. Each may create a finding for its rule on its own.
INDEPENDENT_BANDIT = {"B301", "B302", "B506", "B303", "B324", "B501"}
# Every code in BANDIT_RULES is in exactly one tier (tests/unit/test_bandit_roles.py).

PYLINT_RULES = {
    "E0602": "CA-BUG-001",  # undefined-variable
    "E1101": "CA-BUG-002",  # no-member
    "E1120": "CA-BUG-003",  # no-value-for-parameter
    "E1121": "CA-BUG-003",  # too-many-function-args
    "E1123": "CA-BUG-004",  # unexpected-keyword-arg
    "E0601": "CA-BUG-008",  # used-before-assignment
    "E0606": "CA-BUG-008",  # possibly-used-before-assignment
}

MYPY_CODES = {"arg-type", "return-value", "assignment", "operator", "index", "call-overload"}

ENTROPY_TYPES = {"Base64 High Entropy String", "Hex High Entropy String"}


class StaticAnalyser(Analyser):
    id = "STATIC"
    version = "1.0"

    def run(self, ctx: AnalysisContext) -> AnalyserResult:
        found: dict[tuple[str, str, int | None], RawFinding] = {}

        def add(
            rule_id: str,
            path: str,
            start: int | None,
            end: int | None,
            message: str,
            source: str,
            extra: str = "",
            detail: dict | None = None,
        ) -> None:
            _validate(rule_id, path, start, end, message)
            if not ctx.rule_enabled(rule_id):
                return
            key = (rule_id, path, start)
            if key in found:
                _add_source(found[key].evidence, source)
                return
            if source == "bandit:B608":
                # Bandit reports SQL where the string is built; CodeAudit reports where it is
                # executed and records the building line in evidence.flow. Same defect.
                for (rule, other, _), finding in found.items():
                    flow = finding.evidence.get("flow") or {}
                    if rule == "CA-SEC-002" and other == path and start in flow.get("lines", []):
                        _add_source(finding.evidence, source)
                        return
            if source.removeprefix("bandit:") in CONFIRM_ONLY_BANDIT:
                return
            snippet = ctx.snippet(path, start, end)
            found[key] = RawFinding(
                rule_id=rule_id,
                file_path=path,
                line_start=start,
                line_end=end,
                message=message,
                anchor=anchor_for(ctx, path, start, extra),
                evidence={"snippet": snippet, "sources": [source], **(detail or {})},
            )

        # Only Python targets with a syntax tree are analysed: a file that failed to parse
        # (or is not Python) is never reported as covered.
        covered = [p for p in ctx.target_files if p.endswith(".py") and p in ctx.index.trees]
        targets = set(covered)
        # Files a tool reported it could not analyse (see _bandit, _pylint and _mypy_output).
        unanalysed: set[str] = set()
        for path in covered:
            tree = ctx.index.trees[path]
            for hit in _ast_checks.check(tree):
                start, end = node_lines(hit.node)
                if hit.rule_id in ("CA-BUG-006",):
                    end = start  # report the def line, not the whole function
                add(hit.rule_id, path, start, end, hit.message, "ast", hit.extra, hit.detail)
            for lineno, message in _unresolved_imports(ctx, path):
                add("CA-BUG-009", path, lineno, lineno, message, "index")

        timeout = _time_limit(ctx)
        with fs.temporary_directory("codeaudit-static-") as config_dir:
            files = sorted(targets)
            tools: list[tuple[str, bool, Callable]] = [
                (
                    "bandit",
                    _any_enabled(ctx, set(BANDIT_RULES.values())),
                    lambda: _bandit(ctx.root, files, timeout, unanalysed),
                ),
                (
                    "detect-secrets",
                    ctx.rule_enabled("CA-SEC-004"),
                    lambda: _detect_secrets(ctx, files, timeout),
                ),
                (
                    "pylint",
                    _any_enabled(ctx, set(PYLINT_RULES.values())),
                    lambda: _pylint(ctx.root, files, config_dir, timeout, unanalysed),
                ),
                (
                    "mypy",
                    ctx.rule_enabled("CA-BUG-005"),
                    lambda: _mypy(ctx.root, files, config_dir, timeout, unanalysed),
                ),
            ]
            for name, enabled, tool in tools:
                if not enabled or not files:
                    continue
                timeout()  # fails before starting a tool once the scan is out of time
                for item in _read_output(name, tool):
                    add(*item)
                timeout()

        findings = [f for f in found.values() if f.file_path in targets]
        redaction.redact(ctx.index, {self.id: findings})
        # A file one of the tools could not analyse was not fully analysed. It is left out of
        # the covered files, so Module 7 records it SKIPPED and Module 13 never marks its
        # findings Fixed. What was found in it is still reported.
        return AnalyserResult(findings, [p for p in covered if p not in unanalysed])


STATIC_RULES = frozenset(r.id for r in RULES if r.analyser == "STATIC")


def _add_source(evidence: dict, source: str) -> None:
    """Record that one more detector found this finding. evidence["sources"] names detection
    mechanisms ("ast", "bandit:B307"), not occurrences, so each is listed once, in the order
    first seen. A second occurrence of the same rule on the same line is already part of the
    one finding for that line and adds no new source."""
    sources = evidence.setdefault("sources", [])
    if source not in sources:
        sources.append(source)


def _validate(rule_id: str, path: str, start: int | None, end: int | None, message: str) -> None:
    """Every finding carries a canonical STATIC rule ID, a file, a valid line range and a
    message. A violation is a defect in Module 8 itself, so the run fails rather than store a
    malformed finding."""
    if rule_id not in STATIC_RULES:
        raise ValueError(f"{rule_id!r} is not a STATIC rule ID")
    if not path:
        raise ValueError(f"{rule_id} finding has no file path")
    if start is not None and start < 1:
        raise ValueError(f"{rule_id} finding in {path} has line {start}")
    if end is not None and (start is None or end < start):
        raise ValueError(f"{rule_id} finding in {path} has lines {start} to {end}")
    if not message:
        raise ValueError(f"{rule_id} finding in {path} has no message")


def _time_limit(ctx: AnalysisContext) -> Callable[[], int]:
    """A function giving the time limit for the next tool call, in seconds.

    Each call gets at most TOOL_TIMEOUT_SECONDS, and never more than the scan has left before
    its deadline (GAP 6). Once the deadline has passed it raises ToolError, so STATIC is
    recorded as failed and none of its partial results are used.
    """

    def remaining() -> int:
        if ctx.deadline is None:
            return TOOL_TIMEOUT_SECONDS
        left = int(ctx.deadline - time.monotonic())
        if left <= 0:
            raise ToolError("Scan deadline exceeded")
        return min(TOOL_TIMEOUT_SECONDS, left)

    return remaining


def _json_report(out: str, name: str, kind: type, key: str | None = None, value=None):
    """The JSON document a tool printed. Bandit, detect-secrets and Pylint always print one,
    even when they find nothing, so empty output or a document of another shape means the
    tool did not run properly (for example, it crashed with an exit code that is otherwise
    accepted). Treating that as "nothing found" would mark findings Fixed, so it is a
    ToolError, which names only the tool."""
    if not out.strip():
        raise ToolError(f"{name} returned no output")
    data = json.loads(out)
    if not isinstance(data, kind) or (key is not None and not isinstance(data.get(key), value)):
        raise ToolError(f"{name} returned output CodeAudit could not read")
    return data


def _read_output(name: str, tool: Callable) -> list[tuple]:
    """Every result of one tool, or ToolError if its output is not what CodeAudit expects
    (not JSON, or a result without a field it needs). The error names only the tool and the
    kind of problem, never the output, which can quote analysed source code. STATIC then
    fails as a whole, as for any other tool failure, so no partial result is used."""
    try:
        return list(tool())
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as exc:
        raise ToolError(f"{name} returned output CodeAudit could not read") from exc


def _any_enabled(ctx: AnalysisContext, rules: set[str]) -> bool:
    return any(ctx.rule_enabled(r) for r in rules)


def _unresolved_imports(ctx: AnalysisContext, path: str) -> list[tuple[int, str]]:
    """Imports of a module inside one of the repository's own packages that does not exist."""
    module = ctx.index.by_path[path]
    packages = {
        m.split(".")[0] for m, info in ctx.index.modules.items() if "." in m or info.is_package
    }
    out = []
    for imp in module.imports:
        if not imp.module or imp.module.split(".")[0] not in packages:
            continue
        if imp.module in ctx.index.modules:
            continue
        # `from pkg import name` where pkg exists is fine (name may be any symbol).
        parent = imp.module.rsplit(".", 1)[0] if "." in imp.module else None
        if parent and parent in ctx.index.modules:
            parent_info = ctx.index.modules[parent]
            if imp.module.rsplit(".", 1)[1] in parent_info.symbols:
                continue
        out.append(
            (imp.lineno, f"Import of {imp.module}, which does not exist in this repository.")
        )
    # `from pkg.mod import name` where pkg.mod exists but binds no such name at top level.
    for imp in module.imports:
        if imp.level and not imp.module:
            continue
        target = ctx.index.modules.get(imp.module)
        if target is None or not imp.names or imp.type_only:
            continue
        bound = _top_level_names(ctx.index.trees.get(target.path))
        if bound is None:
            continue  # star import or module __getattr__: any name may exist
        for name in imp.names:
            if name not in bound and f"{imp.module}.{name}" not in ctx.index.modules:
                out.append(
                    (
                        imp.lineno,
                        f"Import of {name} from {imp.module}, which defines no such name.",
                    )
                )
    return out


def _top_level_names(tree: ast.Module | None) -> set[str] | None:
    """Names a module binds at top level (also inside if, try, with and loops), or None when
    it cannot be known statically."""
    if tree is None:
        return None
    names: set[str] = set()

    def targets(node: ast.AST) -> None:
        for n in ast.walk(node):
            if isinstance(n, ast.Name):
                names.add(n.id)

    stack = list(tree.body)
    while stack:
        stmt = stack.pop()
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if stmt.name == "__getattr__":
                return None
            names.add(stmt.name)
            continue
        if isinstance(stmt, ast.Assign):
            for t in stmt.targets:
                targets(t)
        elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor)):
            targets(stmt.target)
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                if item.optional_vars is not None:
                    targets(item.optional_vars)
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(stmt, ast.ImportFrom):
            for alias in stmt.names:
                if alias.name == "*":
                    return None
                names.add(alias.asname or alias.name)
        for n in ast.walk(stmt):
            if isinstance(n, ast.NamedExpr):
                names.add(n.target.id)
        for attr in ("body", "orelse", "finalbody"):
            stack.extend(getattr(stmt, attr, []))
        for handler in getattr(stmt, "handlers", []):
            if handler.name:
                names.add(handler.name)
            stack.extend(handler.body)
        for case in getattr(stmt, "cases", []):
            stack.extend(case.body)
    return names


def _bandit(root: Path, files: list[str], timeout: Callable[[], int], unanalysed: set[str]):
    for batch in chunks(files):
        out = run_module("bandit", ["-f", "json", "-q", *batch], root, timeout=timeout())
        data = _json_report(out, "bandit", dict, "results", list)
        # Bandit 1.9.4 lists every file it skipped under "errors" (its own parser failed, the
        # file could not be read, or one of its checks raised) and still exits 0, or 1 when
        # another file had issues. Those files were not analysed by Bandit. The reason is
        # not kept: it may quote the file.
        errors = data.get("errors")
        if not isinstance(errors, list):
            raise ToolError("bandit returned output CodeAudit could not read")
        given = set(batch)
        for error in errors:
            path = error.get("filename") if isinstance(error, dict) else None
            if not isinstance(path, str) or path.removeprefix("./") not in given:
                raise ToolError("bandit returned output CodeAudit could not read")
            unanalysed.add(path.removeprefix("./"))
        for r in data["results"]:
            rule = BANDIT_RULES.get(r.get("test_id", ""))
            if not rule:
                continue
            lines = r.get("line_range") or [r["line_number"]]
            yield (
                rule,
                r["filename"].removeprefix("./"),
                r["line_number"],
                max(lines),
                r["issue_text"],
                f"bandit:{r['test_id']}",
            )


def _detect_secrets(ctx: AnalysisContext, files: list[str], timeout: Callable[[], int]):
    for batch in chunks(files):
        # --no-verify: detect-secrets would otherwise send some secrets it finds (Slack,
        # Stripe and others) to the provider's API to check them. Nothing leaves the server.
        out = run_module(
            "detect_secrets",
            ["scan", "--no-verify", *batch],
            ctx.root,
            ok_codes=(0,),
            timeout=timeout(),
        )
        data = _json_report(out, "detect-secrets", dict, "results", dict)
        for path, secrets in data["results"].items():
            for s in secrets:
                line = s["line_number"]
                if s["type"] in ENTROPY_TYPES:
                    text = ctx.line(path, line).lower()
                    if not any(n in text for n in _ast_checks.SECRET_NAMES):
                        continue
                yield (
                    "CA-SEC-004",
                    path.removeprefix("./"),
                    line,
                    line,
                    f"Possible hardcoded secret ({s['type']}).",
                    "detect-secrets",
                )


# Pylint messages meaning a file could not be analysed at all: syntax-error (Pylint's own
# parser failed, for example on a coding cookie it rejects), fatal, astroid-error and
# parse-error. They are reported with an accepted exit code.
PYLINT_UNANALYSED = {"E0001", "F0001", "F0002", "F0010"}


def _pylint(
    root: Path,
    files: list[str],
    config_dir: Path,
    timeout: Callable[[], int],
    unanalysed: set[str],
):
    rcfile = empty_config(config_dir, "pylintrc")
    for batch in chunks(files):
        out = run_module(
            "pylint",
            [
                f"--rcfile={rcfile}",
                "--disable=all",
                f"--enable={','.join(PYLINT_RULES)}",
                "--output-format=json",
                "--persistent=n",
                "--score=n",
                *batch,
            ],
            root,
            # Pylint's exit status is a bit mask of message kinds; 32 means a usage error.
            ok_codes=tuple(c for c in range(64) if not c & 32),
            timeout=timeout(),
        )
        given = set(batch)
        for m in _json_report(out, "pylint", list):
            if m.get("message-id") in PYLINT_UNANALYSED:
                if m.get("path") not in given:
                    raise ToolError("pylint returned output CodeAudit could not read")
                unanalysed.add(m["path"])
                continue
            rule = PYLINT_RULES.get(m.get("message-id", ""))
            if rule:
                yield (
                    rule,
                    m["path"],
                    m["line"],
                    m.get("endLine") or m["line"],
                    m["message"],
                    f"pylint:{m['symbol']}",
                    m.get("obj", ""),
                )


def _mypy_module(root: Path, rel: str) -> str:
    """The module name mypy derives for a file: its stem plus every enclosing package."""
    path = root / rel
    names = [] if path.name == "__init__.py" else [path.stem]
    directory = path.parent
    while directory != root and fs.exists(directory / "__init__.py"):
        names.insert(0, directory.name)
        directory = directory.parent
    return ".".join(names)


def _mypy_groups(root: Path, files: list[str]) -> list[list[str]]:
    """Split files so that no group has two files mypy would give the same module name."""
    by_name: dict[str, list[str]] = defaultdict(list)
    for f in files:
        by_name[_mypy_module(root, f)].append(f)
    groups: list[list[str]] = []
    for same in by_name.values():
        for i, f in enumerate(same):
            while len(groups) <= i:
                groups.append([])
            groups[i].append(f)
    return groups


def _run_mypy(root: Path, group: list[str], config: Path, timeout: Callable[[], int]) -> str:
    return run_module(
        "mypy",
        [
            "--config-file",
            str(config),
            "-O",
            "json",
            "--ignore-missing-imports",
            "--follow-imports=silent",
            "--explicit-package-bases",
            "--check-untyped-defs",
            "--no-incremental",
            "--cache-dir=/dev/null",
            *group,
        ],
        root,
        timeout=timeout(),
        # mypy exits 1 only after printing its errors; 1 with no output is a crash.
        output_required_on=(1,),
    )


# mypy exits 2 on a blocking error that stops the whole run: a folder with __init__.py whose
# name is not a valid package name, or a file found under two module names.
MYPY_BLOCKING = 2


def _mypy_output(
    root: Path, group: list[str], config: Path, timeout: Callable[[], int], unanalysed: set[str]
) -> str:
    """mypy's output for the group. On a blocking error the group is split in halves until the
    files that cause it are alone; those files are left unanalysed by mypy, the rest are not."""
    try:
        return _run_mypy(root, group, config, timeout)
    except ToolError as exc:
        if exc.returncode != MYPY_BLOCKING:
            raise
        if len(group) == 1:
            unanalysed.add(group[0])
            return ""
    half = len(group) // 2
    return "\n".join(
        _mypy_output(root, part, config, timeout, unanalysed)
        for part in (group[:half], group[half:])
    )


def _mypy(
    root: Path,
    files: list[str],
    config_dir: Path,
    timeout: Callable[[], int],
    unanalysed: set[str],
):
    config = write_config(config_dir, "mypy.ini", "[mypy]\n")
    for group in _mypy_groups(root, files):
        out = _mypy_output(root, group, config, timeout, unanalysed)
        for line in out.splitlines():
            if not line.startswith("{"):
                continue
            m = json.loads(line)
            if m.get("severity") == "error" and m.get("code") in MYPY_CODES:
                yield (
                    "CA-BUG-005",
                    m["file"],
                    m["line"],
                    m.get("end_line") or m["line"],
                    m["message"],
                    f"mypy:{m['code']}",
                )
