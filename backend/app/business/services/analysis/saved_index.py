"""Saved Repository Index (Module 5, FR11.4; SDS 3.5 Repository Storage and 3.5.8).

A completed full scan saves its index entries and module dependency graph as JSON in the
project's Repository Storage, with the revision it was built from and a hash of the exclusions
used (``projects.index_path``, ``index_revision``, ``index_exclusions_hash``). A diff-aware scan
reuses the saved entries only when both still match its base revision and exclusions; otherwise
the index is built in full. Syntax trees are not saved: every file is still parsed in each scan.

The file holds only data that the indexer extracted (names, line numbers, imports, hashes). It
is JSON, never pickle, so loading it cannot run code (CON-3).
"""

import hashlib
import json
from dataclasses import asdict

from app.business.entities import Project
from app.business.services.analysis.index import (
    PYTHON_GRAMMAR,
    ClassInfo,
    FunctionInfo,
    ImportInfo,
    ModuleInfo,
    RepositoryIndex,
    SymbolInfo,
)
from app.business.transactions import UnitOfWork
from app.persistence.repositories import projects as projects_repo
from app.persistence.storage import file_store

FORMAT = 4  # raise when the saved shape or the indexer's output changes (4: import kind)


def exclusions_hash(exclusions: list[str]) -> str:
    """The same for the same set of patterns, in any order."""
    patterns = sorted({p.strip() for p in exclusions if p.strip()})
    return hashlib.sha256(json.dumps(patterns).encode()).hexdigest()


def encode(index: RepositoryIndex, revision: str) -> bytes:
    data = {
        "format": FORMAT,
        "grammar": list(PYTHON_GRAMMAR),
        "revision": revision,
        "modules": [asdict(index.by_path[path]) for path in index.parsed_paths],
        "graph": sorted(
            [src, dst, attrs.get("lineno")] for src, dst, attrs in index.graph.edges(data=True)
        ),
    }
    return json.dumps(data, separators=(",", ":")).encode()


def decode(raw: bytes) -> dict[str, ModuleInfo] | None:
    """Saved entries by path, or None when the file is unreadable or from another format."""
    try:
        data = json.loads(raw)
        if data.get("format") != FORMAT or data.get("grammar") != list(PYTHON_GRAMMAR):
            return None
        entries: dict[str, ModuleInfo] = {}
        for item in data["modules"]:
            module = ModuleInfo(
                **{
                    k: v
                    for k, v in item.items()
                    if k not in ("classes", "functions", "imports", "symbols", "symbol_info")
                },
                classes=tuple(
                    ClassInfo(**{**c, "bases": tuple(c["bases"])}) for c in item["classes"]
                ),
                functions=tuple(
                    FunctionInfo(**{**f, "args": tuple(f["args"])}) for f in item["functions"]
                ),
                imports=tuple(
                    ImportInfo(
                        **{
                            **i,
                            "names": tuple(i["names"]),
                            "aliases": tuple(tuple(pair) for pair in i["aliases"]),
                        }
                    )
                    for i in item["imports"]
                ),
                symbols=tuple(item["symbols"]),
                symbol_info=tuple(SymbolInfo(**x) for x in item["symbol_info"]),
            )
            entries[module.path] = module
        return entries
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def load(
    uow: UnitOfWork, project: Project, revision: str | None, exclusions: list[str]
) -> dict[str, ModuleInfo] | None:
    """The saved entries when they were built from ``revision`` with these exclusions."""
    if (
        not revision
        or not project.index_path
        or project.index_revision != revision
        or project.index_exclusions_hash != exclusions_hash(exclusions)
    ):
        return None
    raw = file_store.get_bytes(file_store.get_store(uow), project.index_path)
    return decode(raw) if raw is not None else None


def save(
    uow: UnitOfWork, project_id: int, index: RepositoryIndex, revision: str, exclusions: list[str]
) -> None:
    """Save the index and record it on the project. The caller commits."""
    project = projects_repo.get(uow, project_id)  # fresh, so a rename during the scan stays
    if project is None:
        return
    key = file_store.index_key(project.user_id, project.id)
    file_store.put_bytes(file_store.get_store(uow), key, encode(index, revision))
    project.index_path = key
    project.index_revision = revision
    project.index_exclusions_hash = exclusions_hash(exclusions)
    projects_repo.save(uow, project)


def delete(uow: UnitOfWork, project: Project) -> None:
    """Remove the project's saved index (with the project, FR4.6)."""
    file_store.get_store(uow).delete_prefix(file_store.index_prefix(project.user_id, project.id))
