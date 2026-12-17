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
import logging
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
from app.persistence.storage import file_store, index_store

log = logging.getLogger(__name__)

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


def load_index(
    uow: UnitOfWork, project: Project, revision: str | None, exclusions_digest: str, root: Path
) -> RepositoryIndex | None:
    """The project's saved index when it is usable for ``revision`` and these exclusions, else
    None, meaning "build the full index". Logs the reason and never raises."""

    def unusable(reason: str) -> None:
        log.info("Saved index of project %s not used: %s", project.id, reason)

    key = project.index_path
    if not revision:
        return unusable("no revision")
    if not key:
        return unusable("no saved index")
    if not key.startswith(file_store.index_prefix(project.user_id, project.id)):
        return unusable("key outside the project's storage")  # cross-project or cross-user
    if project.index_revision != revision or project.index_exclusions_hash != exclusions_digest:
        return unusable("saved for another revision or other exclusions")
    try:
        raw = index_store.read(uow, key)
    except OSError:
        return unusable("blob missing or unreadable")
    try:
        index = from_data(json.loads(gzip.decompress(raw)), root)
    except (OSError, EOFError, zlib.error, ValueError) as exc:  # gzip, JSON and format errors
        return unusable(f"corrupt or another format ({type(exc).__name__})")
    if index.revision != revision or index.exclusions_hash != exclusions_digest:
        return unusable("saved data is for another revision or other exclusions")
    return index


def load(
    uow: UnitOfWork, project: Project, revision: str | None, exclusions: list[str]
) -> dict[str, ModuleInfo] | None:
    """The saved entries for an incremental update (Phase 9), or None."""
    index = load_index(uow, project, revision, exclusions_hash(exclusions), Path())
    return dict(index.by_path) if index is not None else None


def save(
    uow: UnitOfWork,
    project_id: int,
    index: RepositoryIndex,
    revision: str,
    exclusions: list[str],
    expected_path: str | None,
) -> bool:
    """Save a completed full scan's index and record it on the project; commits.

    The blob goes under a new key first and the project's metadata is written last, under the
    row lock, only if the project still points at ``expected_path`` (the index it had when the
    scan started); otherwise a newer index was saved meanwhile and this one is dropped. Old
    and orphaned blobs are removed afterwards. On an error the new blob is removed, the old
    metadata stays, and the error is raised for the caller to log.
    """
    digest = exclusions_hash(exclusions)
    data = encode(index, revision, digest)
    if decode(data) is None:  # validate the bytes before storing them
        raise ValueError("saved index does not load back")
    project = projects_repo.get(uow, project_id)
    if project is None:
        return False
    user_id = project.user_id
    key = None
    try:
        key = index_store.write(uow, user_id, project_id, data)
        current = projects_repo.get_for_update(uow, project_id)  # row lock, fresh values
        saved = current is not None and current.index_path == expected_path
        if saved:
            current.index_path = key
            current.index_revision = revision
            current.index_exclusions_hash = digest
            projects_repo.save(uow, current)
        else:
            log.info("Index of project %s not saved: a newer one was saved meanwhile", project_id)
            index_store.delete(uow, key)
        uow.commit()
    except Exception:
        uow.rollback()
        if key is not None:
            index_store.delete(uow, key)  # nothing points at it
            uow.commit()
        raise
    if current is not None:
        index_store.delete_others(uow, user_id, project_id, keep_key=current.index_path)
        uow.commit()
    return saved


def delete(uow: UnitOfWork, project: Project) -> None:
    """Remove the project's saved indexes (with the project, FR4.6)."""
    index_store.delete_project_indexes(uow, project.user_id, project.id)
