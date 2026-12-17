"""Module 6 (Repository Integration) router boundary (M6 Phase 1C).

The general layer rules are in test_layers.py. This test pins which Business Logic modules
the M6 routers may use. The allowed list comes from docs/architecture/MODULE_LAYER_MAPPING.md
(M6 row: `services/repositories/`), plus the shared entities, exceptions and unit of work
every router uses. It is this repository's architecture, not something the SDS names.
"""

import ast
from pathlib import Path

ROUTERS = Path(__file__).parents[2] / "app" / "presentation" / "api" / "routers"
M6_ROUTERS = [ROUTERS / "github.py", ROUTERS / "local_repositories.py", ROUTERS / "uploads.py"]
ALLOWED = (
    "app.business.services.repositories",
    "app.business.entities",
    "app.business.exceptions",
    "app.business.transactions",
)


def business_imports(path: Path) -> list[str]:
    names = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return [n for n in names if n == "app.business" or n.startswith("app.business.")]


def _allowed(name: str) -> bool:
    return any(name == a or name.startswith(a + ".") for a in ALLOWED)


def test_m6_routers_use_only_m6_services():
    for path in M6_ROUTERS:
        used = business_imports(path)
        assert used, f"{path.name} imports no business code"
        bad = [n for n in used if not _allowed(n)]
        assert bad == [], f"{path.name} imports {bad}"


def test_the_check_catches_another_modules_service(tmp_path):
    router = tmp_path / "r.py"
    router.write_text(
        "from app.business.services.repositories import uploads\n"
        "from app.business.services.scans import scans\n"
    )
    bad = [n for n in business_imports(router) if not _allowed(n)]
    assert bad == ["app.business.services.scans"]


# ------------------------------------------------- M6 Phase 4A: snapshot apart from M7

SNAPSHOT = Path(__file__).parents[2] / "app" / "business" / "services" / "analysis" / "snapshot.py"


def test_snapshot_holds_no_target_selection():
    """M6 prepares the snapshot; exclusions and the FR12.3 limits are M7's
    (services/scans/targets.py). M6 never calls M7."""
    tree = ast.parse(SNAPSHOT.read_text(encoding="utf-8"))
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
            imported += [f"{node.module}.{a.name}" for a in node.names]
        elif isinstance(node, ast.Import):
            imported += [a.name for a in node.names]
    assert not [n for n in imported if "exclusions" in n or n.endswith(".is_excluded")]
    assert not [n for n in imported if n.startswith("app.business.services.scans")]
    functions = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "collect_targets" not in functions
    attributes = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "upload_max_python_files" not in attributes

    (snapshot_class,) = [
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Snapshot"
    ]
    fields = [
        n.target.id
        for n in snapshot_class.body
        if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)
    ]
    assert fields == ["workspace", "root", "revision", "source_type"]
