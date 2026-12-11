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
import traceback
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
# A word in a secret line's comment long enough to be a token or key (not "deploy", "token").
COMMENT_WORD_RE = re.compile(r"[^\s'\"`,;()\[\]{}<>]{12,}")


def mask_strings(text: str) -> str:
    """Replace every quoted string in text with "***" (keeping the quotes)."""
    return STRING_RE.sub(lambda m: f"{m.group('prefix')}{m.group('q')}{MASK}{m.group('q')}", text)


def frames(exc: BaseException) -> str:
    """The stack of a failure for a log line, naming the exception type but never repeating
    its message, which may quote source code the boundary has not seen."""
    return f"\n{type(exc).__name__} at:\n" + "".join(traceback.format_tb(exc.__traceback__))


def redact_text(index: RepositoryIndex | None, text: str) -> str:
    """Error text (a tool error, an analyser or scan crash) made safe to log or store: every
    quoted string is masked, and so is every value the AST detector identifies as a secret
    anywhere in the repository, quoted or not."""
    text = mask_strings(text)
    if index is None:
        return text
    secrets: set[str] = set()
    for path, tree in index.trees.items():
        lines = {
            n
            for node in possible_secrets(tree)
            for n in range(node.lineno, (node.end_lineno or node.lineno) + 1)
        }
        secrets.update(_secret_values(index, path, lines))
    return str(_scrub(text, sorted(secrets, key=len, reverse=True)))


def _mask_line(line: str, has_literal: bool) -> str:
    """A secret line made safe to show.

    A line on which the AST has a string literal that starts and ends there keeps its shape:
    every literal becomes "***" and any trailing comment becomes "# ***", since a token in
    the comment would not be a literal. Every other secret line (a comment, a line inside a
    multi-line string such as a key block) is hidden completely. Deciding by the AST, not by
    whether masking changed the text, keeps redaction idempotent (STATIC redacts its own
    results and the scan redacts them again) and stops an apostrophe pair in a comment from
    passing for a literal."""
    if has_literal and STRING_RE.search(line):
        masked = mask_strings(line)
        if "#" in masked:  # literals are masked, so any "#" left starts a comment
            masked = masked[: masked.index("#")] + "# " + MASK
        return masked
    indent = line[: len(line) - len(line.lstrip())]
    return f"{indent}{HIDDEN_LINE}"


def _literal_lines(index: RepositoryIndex, path: str) -> set[int]:
    """Lines spanned by a string literal in the file's AST."""
    tree = index.trees.get(path)
    if tree is None:
        return set()
    return {
        n
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes))
        for n in range(node.lineno, (node.end_lineno or node.lineno) + 1)
    }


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
    # detect-secrets reports a value once per file, and a token in a comment is no literal, so
    # each long word in the comment of a secret line is a value too: masked wherever else it
    # appears (another line, the anchor).
    for n in lines:
        if 0 < n <= len(source):
            masked = mask_strings(source[n - 1])
            comment = masked[masked.index("#") + 1 :] if "#" in masked else ""
            if n not in covered:
                comment = masked
            values.update(w for w in COMMENT_WORD_RE.findall(comment) if MASK not in w)
    return sorted(values, key=len, reverse=True)


def _scrub(value: object, secrets: list[str]) -> object:
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, MASK)
        return value
    if isinstance(value, dict):
        # "sources" names the tools ("detect-secrets", "bandit:B105"), never source text; a
        # literal such as "secret" must not turn it into "detect-***s".
        return {k: v if k == "sources" else _scrub(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, secrets) for v in value]
    return value


def _mask_snippets(value: object, lines: set[int], literal: set[int]) -> object:
    """Mask the secret lines of every {start_line, code} snippet inside evidence."""
    if isinstance(value, dict):
        out = {k: _mask_snippets(v, lines, literal) for k, v in value.items()}
        if isinstance(out.get("code"), str) and isinstance(out.get("start_line"), int):
            code = out["code"].split("\n")
            first = out["start_line"]
            out["code"] = "\n".join(
                _mask_line(text, first + i in literal) if first + i in lines else text
                for i, text in enumerate(code)
            )
        return out
    if isinstance(value, list):
        return [_mask_snippets(v, lines, literal) for v in value]
    return value


def redact_finding(
    finding: RawFinding, lines: set[int], secrets: list[str], literal: set[int]
) -> None:
    own = set(range(finding.line_start or 0, (finding.line_end or finding.line_start or 0) + 1))
    on_secret = bool(own & lines) or finding.rule_id == SECRET_RULE
    finding.evidence = _scrub(_mask_snippets(finding.evidence, lines, literal), secrets)  # type: ignore[assignment]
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
    literal: dict[str, set[int]] = {}
    for f in every:
        lines = by_file.get(f.file_path, set())
        if f.file_path not in values:
            values[f.file_path] = _secret_values(index, f.file_path, lines) if lines else []
            literal[f.file_path] = _literal_lines(index, f.file_path) if lines else set()
        redact_finding(f, lines, values[f.file_path], literal[f.file_path])
