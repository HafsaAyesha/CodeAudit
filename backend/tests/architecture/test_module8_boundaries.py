"""Module 8 (Static Analysis) placement and ownership (Phase 10).

The general layer rules are in test_layers.py. These tests pin what Module 8 itself may do:
its rule logic lives in Business Logic, tools run only through Persistence, and it takes on
no database, API, indexing or aggregation responsibility owned by another module.
"""

import ast
from pathlib import Path

APP = Path(__file__).parents[2] / "app"
ANALYSIS = APP / "business" / "services" / "analysis"
M8_FILES = [
    ANALYSIS / "analysers" / "static.py",
    ANALYSIS / "analysers" / "_ast_checks.py",
    ANALYSIS / "analysers" / "_flow.py",
    ANALYSIS / "redaction.py",
]

# The only Persistence modules Module 8 may use: the tool runner and workspace paths.
M8_PERSISTENCE = {"app.persistence.static_tools.runner", "app.persistence.filesystem.workspace"}
# Modules owned by others that Module 8 must never import.
OTHER_OWNERS = (
    "app.business.services.analysis.aggregator",  # M13: identity, severity, status
    "app.business.services.analysis.index",  # M5: only the RepositoryIndex type is allowed
    "app.business.workflows",  # M7 and M4 call M8, never the reverse
    "app.persistence.repositories",
    "app.persistence.database",
    "app.presentation",
)
PROCESS_LIBRARIES = {"subprocess", "multiprocessing", "os", "shutil", "importlib", "runpy"}


def imports(path: Path) -> list[tuple[str, list[str]]]:
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [(a.name, []) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            out.append((node.module or "", [a.name for a in node.names]))
    return out


def test_module8_files_exist_in_business_logic():
    for path in M8_FILES:
        assert path.is_file(), path
        assert path.relative_to(APP).parts[0] == "business"


def test_module8_uses_only_the_tool_runner_and_workspace_from_persistence():
    bad = []
    for path in M8_FILES:
        for module, names in imports(path):
            if not module.startswith("app.persistence"):
                continue
            used = {module} if module in M8_PERSISTENCE else {f"{module}.{n}" for n in names}
            if not used <= M8_PERSISTENCE:
                bad.append(f"{path.name} imports {module} {names}")
    assert not bad, bad


def test_module8_imports_nothing_owned_by_another_module():
    bad = []
    for path in M8_FILES:
        for module, names in imports(path):
            if module == "app.business.services.analysis.index" and names == ["RepositoryIndex"]:
                continue  # the M5 index type, used read-only
            if module.startswith(OTHER_OWNERS):
                bad.append(f"{path.name} imports {module} {names}")
    assert not bad, bad


def test_module8_starts_no_process_itself():
    bad = [
        f"{path.name} imports {module}"
        for path in M8_FILES
        for module, _ in imports(path)
        if module.split(".")[0] in PROCESS_LIBRARIES
    ]
    assert not bad, bad


def test_tool_processes_start_only_in_persistence():
    bad = []
    for path in sorted(APP.rglob("*.py")):
        if path.relative_to(APP).parts[0] == "persistence":
            continue
        for module, _ in imports(path):
            if module.split(".")[0] in {"subprocess", "multiprocessing"}:
                bad.append(f"{path.relative_to(APP)} imports {module}")
    assert not bad, bad


def test_module8_never_builds_an_index_or_parses_source():
    bad = []
    for path in M8_FILES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = ast.unparse(node.func)
                if name in {"ast.parse", "build_index", "compile"} or name.endswith(".build_index"):
                    bad.append(f"{path.name}:{node.lineno} calls {name}")
    assert not bad, bad


def test_module8_does_not_assign_identity_severity_or_status():
    """Fingerprints, severity overrides and Open/Fixed statuses belong to M13."""
    words = {"fingerprint", "severity_override", "FIXED", "fixed_in_scan_id", "status"}
    bad = []
    for path in M8_FILES:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in words:
                bad.append(f"{path.name}:{node.lineno} .{node.attr}")
            elif isinstance(node, ast.Constant) and node.value in words:
                bad.append(f"{path.name}:{node.lineno} {node.value!r}")
    assert not bad, bad


def test_module8_adds_no_routes_or_tables():
    for path in M8_FILES:
        for module, _ in imports(path):
            assert not module.startswith(("fastapi", "sqlalchemy", "alembic", "celery")), (
                path.name,
                module,
            )
