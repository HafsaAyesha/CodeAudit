"""Applying several fix suggestions to one file together (FR9.7, FR18.4, FR18.7).

Validation and delivery both build the changed files with this module, so what is validated
is exactly what is delivered.
"""

import ast
from dataclasses import dataclass, field

from app.business.services.fixes.edits import unified_diff

OVERLAP_MESSAGE = "These fixes change the same lines."


class ApplyError(Exception):
    """An edit cannot be applied to the scanned code (E9.10)."""


def overlaps(a: dict, b: dict) -> bool:
    return (
        a["file"] == b["file"]
        and a["start_line"] <= b["end_line"]
        and b["start_line"] <= a["end_line"]
    )


@dataclass
class FileChange:
    path: str
    before: str
    after: str
    # Changed line ranges in the new file, by fix id (FR9.12 attribution).
    ranges: dict[int, tuple[int, int]] = field(default_factory=dict)
    import_lines: tuple[int, int] | None = None  # inserted import lines, if any
    import_fixes: list[int] = field(default_factory=list)

    @property
    def diff(self) -> str:
        return unified_diff(self.path, self.before, self.after)

    def owners(self, line: int | None) -> list[int]:
        if line is None:
            return []
        out = [fid for fid, (lo, hi) in self.ranges.items() if lo <= line <= hi]
        if self.import_lines and self.import_lines[0] <= line <= self.import_lines[1]:
            out += [f for f in self.import_fixes if f not in out]
        return out


def apply_to_file(path: str, source: str, fixes: list[tuple[int, dict]]) -> FileChange:
    """fixes: (fix id, edit). Edits must not overlap. Raises ApplyError."""
    had_newline = source.endswith("\n")
    lines = source.split("\n")
    if had_newline:
        lines = lines[:-1]
    ordered = sorted(fixes, key=lambda f: f[1]["start_line"])
    for (_, a), (_, b) in zip(ordered, ordered[1:], strict=False):
        if overlaps(a, b):
            raise ApplyError(OVERLAP_MESSAGE)
    for _, e in ordered:
        if not 1 <= e["start_line"] <= e["end_line"] <= len(lines):
            raise ApplyError("The fix could not be applied to the scanned code.")

    existing = {ln.strip() for ln in lines}
    imports: list[str] = []
    import_fixes: list[int] = []
    for fid, e in ordered:
        new = [i for i in e.get("imports") or [] if i not in existing and i not in imports]
        if new:
            imports += new
            import_fixes.append(fid)
    after_line = min(
        (e.get("import_after_line", 0) for _, e in ordered if e.get("imports")), default=0
    )

    result: list[str] = []
    ranges: dict[int, tuple[int, int]] = {}
    cursor = 1  # next original line to copy
    inserted = False
    import_range: tuple[int, int] | None = None

    for fid, e in ordered:
        start, end = e["start_line"], e["end_line"]
        block = e["replacement"].split("\n") if e["replacement"] else []
        if imports and not inserted and after_line < start:
            result.extend(lines[cursor - 1 : after_line])
            cursor = max(cursor, after_line + 1)
            first = len(result) + 1
            result.extend(imports)
            import_range = (first, len(result))
            inserted = True
        result.extend(lines[cursor - 1 : start - 1])
        first = len(result) + 1
        result.extend(block)
        ranges[fid] = (first, max(first, len(result)))
        cursor = end + 1
    if imports and not inserted:
        result.extend(lines[cursor - 1 : after_line])
        cursor = max(cursor, after_line + 1)
        first = len(result) + 1
        result.extend(imports)
        import_range = (first, len(result))
        inserted = True
    result.extend(lines[cursor - 1 :])
    after = "\n".join(result) + ("\n" if had_newline else "")
    try:
        ast.parse(after)
    except SyntaxError as exc:
        raise ApplyError(
            "Together with the other selected fixes, this file is no longer valid Python."
        ) from exc
    return FileChange(
        path,
        source,
        after,
        ranges,
        import_range,
        import_fixes,
    )
