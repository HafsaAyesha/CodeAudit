# Module 6: Repository Integration

This document grows with the M6 plan; Phase 8 completes it.

## M6/M7 boundary (M6 Phase 4A)

Module 6 gets the code into a new temporary workspace. Module 7 decides which files a job
analyses. Every caller (`workflows/scan.py`, `workflows/fix_generation.py`,
`workflows/fix_validation.py`) calls the two in this order, inside the block that deletes the
workspace:

```python
snapshot = prepare(uow, project, ref=ref)                    # M6
selection = select_targets(snapshot.root, exclusions)         # M7
```

| Module | Function | Returns | Owns |
| --- | --- | --- | --- |
| M6 | `services/analysis/snapshot.py::prepare(uow, project, ref=None)` | `Snapshot(workspace, root, revision, source_type)` with `cleanup()` | Local archive copy or GitHub download (access checked again, branch head resolved when `ref` is None), safe extraction, the 200 MB download cap and the extraction size check (FE-2, FR10.3, FR10.4) |
| M7 | `services/scans/targets.py::select_targets(root, exclusions)` | `TargetSelection(target_files, extracted_size, python_file_count)` | Exclusions, the 50 MB and 500-Python-file limits after exclusions, and "no Python files left" (FR12.3) |

Both raise `SnapshotError` (defined in `snapshot.py`); its message becomes the job's failure
reason. If `prepare` fails it removes its own workspace. If `select_targets` fails, the caller's
cleanup removes it.

Revisions: a full GitHub scan passes `ref=None` and stores the resolved branch head; a
diff-aware scan passes the head SHA saved when it started; fix generation and validation pass
the scanned commit for GitHub projects; a local project always uses its latest version
(`v<N>`).
