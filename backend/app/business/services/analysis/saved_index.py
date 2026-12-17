"""Saved Repository Index (Module 5, FR11.4; SDS 3.5 Repository Storage and 3.5.8).

A completed full scan saves its index entries and module dependency graph as gzip JSON in the
project's Repository Storage, with the revision it was built from and a hash of the exclusions
used (``projects.index_path``, ``index_revision``, ``index_exclusions_hash``). A diff-aware scan
reuses the saved entries only when both still match its base revision and exclusions; otherwise
the index is built in full. Syntax trees are not saved: every file is still parsed in each scan.

The file holds only data that the indexer extracted (names, line numbers, imports, hashes). It
is JSON, never pickle, so loading it cannot run code (CON-3).
"""

import gzip
import hashlib
import json
import zlib
from dataclasses import asdict
from pathlib import Path
from types import MappingProxyType

from app.business.entities import Project
from app.business.services.analysis.index import (
    PYTHON_GRAMMAR,
    ClassInfo,
    FunctionInfo,
    ImportInfo,
    ModuleInfo,
    ParseFailure,
    RepositoryIndex,
    SymbolInfo,
    build_graph,
)
from app.business.transactions import UnitOfWork
from app.persistence.repositories import projects as projects_repo
from app.persistence.storage import file_store

FORMAT = 5  # raise when the saved shape or the indexer's output changes (5: gzip, edges, failures)


def exclusions_hash(exclusions: list[str]) -> str:
    """The same for the same set of patterns, in any order."""
    patterns = sorted({p.strip() for p in exclusions if p.strip()})
    return hashlib.sha256(json.dumps(patterns).encode()).hexdigest()


def _edges(graph) -> list[list]:
    """[importer, imported, [every import line], type_only] per edge, sorted."""
    return sorted(
        [src, dst, [i.lineno for i in attrs["imports"]], attrs["type_only"]]
        for src, dst, attrs in graph.edges(data=True)
    )


def to_data(index: RepositoryIndex, revision: str | None, exclusions_digest: str | None) -> dict:
    """The index as plain JSON data. Syntax trees and source text are never included."""
    return {
        "format": FORMAT,
        "grammar": list(PYTHON_GRAMMAR),
        "revision": revision,
        "exclusions_hash": exclusions_digest,
        "modules": [asdict(index.by_path[path]) for path in index.parsed_paths],
        "parse_failures": [asdict(f) for f in index.parse_failures],
        "edges": _edges(index.graph),
    }


def _module(item: dict) -> ModuleInfo:
    return ModuleInfo(
        **{
            k: v
            for k, v in item.items()
            if k not in ("classes", "functions", "imports", "symbols", "symbol_info")
        },
        classes=tuple(ClassInfo(**{**c, "bases": tuple(c["bases"])}) for c in item["classes"]),
        functions=tuple(FunctionInfo(**{**f, "args": tuple(f["args"])}) for f in item["functions"]),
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


def from_data(data: dict, root: Path) -> RepositoryIndex:
    """Rebuild a read-only index from ``to_data`` output; ``trees`` and ``sources`` are empty.
    The graph is rebuilt from the imports and must equal the saved edges. Raises ValueError
    for another format, a missing key, a wrong type or edges that don't match."""
    if not isinstance(data, dict):
        raise ValueError("saved index is not an object")
    if data.get("format") != FORMAT or data.get("grammar") != list(PYTHON_GRAMMAR):
        raise ValueError("saved index has another format")
    try:
        revision, digest = data["revision"], data["exclusions_hash"]
        items, failures, edges = data["modules"], data["parse_failures"], data["edges"]
        if not all(isinstance(v, str | None) for v in (revision, digest)) or not all(
            isinstance(v, list) for v in (items, failures, edges)
        ):
            raise ValueError("saved index has a field of the wrong type")
        by_path: dict[str, ModuleInfo] = {}
        modules: dict[str, ModuleInfo] = {}
        for item in items:
            module = _module(item)
            by_path[module.path] = module
            modules.setdefault(module.name, module)  # same rule as build_index
        graph = build_graph(modules)
        if _edges(graph) != edges:
            raise ValueError("saved edges do not match the imports")
        return RepositoryIndex(
            root=root,
            modules=MappingProxyType(modules),
            by_path=MappingProxyType(by_path),
            parse_failures=tuple(ParseFailure(**f) for f in failures),
            graph=graph,
            trees=MappingProxyType({}),
            sources=MappingProxyType({}),
            reindexed=(),
            revision=revision,
            exclusions_hash=digest,
        )
    except (TypeError, KeyError, AttributeError) as exc:
        raise ValueError(f"saved index is malformed ({type(exc).__name__})") from exc


def encode(index: RepositoryIndex, revision: str, exclusions_digest: str | None = None) -> bytes:
    """The saved file: gzip-compressed JSON of ``to_data``."""
    data = to_data(index, revision, exclusions_digest)
    return gzip.compress(json.dumps(data, separators=(",", ":")).encode(), mtime=0)


def decode(raw: bytes) -> dict[str, ModuleInfo] | None:
    """Saved entries by path, or None when the file is unreadable or from another format."""
    try:
        return dict(from_data(json.loads(gzip.decompress(raw)), Path()).by_path)
    except (OSError, EOFError, zlib.error, ValueError):  # json and gzip errors included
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
    file_store.put_bytes(
        file_store.get_store(uow), key, encode(index, revision, exclusions_hash(exclusions))
    )
    project.index_path = key
    project.index_revision = revision
    project.index_exclusions_hash = exclusions_hash(exclusions)
    projects_repo.save(uow, project)


def delete(uow: UnitOfWork, project: Project) -> None:
    """Remove the project's saved index (with the project, FR4.6)."""
    file_store.get_store(uow).delete_prefix(file_store.index_prefix(project.user_id, project.id))
