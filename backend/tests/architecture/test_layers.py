"""Strict four-layer architecture: Presentation -> Business -> Persistence -> Database.

Every module under app/ is parsed (never imported) and each import is checked against the
layer rules in docs/architecture/LAYERED_ARCHITECTURE.md. Imports inside functions, classes
or conditional blocks count too, so a rule cannot be bypassed with a lazy import.
"""

import ast
import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "app"
PIPELINE = Path(__file__).resolve().parents[2] / "pipeline"  # Module 10 command-line scripts

# The layer a module belongs to, by its dotted name prefix (longest prefix wins).
LAYERS = {
    "app.presentation": "presentation",
    "app.business": "business",
    "app.persistence": "persistence",
    "app.workers": "workers",
    "app.core": "core",
    "app.main": "main",
    "pipeline": "pipeline",
}

# Which app layers each layer may import.
ALLOWED_APP_IMPORTS = {
    "presentation": {"presentation", "business", "core"},
    "business": {"business", "persistence", "core"},
    "persistence": {"persistence", "core"},
    "workers": {"workers", "business", "core"},
    "core": {"core"},
    "main": {"presentation", "persistence", "core"},
    # The offline pipeline's scripts are entry points like the worker: they call business.
    "pipeline": {"pipeline", "business", "core"},
}

# Data-mapper exception: persistence builds business entities and raises business errors,
# so it may import exactly these business packages and nothing else from business.
PERSISTENCE_MAY_IMPORT_FROM_BUSINESS = (
    "app.business.entities",
    "app.business.enums",
    "app.business.exceptions",
)

# Workers may use the job dispatcher's Celery application and task names.
WORKERS_MAY_IMPORT_FROM_PERSISTENCE = ("app.persistence.redis",)

# The one business module that names the persistence unit of work type for services.
BUSINESS_TRANSACTIONS = "app.business.transactions"

# Third-party packages that belong to one layer only.
FORBIDDEN_LIBRARIES = {
    "presentation": {
        "sqlalchemy",
        "psycopg",
        "alembic",
        "redis",
        "celery",
        "httpx",
        "requests",
        "openai",
        "anthropic",
        "google",
        "jwt",
        "cryptography",
        "smtplib",
        "subprocess",
        "torch",
        "transformers",
        "bandit",
        "pylint",
        "mypy",
        "radon",
        "vulture",
        "pycodestyle",
        "argon2",
        "passlib",
        "bcrypt",
        "tempfile",
        "shutil",
        "zipfile",
    },
    "business": {
        "fastapi",
        "starlette",
        "sqlalchemy",
        "psycopg",
        "alembic",
        "redis",
        "celery",
        "httpx",
        "requests",
        "openai",
        "anthropic",
        "google",
        "jwt",
        "cryptography",
        "smtplib",
        "subprocess",
        "torch",
        "transformers",
        "radon",
        "vulture",
        "pycodestyle",
        "argon2",
        "passlib",
        "bcrypt",
        "tempfile",
        "shutil",
        "zipfile",
        "os",
        "importlib",
    },
    "persistence": {"fastapi", "starlette"},
    "workers": {"fastapi", "starlette", "sqlalchemy", "psycopg", "httpx", "openai", "anthropic"},
    "core": {"fastapi", "sqlalchemy", "celery", "redis"},
    "pipeline": {"fastapi", "sqlalchemy", "torch", "transformers", "celery", "redis"},
}

# ORM models and sessions: only persistence may touch them.
ORM_MODULES = ("app.persistence.database.models", "app.persistence.database.session")


def _module_name(path: Path) -> str:
    rel = path.relative_to(APP.parent).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _layer(module: str) -> str | None:
    best = None
    for prefix, layer in LAYERS.items():
        if (module == prefix or module.startswith(prefix + ".")) and (
            best is None or len(prefix) > len(best[0])
        ):
            best = (prefix, layer)
    return best[1] if best else None


def _sources() -> list[Path]:
    app = [p for p in APP.rglob("*.py") if "migrations" not in p.relative_to(APP).parts]
    pipeline = list(PIPELINE.rglob("*.py")) if PIPELINE.is_dir() else []
    return sorted(app + pipeline)


def _imports(path: Path) -> list[tuple[int, str, bool]]:
    """(line, imported module, at module top level) for every import in the file."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    module = _module_name(path)
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    top_level = {id(node) for node in tree.body}
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, alias.name, id(node) in top_level))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)]
                name = ".".join(base + ([node.module] if node.module else []))
            else:
                name = node.module or ""
            # `from pkg import mod` depends on pkg.mod; `from mod import Symbol` on mod.
            names = {
                f"{name}.{a.name}" if _is_module(f"{name}.{a.name}") else name for a in node.names
            }
            for n in sorted(names):
                found.append((node.lineno, n, id(node) in top_level))
    return found


def _within(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == p or name.startswith(p + ".") for p in prefixes)


def _is_module(name: str) -> bool:
    """True when the dotted name is a module or package under app/ (not a symbol in one)."""
    rel = Path(*name.split("."))
    return (APP.parent / rel).with_suffix(".py").exists() or (APP.parent / rel).is_dir()


def _violations() -> list[str]:
    out = []
    for path in _sources():
        module = _module_name(path)
        if module == "app":
            continue  # the empty root package
        layer = _layer(module)
        rel = path.relative_to(APP.parent)
        if layer is None:
            out.append(f"{rel}: module is in no approved layer")
            continue
        for line, name, top in _imports(path):
            where = f"{rel}:{line} imports {name}"
            root = name.split(".")[0]
            if root in FORBIDDEN_LIBRARIES.get(layer, set()):
                out.append(f"{where}: {layer} may not use {root}")
                continue
            if root not in ("app", "pipeline") or name == "app":
                continue
            if not _is_module(name):
                continue  # `from app.x import Symbol`: the module itself is checked
            if not top:
                out.append(f"{where}: imports of app modules must be at module top level")
            target = _layer(name)
            if target is None:
                out.append(f"{where}: target is in no approved layer")
                continue
            if target not in ALLOWED_APP_IMPORTS[layer]:
                if not (
                    (layer == "persistence" and _within(name, PERSISTENCE_MAY_IMPORT_FROM_BUSINESS))
                    or (layer == "workers" and _within(name, WORKERS_MAY_IMPORT_FROM_PERSISTENCE))
                ):
                    out.append(f"{where}: {layer} may not depend on {target}")
                continue
            if (
                layer == "business"
                and target == "persistence"
                and _within(name, ("app.persistence.database",))
                and module != BUSINESS_TRANSACTIONS
            ):
                out.append(
                    f"{where}: business reaches the database only through repositories and "
                    f"{BUSINESS_TRANSACTIONS}"
                )
            if layer != "persistence" and layer != "main" and _within(name, ORM_MODULES):
                out.append(f"{where}: only persistence may use ORM models and sessions")
    return out


def test_every_module_follows_the_layer_rules():
    violations = _violations()
    assert not violations, "Layer violations:\n" + "\n".join(violations)


def test_persistence_takes_only_entities_enums_and_errors_from_business():
    bad = []
    for path in _sources():
        module = _module_name(path)
        if _layer(module) != "persistence":
            continue
        for line, name, _top in _imports(path):
            if (
                _within(name, ("app.business",))
                and _is_module(name)
                and not _within(name, PERSISTENCE_MAY_IMPORT_FROM_BUSINESS)
            ):
                bad.append(f"{path.relative_to(APP.parent)}:{line} imports {name}")
    assert not bad, "\n".join(bad)


def test_no_dynamic_imports_outside_persistence():
    """importlib and __import__ could hide a dependency from the checks above."""
    bad = []
    for path in _sources():
        layer = _layer(_module_name(path))
        if layer == "persistence":
            continue  # optional ML runtime is probed there (persistence/ml/model.py)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "__import__":
                bad.append(f"{path.relative_to(APP.parent)}:{node.lineno} uses __import__")
            if isinstance(node, ast.Attribute) and node.attr == "import_module":
                bad.append(f"{path.relative_to(APP.parent)}:{node.lineno} uses import_module")
    assert not bad, "\n".join(bad)


def test_migrations_hold_schema_only():
    """The database layer: revision scripts use Alembic and SQLAlchemy only, no app code."""
    versions = APP / "persistence" / "database" / "migrations" / "versions"
    bad = []
    for path in sorted(versions.glob("*.py")):
        for line, name, _top in _imports(path):
            if name.split(".")[0] not in ("alembic", "sqlalchemy", "collections", "typing"):
                bad.append(f"{path.name}:{line} imports {name}")
    assert not bad, "\n".join(bad)


def test_worker_tasks_only_hand_over_to_business_workflows():
    """Each Celery task calls a business workflow; it holds no workflow of its own."""
    bad = []
    for path in sorted((APP / "workers" / "tasks").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        business = {
            alias.asname or alias.name
            for node in tree.body
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("app.business")
            for alias in node.names
        }
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            if not any(
                isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "task"
                for d in node.decorator_list
            ):
                continue
            if node.name == "ping":
                continue
            calls = [
                n.func.value.id
                for n in ast.walk(node)
                if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute)
                and isinstance(n.func.value, ast.Name)
            ]
            if not any(c in business for c in calls):
                bad.append(f"{path.name}:{node.name} calls no business workflow")
            if sum(1 for _ in ast.walk(node)) > 120:
                bad.append(f"{path.name}:{node.name} is too large to be a hand-over")
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize(
    "folder",
    [
        "presentation/api/routers",
        "presentation/api/schemas",
        "presentation/dependencies",
        "presentation/exception_handlers",
        "presentation/middleware",
        "business/entities",
        "business/enums",
        "business/exceptions",
        "business/rules",
        "business/services",
        "business/workflows",
        "business/services/evaluation",
        "persistence/database/models",
        "persistence/database/migrations",
        "persistence/repositories",
        "persistence/mappings",
        "persistence/github",
        "persistence/llm",
        "persistence/email",
        "persistence/redis",
        "persistence/filesystem",
        "persistence/static_tools",
        "persistence/ml",
        "persistence/storage",
        "workers/tasks",
        "core",
    ],
)
def test_approved_folders_exist(folder):
    assert (APP / folder).is_dir()


def test_routers_contain_no_request_models():
    """Request and response bodies live in presentation/api/schemas."""
    bad = []
    for path in (APP / "presentation/api/routers").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and any(
                isinstance(b, ast.Name) and b.id == "BaseModel" for b in node.bases
            ):
                bad.append(f"{path.name}: {node.name}")
    assert not bad, "\n".join(bad)


# File operations business code must leave to persistence (filesystem, storage, datasets).
BUILTIN_IO = {"open", "exec", "eval", "compile", "__import__"}
PATH_IO = {
    "read_text",
    "write_text",
    "read_bytes",
    "write_bytes",
    "unlink",
    "mkdir",
    "rmdir",
    "iterdir",
    "rglob",
    "touch",
    "open",
}


def _direct_io(source: str) -> list[tuple[int, str]]:
    """Calls that read or write files directly, other than through a persistence module."""
    tree = ast.parse(source)
    persistence_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("app.persistence"):
            persistence_names.update(a.asname or a.name for a in node.names)
        elif isinstance(node, ast.Import):
            persistence_names.update(
                a.asname or a.name for a in node.names if a.name.startswith("app.persistence")
            )
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Name) and f.id in BUILTIN_IO:
            found.append((node.lineno, f.id))
        elif (
            isinstance(f, ast.Attribute)
            and f.attr in PATH_IO
            and not (isinstance(f.value, ast.Name) and f.value.id in persistence_names)
        ):
            found.append((node.lineno, ast.unparse(f)))
    return found


def test_business_does_no_direct_file_io():
    """Business code reads and writes files only through persistence modules."""
    bad = []
    for path in sorted((APP / "business").rglob("*.py")):
        for line, call in _direct_io(path.read_text(encoding="utf-8")):
            bad.append(f"{path.relative_to(APP.parent)}:{line} calls {call}")
    assert not bad, "Direct file I/O in business:\n" + "\n".join(bad)


def test_pipeline_scripts_do_no_direct_io_and_import_no_persistence():
    """Command-line scripts are entry points: system facts and files come through business."""
    bad = []
    for path in sorted(PIPELINE.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        bad += [f"{path.relative_to(PIPELINE.parent)}:{n} calls {c}" for n, c in _direct_io(source)]
        for node in ast.walk(ast.parse(source)):
            names = (
                [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else []
            )
            bad += [
                f"{path.relative_to(PIPELINE.parent)}:{node.lineno} imports {n}"
                for n in names
                if n.startswith("app.persistence")
            ]
    assert not bad, "Pipeline scripts bypass business:\n" + "\n".join(bad)


def test_direct_io_check_catches_violations():
    planted = (
        "from pathlib import Path\n"
        "from app.persistence.filesystem import workspace as fs\n"
        "open('x')\n"
        "Path('y').write_text('z')\n"
        "fs.write_text(Path('ok'), 'allowed')\n"
    )
    assert [call for _, call in _direct_io(planted)] == ["open", "Path('y').write_text"]


def _schema_service_imports(source: str) -> list[tuple[int, str]]:
    """Schemas may import view types from business services, never the service modules."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [(node.lineno, a.name) for a in node.names if ".services" in a.name]
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
            "app.business.services"
        ):
            for a in node.names:
                if not a.name[:1].isupper() or _is_module(f"{node.module}.{a.name}"):
                    found.append((node.lineno, f"{node.module}.{a.name}"))
    return found


def test_schemas_do_not_call_business_services():
    """Schemas format data; the router calls services and passes the results in."""
    bad = []
    for path in sorted((APP / "presentation/api/schemas").glob("*.py")):
        for line, name in _schema_service_imports(path.read_text(encoding="utf-8")):
            bad.append(f"{path.name}:{line} imports {name}")
    assert not bad, "\n".join(bad)


def test_schema_check_catches_violations():
    planted = (
        "from app.business.services.scans.scans import ScanView\n"
        "from app.business.services.repositories import github_connections\n"
        "from app.business.services.scans.scans import start_scan\n"
    )
    assert [n for _, n in _schema_service_imports(planted)] == [
        "app.business.services.repositories.github_connections",
        "app.business.services.scans.scans.start_scan",
    ]


def test_the_checker_catches_violations(tmp_path, monkeypatch):
    """A planted bad import in each layer is reported (guards against a silent checker)."""
    fake_app = tmp_path / "app"
    for folder in ("presentation", "business", "persistence", "core"):
        (fake_app / folder).mkdir(parents=True)
        (fake_app / folder / "__init__.py").write_text("")
    (fake_app / "__init__.py").write_text("")
    (fake_app / "persistence" / "db.py").write_text("X = 1\n")
    (fake_app / "presentation" / "bad.py").write_text(
        "import sqlalchemy\nfrom app.persistence import db\n"
    )
    (fake_app / "business" / "bad.py").write_text(
        "def f():\n    from app.presentation import bad\n"
    )
    (fake_app / "persistence" / "bad.py").write_text("from app.business import bad\n")
    monkeypatch.setattr(sys.modules[__name__], "APP", fake_app)
    monkeypatch.setattr(sys.modules[__name__], "PIPELINE", tmp_path / "pipeline")
    found = "\n".join(_violations())
    assert "presentation may not use sqlalchemy" in found
    assert "presentation may not depend on persistence" in found
    assert "must be at module top level" in found
    assert "business may not depend on presentation" in found
    assert "persistence may not depend on business" in found
