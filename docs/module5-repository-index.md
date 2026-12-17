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
| `names`, `aliases`, `level`, `type_only` | ImportInfo | Imported names; `(name, alias)` pairs for names imported with `as` (empty when none); relative-import level; and imports under `if TYPE_CHECKING:` (no graph edge) |
| `symbol_info` | ModuleInfo | One `SymbolInfo(name, kind, lineno)` per module-level symbol; see `docs/analysers.md` |

## Symbols

`ModuleInfo.symbol_info` holds one `SymbolInfo(name, kind, lineno)` for each name a file
binds at module level. `ModuleInfo.symbols` holds the same names, in the same order, as plain
strings. The kinds and line rules are in `docs/analysers.md` ("Symbols and locations").
Imports under `if TYPE_CHECKING:` are left out, because they don't exist at run time. Names
inside classes and functions are not symbols.

## Module names

`module_name_for(path)` turns a repository path into a dotted module name.

| Path | Module name | Package |
| --- | --- | --- |
| `main.py` | `main` | No |
| `app/services/billing.py` | `app.services.billing` | No |
| `app/services/__init__.py` | `app.services` | Yes |
| `src/pkg/mod.py` | `pkg.mod` (src layout: a leading `src/` folder is dropped) | No |
| `ns/mod.py` | `ns.mod` | No |
| `src.py` | `src` (a top-level file named `src.py` is kept) | No |
| `__init__.py` (repository root) | `__init__` | Yes |

- **Namespace packages.** A folder without `__init__.py` still gives dotted names
  (`ns/mod.py` is `ns.mod`), and imports of those names resolve to the file.
- **Root `__init__.py`.** A package file at the repository root has no folder name to use,
  so it is named `__init__`. Imports rarely name it, so it is usually a graph node with no
  incoming edges. This is kept as is.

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

## Discovery and exclusions

M5 indexes only the files it is given. Discovery, exclusions and limits happen once, in
M7's snapshot step (`business/services/analysis/snapshot.py`), before indexing
(FE-1, FR11.1, FR5.19 to FR5.21, FR12.3).

| Module | Owns |
| --- | --- |
| M6 | The snapshot (ZIP extraction or GitHub download) and, for diff-aware scans, the change set |
| M7 | `collect_targets()`: the target-file list from the project's exclusions (`is_excluded`), the 50 MB and 500-Python-file limits after exclusions (FR12.3), and the failed scan when no file is left |
| M5 | `build_index()` on exactly the target files. No limits, no exclusion logic, no folder walking |
| M13 | Never marks a finding Fixed in a file that was not covered (FR17.4) |

- `collect_targets()` walks the snapshot with `persistence/filesystem/workspace.walk_files`.
  Excluded folders are never entered, and symbolic links are never followed or listed
  (SEC-7).
- New projects get the default exclusions `.git`, `venv`, `.venv` and `__pycache__`
  (`DEFAULT_EXCLUSIONS`). They are stored in the project's settings, so the user can remove
  them (FR5.21). Nothing else is excluded.
- Uploads are also checked against 50 MB and 500 Python files when the archive arrives
  (`persistence/filesystem/archives.py`, M6, FR3.17). That checks the whole archive. The
  scan-time check above counts only the files left after the exclusions.
- **Nothing left after the exclusions.** The SRS does not say what happens. CodeAudit
  fails the scan with "No Python files to analyse after exclusions." Because the scan
  fails, earlier findings stay unchanged (FR12.7).
- **mypy.** The static tools get explicit lists of target files, run in the snapshot
  folder, and never get the folder itself. mypy runs with `--follow-imports=silent`, so it
  may read an excluded module for type information, but it reports nothing in it. No
  finding is raised in an excluded file (FR5.20).
- M12's duplication and unused-code checks read every *indexed* file for context and
  report only in target files. Excluded files are not in the index, so they are not read.

## Parsing

`parse_file()` reads each target file as bytes through `persistence/filesystem/workspace.py`
and never imports or runs it (CON-3, SEC-7). No `compile()`, `exec`, `importlib` or
`tokenize.open()` is used; files such as `conftest.py`, `setup.py` or `sitecustomize.py`
are indexed like any other file.

- **Encoding.** Detected the way Python does it (PEP 263, `tokenize.detect_encoding`): an
  encoding declaration in the first two lines, else a UTF-8 byte-order mark, else UTF-8.
- **Grammar.** `ast.parse(..., feature_version=(3, 12))` (OE-10). On a newer interpreter
  this is best effort, not an exact copy of the 3.12 parser. The tests show that 3.13 type
  parameter defaults and the 3.14 unbracketed `except` and t-strings are rejected on
  Python 3.12 and 3.13, and the acceptance run uses Python 3.12 (CI).
- **Failures.** Each becomes a `ParseFailure`, a PARSE_FAILED scan warning (FR11.3), and
  the other files are still indexed. If no file can be parsed, the scan fails with "No
  Python file could be parsed." (`test_nothing_parses_fails_the_scan`).

| Failure | Reason text |
| --- | --- |
| Syntax error, a NUL byte, too many nested brackets | `syntax error at line N` |
| Syntax newer than Python 3.12, on Python 3.13+ | `syntax error at line N (syntax newer than Python 3.12)`. Python 3.12 itself gives the plain text |
| Unknown declared encoding | `cannot be decoded (unknown encoding)` |
| UTF-8 byte-order mark with a different declaration | `cannot be decoded (byte-order mark conflicts with the encoding declaration)` |
| Bytes that are not valid in the file's encoding | `cannot be decoded (invalid bytes for its encoding)` |
| Parser stack overflow (`MemoryError`) or `RecursionError` while parsing or collecting records | `is too deeply nested to parse` |

The reason texts never quote repository text, not even the declared encoding name.
