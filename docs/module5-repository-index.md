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
| `names`, `aliases`, `level`, `type_only`, `kind` | ImportInfo | Imported names; `(name, alias)` pairs for names imported with `as` (empty when none); relative-import level; imports under `if TYPE_CHECKING:` (no graph edge); and the import kind (see "Imports and graph") |
| `symbol_info` | ModuleInfo | One `SymbolInfo(name, kind, lineno)` per module-level symbol; see `docs/analysers.md` |

## Symbols

`ModuleInfo.symbol_info` holds one `SymbolInfo(name, kind, lineno)` for each name a file
binds at module level. `ModuleInfo.symbols` holds the same names, in the same order, as plain
strings. The kinds and line rules are in `docs/analysers.md` ("Symbols and locations").
Imports under `if TYPE_CHECKING:` are left out, because they don't exist at run time. Names
inside classes and functions are not symbols.

## Imports and graph

Every import statement becomes one `ImportInfo` on the importing module's `ModuleInfo`:

| Field | Holds |
| --- | --- |
| `module` | Absolute dotted name; a relative import is resolved against the importing module |
| `names` | Names after `from module import`; empty for `import module`. `*` is left out |
| `lineno` | Line of the import statement |
| `level` | Number of leading dots of a relative import; 0 for an absolute import |
| `aliases` | `(name, alias)` pairs for names imported with `as` |
| `kind` | `runtime`, `conditional` or `type_only` |
| `type_only` | `True` exactly when `kind` is `type_only` (kept for existing readers) |

**Kinds:**

- `type_only`: inside an `if TYPE_CHECKING:` body, also when that `if` is nested in another
  block or a function. It never runs.
- `conditional`: inside a module-level or class-level `if`, `elif` or `else` body, or a
  `try`, `except`, `else` or `finally` body (for example `try: import ujson` with
  `except ImportError: import json`). The `else:` of `if TYPE_CHECKING:` is conditional,
  not type-only.
- `runtime`: everything else. Imports inside a function body are `runtime`, even under an
  `if` in that function, because they run whenever the function is called.

**TYPE_CHECKING detection.** The collector remembers which local names mean
`TYPE_CHECKING`. These count: a bare `TYPE_CHECKING`; any name from
`from typing import TYPE_CHECKING as TC` (also `typing_extensions`); and
`<name>.TYPE_CHECKING` where `<name>` is `typing`, `typing_extensions` or an alias from
`import typing as t`. Another `x.TYPE_CHECKING` (for example a project setting) does not
count.

**External and unresolved imports.** Standard-library and third-party imports, and imports
that match no repository module, stay in `module.imports` but give no graph edge. A later
incremental update can still resolve them.

**Graph edges.** `get_import_graph()` has one node per repository module (also modules with
no imports) and one edge `(importer, imported)` per module pair with at least one resolved
import, type-only imports included. Each edge holds:

| Attribute | Holds |
| --- | --- |
| `imports` | Every `ImportInfo` between the two modules, in line order. Nothing is overwritten |
| `lineno` | The smallest line among `imports` |
| `type_only` | `True` only when every import on the edge is type-only |

The graph records what the code imports. Each analyser applies its own policy to it: M11,
for example, leaves out type-only edges (see `docs/analysers.md`).

## Hand-off

How M7 runs M5 and passes its result to the analysers (FE-4, FR11.5, FR7.1, FR7.2, FR12.7):

- **Stages.** M7 sets the scan stage to INDEXING, calls `build_index`, and sets ANALYSING
  only after the index is built and at least one file parsed. No analyser starts before
  ANALYSING.
- **Who computes what.** M5 returns the index and its `parse_failures`. M7 computes the
  target files: the parsed target files, cut to the changed files in a diff-aware scan.
- **One context.** Every analyser gets the same `AnalysisContext`: the same read-only index
  object and the same `target_files` tuple, so no analyser can change what the next one
  reads.
- **Targets and context are separate.** `target_files` is what to report on; the index is
  the repository-wide context (imports, duplicates, unused code) and covers every file,
  also in a diff-aware scan.
- **M7 owns the rest.** Run status, durations, failures and the 30-minute deadline stay in
  M7. M7 passes its deadline check to `build_index(..., check=check_time)`; M5 calls it
  before each file and lets what it raises pass up. On a timeout the scan is FAILED with
  "Exceeded the 30-minute limit.", finding statuses are unchanged, and the snapshot is
  removed.
- **Saving.** `build_index` builds the index only at the end, so a stopped build leaves no
  index. An index is saved only after a successful build: `_save_index` runs after
  aggregation of a completed full scan. A timed-out or failed indexing step never saves
  one, and the project's saved index fields stay unchanged
  (`test_timeout_during_indexing_fails_safely`).

## Saved index format and storage

A completed full scan saves its index in Repository Storage (SDS 3.5) and records it on the
project (`projects.index_path`, `index_revision`, `index_exclusions_hash`, SDS 3.5.8).
Diff-aware scans reuse it (FR11.4, `saved_index.load`).

- **Format.** `saved_index.to_data(index, revision, exclusions_hash)` gives plain JSON data,
  saved gzip-compressed (`encode`). `FORMAT` is the version, now 5; it is raised whenever the
  saved shape or the indexer's output changes, and a saved index of any other version (or
  another grammar) is not used.
- **Stored:** `format`, `grammar` (3.12), `revision`, `exclusions_hash`, every module record
  (metadata, classes, functions and methods with qualified names, lines and flags,
  `SymbolInfo` symbols, and every import with its kind, level, names, aliases and line,
  unresolved imports included), the parse failures, and the edges as
  `[importer, imported, [every import line], type_only]`.
- **Not stored:** syntax trees, source text, paths on disk or any non-JSON value. JSON is
  never pickle, so loading cannot run code (CON-3). Trees and sources are rebuilt by parsing
  each file, so a loaded index has empty `trees` and `sources`.
- **Loading.** `saved_index.from_data(data, root)` rebuilds the read-only records and the
  graph with the same helper as `build_index` (`index.build_graph`), so the two cannot drift
  apart. It raises `ValueError` for another version, a missing key, a wrong type, or saved
  edges that differ from the edges rebuilt from the imports. `decode` turns any such error,
  and bad gzip or JSON, into "not usable".
- **Exclusions hash.** `exclusions_hash(patterns)`: strip each pattern, drop blanks and
  duplicates, sort, and take the SHA-256 of the JSON list. The same set in any order gives
  the same hash.
- **Keys.** Everything lives under `index/{user_id}/{project_id}/`.
  `persistence/storage/index_store.py` writes each save under a new key
  (`index/{user_id}/{project_id}/{uuid}.json.gz`), so the previous index is never
  overwritten while the new one is written; `read` raises `FileNotFoundError` for a missing
  key; `delete_others` removes every other key under the project's prefix; and
  `delete_project_indexes` and `delete_user_indexes` remove a project's or a user's indexes.
- **Atomic local writes.** `LocalFileStore.put` copies to a temporary file in the same
  folder and renames it into place, so an interrupted write leaves the old file intact (this
  also protects uploaded archives). The database backend writes inside the caller's
  transaction.

## Saving, loading and deleting

- **When.** Only after a full scan has finished as COMPLETED or COMPLETED_WITH_WARNINGS
  (`workflows/scan.py`, `_save_index`). A FAILED or timed-out scan, and a diff-aware scan,
  save nothing.
- **Save order** (`saved_index.save`):
  1. encode the index (`to_data`, JSON, gzip) and check the bytes load back;
  2. write them under a new key with `index_store.write` (the previous index is untouched);
  3. lock the project row (`projects_repo.get_for_update`) and compare `index_path` with
     the value read when the scan started;
  4. if they match, write `index_path`, `index_revision` and `index_exclusions_hash`
     (metadata last) and commit; if not, another job saved a newer index meanwhile, so the
     new blob is deleted and the metadata is left alone;
  5. `index_store.delete_others` removes every other blob under the project's prefix
     (older and orphaned ones).
- **Compare-and-set guard.** Revisions such as commit SHAs can't be ordered, so the check is
  "the index this job started from is still the current one", made under the row lock.
- **On an error** the new blob is deleted, the old metadata stays, a warning is logged and
  the scan still completes. The next diff-aware scan then builds the index in full.
- **Loading** (`saved_index.load_index(uow, project, revision, exclusions_hash, root)`)
  returns None, meaning "build the full index", and logs the reason at info level, when:
  - `index_path` is empty, or there is no revision;
  - the key is not under this project's `index/{user_id}/{project_id}/` prefix
    (cross-project or cross-user);
  - `index_revision` or `index_exclusions_hash` on the project differs from the scan's;
  - the blob is missing or unreadable;
  - gzip or JSON fails, or `from_data` rejects the data (corrupt or another format
    version);
  - the data's own `revision` or `exclusions_hash` differs.
  It never raises. Diff-aware scans (FR11.4, Phase 9) use it through `saved_index.load`,
  which returns the saved entries for the incremental update.
- **Deleting.** Deleting a project removes `index/{user_id}/{project_id}/` in the same
  transaction, before the row (`index_store.delete_project_indexes`). Deleting an account
  removes `index/{user_id}/` (`index_store.delete_user_indexes`).
- **Access.** No API route returns a saved index. Only the worker reads it, through the
  owning project's row, and `load_index` rejects keys outside that project's prefix.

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
  `tests/unit/repository_parser/test_repository_index.py` runs M8, M9 (fake predictor), M11 and M12 and checks
  that every tree is unchanged.

Only `index.py` builds index records, plus `saved_index.decode`, which rebuilds the frozen
records from a saved index.

## Discovery and exclusions

M5 indexes only the files it is given. Discovery, exclusions and limits happen once, in
M7's target selection (`business/services/scans/targets.py`), right after M6 prepares the
snapshot (`business/services/analysis/snapshot.py`) and before indexing
(FE-1, FR11.1, FR5.19 to FR5.21, FR12.3).

| Module | Owns |
| --- | --- |
| M6 | The snapshot (ZIP extraction or GitHub download) and, for diff-aware scans, the change set |
| M7 | `select_targets()` in `business/services/scans/targets.py` (since M6 Phase 4A; before that `collect_targets()` in `snapshot.py`): the target-file list from the project's exclusions (`is_excluded`), the 50 MB and 500-Python-file limits after exclusions (FR12.3), and the failed scan when no file is left |
| M5 | `build_index()` on exactly the target files. No limits, no exclusion logic, no folder walking |
| M13 | Never marks a finding Fixed in a file that was not covered (FR17.4) |

- `select_targets()` walks the snapshot with `persistence/filesystem/workspace.walk_files`.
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

## Parse failures

A file that cannot be read or parsed becomes a `ParseFailure` (FE-3, FR11.3):

| Field | Holds |
| --- | --- |
| `path` | Repository path of the file |
| `message` | The reason text from the table above |
| `line` | Line of a syntax error; `None` for the other categories |
| `category` | `syntax`, `newer_syntax`, `encoding` or `too_deep` |

- `syntax`: not valid Python 3.12. `newer_syntax`: rejected by the 3.12 grammar but
  accepted by the worker's own interpreter, found by a second `ast.parse` without
  `feature_version` (parsed only, never run). `encoding`: the file cannot be decoded.
  `too_deep`: too deeply nested to parse or to walk.
- **Python 3.12 note.** On a 3.12 interpreter the second parse fails too, so newer syntax
  is reported as `syntax` there. The worker image runs 3.12, so expect `syntax` in
  production; the tests accept either value on 3.12.
- **Warnings, not findings.** Each failure is a scan warning shown on the scan page
  (MK7.1): `{"type": "PARSE_FAILED", "file", "message", "line", "category"}`. The other
  files are still indexed and analysed, and the scan ends `COMPLETED_WITH_WARNINGS`.
- **Not covered.** A failed file gets `PARSE_FAILED` coverage for every analyser, so M13
  never marks its earlier findings Fixed (FR17.4, REL-3).
- **Nothing parses.** If no file can be parsed, the scan fails with "No Python file could
  be parsed." A failed scan changes no finding status.
- **Rule for incremental updates (Phase 9).** When a file that was valid in the saved index
  now fails, drop its old module and its graph edges, record the failure, and leave it
  out of coverage. `build_index` re-parses every file, so this holds today;
  `test_pr_scan_file_now_broken_is_not_stale` guards it.
