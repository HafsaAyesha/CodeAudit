"""Write the API reference from the FastAPI app (docs/api/openapi.json and reference.md).

    cd backend && uv run python scripts/export_api_docs.py

The Markdown lists every endpoint by tag with its description, parameters, request body and
responses; the JSON is the full OpenAPI document (also served live at /api/openapi.json).
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "docs" / "api"
METHODS = ("get", "post", "put", "patch", "delete")
TITLES = {"github": "GitHub", "ai": "AI fixes and delivery", "auth": "Authentication"}


def title(tag: str) -> str:
    return TITLES.get(tag, tag[:1].upper() + tag[1:])


def ref_name(schema: dict | None) -> str:
    if not schema:
        return ""
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[-1]
    if schema.get("type") == "array":
        return f"list of {ref_name(schema.get('items'))}"
    if "anyOf" in schema:
        return " or ".join(ref_name(s) or s.get("type", "") for s in schema["anyOf"])
    return schema.get("type", "")


def schema_fields(spec: dict, name: str) -> list[str]:
    schema = spec.get("components", {}).get("schemas", {}).get(name)
    if not schema or "properties" not in schema:
        return []
    required = set(schema.get("required", []))
    rows = []
    for field, prop in schema["properties"].items():
        kind = ref_name(prop) or prop.get("type", "")
        rows.append(f"`{field}`{'' if field in required else ' (optional)'}: {kind}")
    return rows


def main() -> None:
    spec = app.openapi()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "openapi.json").write_text(json.dumps(spec, indent=2) + "\n")

    by_tag: dict[str, list[tuple[str, str, dict]]] = {}
    for path, item in spec["paths"].items():
        for method in METHODS:
            if method in item:
                op = item[method]
                by_tag.setdefault((op.get("tags") or ["other"])[0], []).append((method, path, op))

    lines = [
        "# CodeAudit API reference",
        "",
        "Generated from the FastAPI application by `backend/scripts/export_api_docs.py`; do not",
        "edit by hand. The live OpenAPI document and an interactive explorer are served at",
        "`/api/openapi.json` and `/api/docs`.",
        "",
        "All endpoints are under `/api`. Authentication is a session cookie set by",
        "`POST /api/auth/login`. Errors use one shape:",
        '`{"detail": {"code": ..., "message": ..., "fields": {...}}}`.',
        "",
        "## Contents",
        "",
    ]
    for tag in by_tag:
        lines.append(f"- [{title(tag)}](#{title(tag).replace(' ', '-').lower()})")
    for tag, ops in by_tag.items():
        lines += ["", f"## {title(tag)}", ""]
        for method, path, op in ops:
            lines += [f"### `{method.upper()} {path}`", ""]
            desc = (op.get("description") or op.get("summary") or "").strip()
            if desc:
                lines += [desc, ""]
            params = op.get("parameters") or []
            if params:
                lines.append("Parameters: " + ", ".join(
                    f"`{p['name']}` ({p['in']}{'' if p.get('required') else ', optional'})"
                    for p in params
                ) + ".")  # fmt: skip
                lines.append("")
            body = op.get("requestBody", {}).get("content", {})
            for ctype, media in body.items():
                name = ref_name(media.get("schema"))
                lines.append(f"Request body ({ctype}): {name}")
                fields = schema_fields(spec, name)
                if fields:
                    lines += [""] + [f"- {f}" for f in fields]
                lines.append("")
            responses = []
            for code, resp in op.get("responses", {}).items():
                if code == "422" and resp.get("description") == "Validation Error":
                    continue
                schema = resp.get("content", {}).get("application/json", {}).get("schema")
                name = ref_name(schema)
                responses.append(f"`{code}`" + (f" {name}" if name else ""))
            if responses:
                lines += ["Responses: " + ", ".join(responses) + ".", ""]
    (OUT / "reference.md").write_text("\n".join(lines).rstrip() + "\n")
    print(f"Wrote {len(spec['paths'])} paths to {OUT}")


if __name__ == "__main__":
    main()
