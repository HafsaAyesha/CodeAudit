# Module 5: Repository Index data model

This file maps SDS Figure 3.13 (RepositoryIndex, RepositoryParser) to the code in
`backend/app/business/services/analysis/index.py` (Business Logic Layer). It covers FE-2 and
FR11.2. Saving and incremental update (FR11.4) are in `saved_index.py`; see
`CODEAUDIT_CONTEXT.md` Section L.

## Figure 3.13 members and their code names

| Figure 3.13 | Code | Note |
| --- | --- | --- |
| `RepositoryIndex` | `RepositoryIndex` (frozen dataclass) | One per scan, shared by every analyser (FR11.5) |
| `- revision: String` | `revision: str \| None` | Commit SHA or `v<N>`. Set by the scan workflow; `None` where no revision applies (fix validation, evaluation) |
| `- exclusionsHash: String` | `exclusions_hash: str \| None` | `saved_index.exclusions_hash(exclusions)`. Same rule as `revision` |
| `+ getModules(): Module[*]` | `get_modules() -> list[ModuleInfo]` | In path order |
| `+ getFunctions(): Function[*]` | `get_functions() -> list[FunctionInfo]` | Functions and methods of every module, nested ones too |
| `+ getImportGraph(): Graph` | `get_import_graph() -> nx.DiGraph` | Frozen; same object as `graph` |
| `+ matches(revision, exclusionsHash): Boolean` | `matches(revision, exclusions_hash) -> bool` | False when either stored value is `None` |
| `Module` | `ModuleInfo` | |
| `Function` | `FunctionInfo` | |
| (class, import records) | `ClassInfo`, `ImportInfo` | Not named in the figure; needed for FR11.2 |
| `Project 1 ◆── 0..1 RepositoryIndex` | `projects.index_path`, `index_revision`, `index_exclusions_hash` | The saved copy of a project's index (SDS 3.5.8) |
| `RepositoryParser` | module-level functions in `index.py` | No class: plain functions are the project default (LAYERED_ARCHITECTURE.md section 15) |
| `+ buildIndex(snapshotPath): RepositoryIndex` | `build_index(root, rel_paths, ...)` | Takes the file list after exclusions as well as the snapshot root |
| `+ updateIndex(index, changedFiles)` | `build_index(..., saved=..., changed=...)` | Reuses saved entries for unchanged files and re-indexes the rest (FR11.4). Returns a new index instead of changing one, because the index is read-only |
| `Analyser + analyse(index)` | `Analyser.run(ctx)` in `base.py` | `ctx.index` is the RepositoryIndex |

## Implementation details beyond the figure

| Field | Where | Purpose |
| --- | --- | --- |
| `root` | RepositoryIndex | Snapshot folder the files were read from |
| `modules`, `by_path` | RepositoryIndex | Module records by dotted name and by repository path |
| `trees`, `sources` | RepositoryIndex | Syntax tree and text of every parsed file, so analysers never parse or read files again |
| `parse_failures` | RepositoryIndex | Files that could not be parsed, with the reason and line (FR11.3) |
| `reindexed` | RepositoryIndex | Paths whose records were built in this run (the rest came from a saved index) |
| `parsed_paths`, `import_edges()`, `resolve()` | RepositoryIndex | Helpers used by the analysers |
| `sha1`, `line_count`, `has_docstring`, `is_package` | ModuleInfo | Content hash (used by the incremental update), size, docstring and package flag |
| `qualname`, `end_lineno` | ClassInfo, FunctionInfo | Dotted name inside the module (`Item.price`, `Item.save.inner`) and last line |
| `args`, `is_method`, `is_async`, `bases` | FunctionInfo, ClassInfo | Used by M12 and the fix context |
| `names`, `aliases`, `level`, `type_only` | ImportInfo | Imported names and their `as` names, relative-import level, and imports under `if TYPE_CHECKING:` (no graph edge) |

## Symbols

`ModuleInfo.symbols` holds the module-level names a file defines: variables and constants
(including names unpacked from tuples and annotated names that get a value), classes,
functions, and imported names (by their alias when there is one; `import a.b` binds `a`).
Imports under `if TYPE_CHECKING:` are left out, because they don't exist at run time. Names
inside classes and functions are not symbols.

## Read-only rule

The finished index is read-only for the analysers:

- `FunctionInfo`, `ClassInfo`, `ImportInfo`, `ModuleInfo`, `ParseFailure` and
  `RepositoryIndex` are frozen dataclasses, and their collections are tuples.
- `modules`, `by_path`, `trees` and `sources` are read-only mappings
  (`types.MappingProxyType`).
- The dependency graph is frozen with `networkx.freeze`.
- Syntax tree nodes can't be frozen cheaply, so analysers must not change them.
  `tests/unit/test_repository_index.py` runs M8, M9 (fake predictor), M11 and M12 and checks
  that every tree is unchanged.

Only `index.py` builds index records, plus `saved_index.decode`, which rebuilds the frozen
records from a saved index.
