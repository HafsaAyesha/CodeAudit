"""The one redaction boundary for analyser output (SEC-1, FR13.5, FR17.7, FR17.8).

Every analyser result passes through redact() before it is aggregated, fingerprinted, stored,
returned by the API, exported or posted to GitHub. A hardcoded secret must not survive in any
of those places, so redaction covers every text field of a finding, not only the snippet:

* message (Bandit's B105 text, for example, quotes the password it found);
* anchor, which feeds the fingerprint (only its hash is stored, but a hash of a short password
  can be guessed);
* evidence, recursively: snippet code, flow, by-analyser copies and any other string.

Secret locations are the lines reported as CA-SEC-004 by any analyser in this run, plus the
lines where a string literal is assigned, passed or defaulted to a secret-looking name. The
second source means redaction still works when CA-SEC-004 or Module 8 is switched off.

On a secret line every string literal becomes "***"; a line with a secret but no literal (in
a comment, for example) is hidden completely. Each secret value found on those lines is also
replaced wherever else it appears in the finding.
"""

import ast
import re
from collections import defaultdict
from collections.abc import Iterable

from app.business.services.analysis.analysers._ast_checks import possible_secrets
from app.business.services.analysis.base import RawFinding
from app.business.services.analysis.index import RepositoryIndex

MASK = "***"
HIDDEN_LINE = "*** line hidden: possible secret ***"
SECRET_RULE = "CA-SEC-004"
STRING_RE = re.compile(
    r"""(?P<prefix>[rbuRBUfF]{0,2})(?P<q>'''|\"\"\"|'|")(?:\\.|(?!(?P=q)).)*(?P=q)"""
)
MIN_SECRET_LENGTH = 4


def mask_strings(text: str) -> str:
    """Replace every quoted string in text with "***" (keeping the quotes)."""
    return STRING_RE.sub(lambda m: f"{m.group('prefix')}{m.group('q')}{MASK}{m.group('q')}", text)


def _mask_line(line: str) -> str:
    masked = mask_strings(line)
    if masked != line:
        return masked
    indent = line[: len(line) - len(line.lstrip())]
    return f"{indent}{HIDDEN_LINE}"


def secret_lines(index: RepositoryIndex, findings: Iterable[RawFinding]) -> dict[str, set[int]]:
    lines: dict[str, set[int]] = defaultdict(set)
    for f in findings:
        if f.rule_id == SECRET_RULE and f.line_start:
            lines[f.file_path].update(range(f.line_start, (f.line_end or f.line_start) + 1))
    for path, tree in index.trees.items():
        for node in possible_secrets(tree):
            lines[path].update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    # A multi-line string that starts on a secret line (a private key block) is secret on
    # every line it spans.
    for path, found in lines.items():
        tree = index.trees.get(path)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, (str, bytes))
                and node.lineno in found
            ):
                found.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return lines


def _secret_values(index: RepositoryIndex, path: str, lines: set[int]) -> list[str]:
    """The text of every string literal on the secret lines, and the bare text of secret
    lines without one, longest first so a longer secret is replaced before its parts."""
    values: set[str] = set()
    tree = index.trees.get(path)
    covered: set[int] = set()
    if tree is not None:
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, (str, bytes))
                and node.lineno in lines
            ):
                text = (
                    node.value
                    if isinstance(node.value, str)
                    else node.value.decode(errors="replace")
                )
                if len(text) >= MIN_SECRET_LENGTH:
                    values.add(text)
                covered.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    source = index.sources.get(path, "").splitlines()
    for n in lines - covered:
        if 0 < n <= len(source) and len(source[n - 1].strip()) >= MIN_SECRET_LENGTH:
            values.add(source[n - 1].strip())
    return sorted(values, key=len, reverse=True)


def _scrub(value: object, secrets: list[str]) -> object:
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, MASK)
        return value
    if isinstance(value, dict):
        return {k: _scrub(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, secrets) for v in value]
    return value


def _mask_snippets(value: object, lines: set[int]) -> object:
    """Mask the secret lines of every {start_line, code} snippet inside evidence."""
    if isinstance(value, dict):
        out = {k: _mask_snippets(v, lines) for k, v in value.items()}
        if isinstance(out.get("code"), str) and isinstance(out.get("start_line"), int):
            code = out["code"].split("\n")
            first = out["start_line"]
            out["code"] = "\n".join(
                _mask_line(text) if first + i in lines else text for i, text in enumerate(code)
            )
        return out
    if isinstance(value, list):
        return [_mask_snippets(v, lines) for v in value]
    return value


def redact_finding(finding: RawFinding, lines: set[int], secrets: list[str]) -> None:
    own = set(range(finding.line_start or 0, (finding.line_end or finding.line_start or 0) + 1))
    on_secret = bool(own & lines) or finding.rule_id == SECRET_RULE
    finding.evidence = _scrub(_mask_snippets(finding.evidence, lines), secrets)  # type: ignore[assignment]
    finding.message = _scrub(finding.message, secrets)  # type: ignore[assignment]
    finding.anchor = _scrub(finding.anchor, secrets)  # type: ignore[assignment]
    if on_secret:
        finding.message = mask_strings(finding.message)
        finding.anchor = mask_strings(finding.anchor)


def redact(index: RepositoryIndex, results: dict[str, list[RawFinding]]) -> None:
    """Redact every finding of every analyser in place."""
    every = [f for findings in results.values() for f in findings]
    by_file = secret_lines(index, every)
    values: dict[str, list[str]] = {}
    for f in every:
        lines = by_file.get(f.file_path, set())
        if f.file_path not in values:
            values[f.file_path] = _secret_values(index, f.file_path, lines) if lines else []
        redact_finding(f, lines, values[f.file_path])
