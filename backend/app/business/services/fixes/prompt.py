"""The fix prompt and the parsing of the provider's answer (FR18.1, FR18.2, E9.4)."""

import ast
import json
import re
from dataclasses import dataclass

from app.business.services.fixes.context import FixContext
from app.business.services.fixes.edits import apply_edit, unified_diff

MAX_OUTPUT_TOKENS = 16000
UNUSABLE = "No usable fix was returned."

SYSTEM = """You fix one problem reported by CodeAudit, a static analyser for Python.
You receive the finding's evidence and a bounded part of one file. Rewrite only the EDITABLE \
REGION so that the reported problem is resolved without changing what the code is meant to do.

Rules:
- Return the complete new text of the editable region, with the same indentation as the \
original lines and without line numbers.
- Do not change code outside the region. If the fix needs a new import, list it in <imports>; \
it is added to the top of the file.
- Keep the change as small as possible, keep public names and signatures, and do not add \
comments that only describe the change.
- Placeholders like "__CODEAUDIT_SECRET_1__" stand for string literals that were hidden from \
you. Keep a placeholder where the original value must stay; remove it where the value must go.
- If the problem cannot be fixed safely inside the region, answer only \
<no_fix>short reason</no_fix>.

Answer in exactly this format:
<explanation>One to three sentences on why this change fixes the problem.</explanation>
<imports>
one import statement per line, or nothing
</imports>
<code>
the complete new editable region
</code>"""


def build_prompt(ctx: FixContext) -> str:
    parts = ["FINDING", json.dumps(ctx.evidence, indent=2, default=str), ""]
    if ctx.imports:
        parts += [f"IMPORTS AT THE TOP OF {ctx.path} (read-only)", ctx.imports, ""]
    for d in ctx.definitions:
        parts += [f"DEFINITION OF {d.name} ({d.path}:{d.start_line}, read-only)", d.code, ""]
    width = len(str(ctx.region_end))
    numbered = [
        f"{str(ctx.region_start + i).rjust(width)} | {line}"
        for i, line in enumerate(ctx.region_lines)
    ]
    parts += [
        f"EDITABLE REGION: {ctx.path} lines {ctx.region_start}-{ctx.region_end}",
        "\n".join(numbered),
    ]
    return "\n".join(parts)


class UnusableResponse(Exception):
    pass


@dataclass
class ParsedFix:
    explanation: str
    edit: dict
    diff: str


def _tag(text: str, name: str) -> str | None:
    m = re.search(rf"<{name}>(.*?)</{name}>", text, re.S)
    return m.group(1) if m else None


def _clean_code(code: str) -> list[str]:
    code = code.strip("\n")
    fence = re.match(r"^\s*```[a-zA-Z0-9]*\n(.*?)\n\s*```\s*$", code, re.S)
    if fence:
        code = fence.group(1)
    lines = code.split("\n")
    # Some models copy the line numbers; remove them when every line has one.
    if lines and all(re.match(r"^\s*\d+ \| ?", ln) for ln in lines if ln.strip()):
        lines = [re.sub(r"^\s*\d+ \| ?", "", ln, count=1) for ln in lines]
    return [ln.rstrip() for ln in lines]


def _restore_secrets(lines: list[str], secrets: dict[str, str]) -> list[str]:
    out = []
    for line in lines:
        for key, literal in secrets.items():
            line = re.sub(rf"""["']{key}["']""", lambda _m, lit=literal: lit, line)
            line = line.replace(key, literal)
        out.append(line)
    return out


def _imports(block: str | None) -> list[str]:
    out = []
    for raw in (block or "").strip("\n").split("\n"):
        line = raw.strip()
        if not line or line.startswith("```"):
            continue
        try:
            tree = ast.parse(line)
        except SyntaxError as exc:
            raise UnusableResponse(f"{UNUSABLE} An import line is not valid Python.") from exc
        if len(tree.body) != 1 or not isinstance(tree.body[0], ast.Import | ast.ImportFrom):
            raise UnusableResponse(f"{UNUSABLE} The imports section contains other code.")
        out.append(line)
    return out


def parse_response(text: str, ctx: FixContext, source: str) -> ParsedFix:
    no_fix = _tag(text, "no_fix")
    code = _tag(text, "code")
    if no_fix is not None and code is None:
        reason = no_fix.strip()
        raise UnusableResponse(f"{UNUSABLE} {reason}" if reason else UNUSABLE)
    explanation = (_tag(text, "explanation") or "").strip()
    if code is None or not explanation:
        raise UnusableResponse(UNUSABLE)
    new_lines = _restore_secrets(_clean_code(code), ctx.secrets)
    imports = _imports(_tag(text, "imports"))
    existing = set(line.strip() for line in source.splitlines())
    imports = [i for i in imports if i not in existing]
    if new_lines == [ln.rstrip() for ln in ctx.original_region] and not imports:
        raise UnusableResponse(f"{UNUSABLE} The suggestion did not change the code.")
    if any(key in line for line in new_lines for key in ctx.secrets):
        raise UnusableResponse(UNUSABLE)
    edit = {
        "file": ctx.path,
        "start_line": ctx.region_start,
        "end_line": ctx.region_end,
        "replacement": "\n".join(new_lines),
        "imports": imports,
        "import_after_line": ctx.import_after_line,
    }
    new_source = apply_edit(source, edit)
    try:
        ast.parse(new_source)
    except SyntaxError as exc:
        raise UnusableResponse(f"{UNUSABLE} The suggested code is not valid Python.") from exc
    diff = unified_diff(ctx.path, source, new_source)
    if not diff:
        raise UnusableResponse(f"{UNUSABLE} The suggestion did not change the code.")
    return ParsedFix(explanation[:2000], edit, diff)
