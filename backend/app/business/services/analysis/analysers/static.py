"""Static Analysis module (Module 8, FR13): security, bug and reliability rules.

Combines checks written against the ast with Bandit and detect-secrets (security), Pylint
(undefined names, attributes and call arguments) and mypy (type mismatches). Third-party tools
run as separate processes on the snapshot; see app.persistence.static_tools.runner.
"""

import json
import re
import tempfile
from collections import defaultdict
from pathlib import Path

from app.business.rules.registry import register
from app.business.services.analysis.analysers import _ast_checks
from app.business.services.analysis.base import (
    Analyser,
    AnalyserResult,
    AnalysisContext,
    RawFinding,
    anchor_for,
    node_lines,
)
from app.persistence.static_tools.runner import chunks, empty_config, run_module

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
# B311 (random) and B105-B107 (password strings) are noisy, so they need medium confidence.
NOISY_BANDIT = {"B311", "B105", "B106", "B107"}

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
STRING_RE = re.compile(r"""(['"])(?:\\.|(?!\1).)*\1""")


def _redact(code: str) -> str:
    return STRING_RE.sub(lambda m: f"{m.group(1)}***{m.group(1)}", code)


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
            if not ctx.rule_enabled(rule_id):
                return
            key = (rule_id, path, start)
            if key in found:
                found[key].evidence.setdefault("sources", []).append(source)
                return
            snippet = ctx.snippet(path, start, end)
            if rule_id == "CA-SEC-004" and snippet:
                snippet["code"] = _redact(snippet["code"])
            found[key] = RawFinding(
                rule_id=rule_id,
                file_path=path,
                line_start=start,
                line_end=end,
                message=message,
                anchor=anchor_for(ctx, path, start, extra),
                evidence={"snippet": snippet, "sources": [source], **(detail or {})},
            )

        targets = set(ctx.target_files)
        for path in ctx.target_files:
            tree = ctx.index.trees.get(path)
            if tree is None:
                continue
            for hit in _ast_checks.check(tree):
                start, end = node_lines(hit.node)
                if hit.rule_id in ("CA-BUG-006",):
                    end = start  # report the def line, not the whole function
                add(hit.rule_id, path, start, end, hit.message, "ast", hit.extra)
            for lineno, message in _unresolved_imports(ctx, path):
                add("CA-BUG-009", path, lineno, lineno, message, "index")

        with tempfile.TemporaryDirectory(prefix="codeaudit-static-") as tmp:
            config_dir = Path(tmp)
            files = sorted(targets)
            if _any_enabled(ctx, set(BANDIT_RULES.values())):
                for item in _bandit(ctx.root, files):
                    add(*item)
            if ctx.rule_enabled("CA-SEC-004"):
                for item in _detect_secrets(ctx, files):
                    add(*item)
            if _any_enabled(ctx, set(PYLINT_RULES.values())):
                for item in _pylint(ctx.root, files, config_dir):
                    add(*item)
            if ctx.rule_enabled("CA-BUG-005"):
                for item in _mypy(ctx.root, files, config_dir):
                    add(*item)

        findings = [f for f in found.values() if f.file_path in targets]
        return AnalyserResult(findings, list(ctx.target_files))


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
    return out


def _bandit(root: Path, files: list[str]):
    for batch in chunks(files):
        out = run_module("bandit", ["-f", "json", "-q", *batch], root)
        data = json.loads(out or "{}")
        for r in data.get("results", []):
            rule = BANDIT_RULES.get(r.get("test_id", ""))
            if not rule:
                continue
            if r["test_id"] in NOISY_BANDIT and r.get("issue_confidence") == "LOW":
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


def _detect_secrets(ctx: AnalysisContext, files: list[str]):
    for batch in chunks(files):
        out = run_module("detect_secrets", ["scan", *batch], ctx.root, ok_codes=(0,))
        data = json.loads(out or "{}")
        for path, secrets in data.get("results", {}).items():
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


def _pylint(root: Path, files: list[str], config_dir: Path):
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
        )
        for m in json.loads(out or "[]"):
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
    while directory != root and (directory / "__init__.py").exists():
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


def _mypy(root: Path, files: list[str], config_dir: Path):
    config = config_dir / "mypy.ini"
    config.write_text("[mypy]\n")
    for group in _mypy_groups(root, files):
        out = run_module(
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
        )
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


register(StaticAnalyser())
