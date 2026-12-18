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


# ------------------------------------------------- M6 Phase 6A: open PRs are served by M6

APP = Path(__file__).parents[2] / "app"
SCANS_SERVICE = APP / "business" / "services" / "scans" / "scans.py"
GITHUB_CLIENT = APP / "persistence" / "github" / "client.py"
GITHUB_PACKAGE = "app.persistence.github"


def pull_list_functions(client: Path) -> set[str]:
    """Client functions that call GitHub's PR collection endpoint (`.../pulls`). Found from
    the URL, not the name, so renaming a function inside M6 doesn't break the check."""
    found = set()
    for node in ast.walk(ast.parse(client.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.FunctionDef):
            continue
        for inner in ast.walk(node):
            parts = inner.values if isinstance(inner, ast.JoinedStr) else [inner]
            last = parts[-1] if parts else None
            if (
                isinstance(last, ast.Constant)
                and isinstance(last.value, str)
                and last.value.endswith("/pulls")
            ):
                found.add(node.name)
    return found


def github_client_calls(path: Path) -> set[str]:
    """Names of `app.persistence.github` functions that `path` calls, through any import
    form or alias: `from app.persistence.github import client as gh` then `gh.f()`,
    `import app.persistence.github.client as c` then `c.f()`, or
    `from app.persistence.github.client import f as g` then `g()`."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()  # local names bound to a module of the package
    functions: dict[str, str] = {}  # local name -> function name in the package
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith(GITHUB_PACKAGE) and a.asname:
                    modules.add(a.asname)
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module == GITHUB_PACKAGE:
                modules.update(a.asname or a.name for a in node.names)
            elif node.module.startswith(GITHUB_PACKAGE + "."):
                for a in node.names:
                    functions[a.asname or a.name] = a.name
    called = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            if f.value.id in modules:
                called.add(f.attr)
        elif isinstance(f, ast.Name) and f.id in functions:
            called.add(functions[f.id])
    return called


def test_scans_service_does_not_list_pull_requests_itself():
    """FR6.11 belongs to M6: the scans service (M7) asks
    `github_connections.open_pull_requests`, which checks the connection and repository
    access, instead of calling the GitHub client's PR list itself."""
    listing = pull_list_functions(GITHUB_CLIENT)
    assert "list_pull_requests" in listing  # the finder works on today's client
    assert github_client_calls(SCANS_SERVICE) & listing == set()


def test_the_pull_request_check_sees_through_aliases(tmp_path):
    service = tmp_path / "s.py"
    service.write_text(
        "from app.persistence.github import client as gh\n"
        "import app.persistence.github.client as c\n"
        "from app.persistence.github.client import list_pull_requests as prs\n"
        "def a(): gh.list_pull_requests(1, 'o/r', 'main')\n"
        "def b(): c.get_pull_request(1, 'o/r', 2)\n"
        "def d(): prs(1, 'o/r', 'main')\n"
    )
    assert github_client_calls(service) == {"list_pull_requests", "get_pull_request"}
    renamed = tmp_path / "client.py"
    renamed.write_text(
        "def open_prs(client, full_name):\n"
        "    return client.get(f'/repos/{full_name}/pulls')\n"
        "def one(client, full_name, n):\n"
        "    return client.get(f'/repos/{full_name}/pulls/{n}')\n"
    )
    assert pull_list_functions(renamed) == {"open_prs"}


# ------------------------------------------------- M6 Phase 6B: the change set is M6's

SCAN_WORKFLOW = APP / "business" / "workflows" / "scan.py"
CHANGES_SERVICE = APP / "business" / "services" / "repositories" / "changes.py"


def test_change_set_is_built_in_m6():
    """FR10.5 belongs to M6 (`services/repositories/changes.py`); the scan workflow (M7)
    only derives its analysis targets from the result and never compares revisions itself."""
    assert "compare" not in github_client_calls(SCAN_WORKFLOW)
    assert "compare" in github_client_calls(CHANGES_SERVICE)  # the check sees real calls


# ------------------------------------------------- M6 Phase 7A: PR comments belong to M13

PR_COMMENTS = APP / "business" / "services" / "analysis" / "pr_comments.py"


def _called_names(tree: ast.AST) -> set[str]:
    """Every name a call goes to, bare (`f()`) or as an attribute (`x.f()`)."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name):
                names.add(f.id)
            elif isinstance(f, ast.Attribute):
                names.add(f.attr)
    return names


def _files_calling(name: str) -> set[Path]:
    return {
        path
        for path in APP.rglob("*.py")
        if name in _called_names(ast.parse(path.read_text(encoding="utf-8")))
    }


def test_only_m13_selects_and_saves_pr_comments():
    """FR17.8 is decided in M13 (`pr_comments.py`); the GitHub client (M6) only publishes
    what it is given and never reads findings or the database."""
    client_imports = [n for n in business_imports(GITHUB_CLIENT)] + [
        node.module
        for node in ast.walk(ast.parse(GITHUB_CLIENT.read_text(encoding="utf-8")))
        if isinstance(node, ast.ImportFrom)
        and node.module
        and node.module.startswith("app.persistence.repositories")
    ]
    assert client_imports == []
    assert _files_calling("PrComment") == {PR_COMMENTS}  # the model defines a class, no call
    assert _files_calling("post_review") == {PR_COMMENTS}


# ------------------------------------------------- M6 Phase 7B: only M4 saves deliveries

DELIVERIES_SERVICE = APP / "business" / "services" / "fixes" / "deliveries.py"
DELIVERIES_REPO = "app.persistence.repositories.deliveries"


def _calls_add_on_deliveries_repo(path: Path) -> bool:
    """Whether `path` calls `add` on the deliveries repository module, under any alias."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    aliases = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "app.persistence.repositories":
            aliases.update(a.asname or a.name for a in node.names if a.name == "deliveries")
        elif isinstance(node, ast.Import):
            aliases.update(a.asname for a in node.names if a.name == DELIVERIES_REPO and a.asname)
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module == DELIVERIES_REPO
            and any(a.name == "add" for a in node.names)
        ):
            return True
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id in aliases
        for node in ast.walk(tree)
    )


def test_only_m4_saves_deliveries():
    """FR9.16 to FR9.18: M4 (`deliveries.py`) alone saves a Delivery and asks M6 for a Pull
    Request; the GitHub client saves nothing."""
    savers = {p for p in APP.rglob("*.py") if _calls_add_on_deliveries_repo(p)}
    assert savers == {DELIVERIES_SERVICE}
    assert _files_calling("create_fix_pull_request") == {DELIVERIES_SERVICE}
    client_tree = ast.parse(GITHUB_CLIENT.read_text(encoding="utf-8"))
    assert not [
        node
        for node in ast.walk(client_tree)
        if isinstance(node, ast.ImportFrom)
        and (node.module or "").startswith("app.persistence.repositories")
    ]
