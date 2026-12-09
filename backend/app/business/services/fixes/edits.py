"""Applying a fix suggestion's edit to a file and rendering it as a unified diff.

An edit replaces lines [start_line, end_line] of one file and may add import lines after
`import_after_line`. Validation (M9) applies the same edits, so both use this module.
"""

import difflib


def apply_edit(source: str, edit: dict) -> str:
    had_newline = source.endswith("\n")
    lines = source.split("\n")
    if had_newline:
        lines = lines[:-1]
    start, end = edit["start_line"], edit["end_line"]
    replacement = edit["replacement"]
    block = replacement.split("\n") if replacement else []
    result = lines[: start - 1] + block + lines[end:]
    imports = edit.get("imports") or []
    if imports:
        # The import block is above the region, so its line numbers are unchanged.
        after = min(edit.get("import_after_line", 0), len(result))
        result = result[:after] + list(imports) + result[after:]
    return "\n".join(result) + ("\n" if had_newline else "")


def unified_diff(path: str, before: str, after: str) -> str:
    out: list[str] = []
    for line in difflib.unified_diff(
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        n=3,
    ):
        if line.endswith("\n"):
            out.append(line)
        else:
            out.append(line + "\n\\ No newline at end of file\n")
    return "".join(out)
