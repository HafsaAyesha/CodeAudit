"""Layered architecture guard (CODEAUDIT_CONTEXT.md R3).

Every module under app/ belongs to one layer package. A module may import only
the packages its layer allows. Known violations in modules that have not been
moved onto the layers yet are listed in LEGACY and must be deleted from that list
when their module is refactored; a stale entry fails the test.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

ENGINES = {"analysis", "fixes", "ml", "llm"}

# layer package -> packages it may import (always including itself)
ALLOWED: dict[str, set[str]] = {
    "core": {"core"},
    "models": {"models", "core"},
    "integrations": {"integrations", "core"},
    "repositories": {"repositories", "models", "core"},
    **{e: ENGINES | {"repositories", "integrations", "models", "core"} for e in ENGINES},
    # services may enqueue worker tasks (function-local import of app.worker.tasks)
    "services": {"services", "worker", "repositories", "integrations", "models", "core"} | ENGINES,
    # schemas/projects and schemas/scans read the rule catalogue (analysis.rules)
    "schemas": {"schemas", "services", "models", "core", "analysis"},
    "api": {"api", "schemas", "services", "models", "core"},
    "worker": {"worker", "services", "models", "core"} | ENGINES,
    "main": {"api", "core"},
}

# (importing module, imported package) pairs that predate the layered refactor.
# Module 1 has none. Remove an entry when its module is moved onto the layers.
LEGACY: set[tuple[str, str]] = {
    # Module 9 (AI fixes): engines calling back into services
    ("app.fixes.generator", "services"),
    ("app.fixes.validator", "services"),
    # Modules 2, 4, 5, 6 routes still read the engines and GitHub directly
    ("app.api.routes.findings", "analysis"),
    ("app.api.routes.projects", "analysis"),
    ("app.api.routes.projects", "integrations"),
    ("app.api.routes.scans", "analysis"),
    ("app.api.routes.scans", "integrations"),
}

# Module 1 routes: HTTP only, no queries or transactions.
THIN_ROUTES = ["auth", "me", "github", "local_repositories", "uploads", "llm_providers"]
DB_CALLS = ("select(", "db.query", "db.add", "db.delete", "db.commit", "db.execute", "db.scalar")


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(APP.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _layer(module: str) -> str | None:
    parts = module.split(".")
    return parts[1] if len(parts) > 1 else None


def _app_imports(path: Path) -> set[str]:
    """Every app.* module this file imports, including function-local imports."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names if a.name.startswith("app.")}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "app":
            found |= {f"app.{a.name}" for a in node.names}
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("app."):
            found.add(node.module)
    return found


def _edges() -> set[tuple[str, str]]:
    edges = set()
    for path in APP.rglob("*.py"):
        module = _module_name(path)
        for target in _app_imports(path):
            edges.add((module, _layer(target) or ""))
    return edges


def test_every_module_sits_in_a_known_layer():
    unknown = {_layer(_module_name(p)) for p in APP.rglob("*.py")} - set(ALLOWED) - {None}
    assert not unknown, f"add these packages to R3 and ALLOWED: {sorted(unknown)}"


def test_layers_import_only_what_they_may():
    bad = sorted(
        (module, target)
        for module, target in _edges()
        if (layer := _layer(module)) is not None
        and target not in ALLOWED[layer]
        and (module, target) not in LEGACY
    )
    assert not bad, "layer violations (see CODEAUDIT_CONTEXT.md R3):\n" + "\n".join(
        f"  {m} -> app.{t}" for m, t in bad
    )


def test_legacy_allowlist_has_no_stale_entries():
    stale = sorted(LEGACY - _edges())
    assert not stale, f"already fixed, delete from LEGACY: {stale}"


def test_module1_routes_hold_no_queries_or_transactions():
    for name in THIN_ROUTES:
        path = APP / "api" / "routes" / f"{name}.py"
        source = path.read_text()
        for call in DB_CALLS:
            assert call not in source, f"{path.name} uses {call}; move it to a service"
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("sqlalchemy"):
                names = {a.name for a in node.names}
                assert names <= {"Session"}, f"{path.name} imports {names} from sqlalchemy"
