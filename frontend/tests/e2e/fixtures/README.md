# E2E fixture repositories

Small, committed ZIP archives used by the Playwright E2E tests. They are uploaded to the
isolated E2E stack only. To check their contents: `unzip -l <file>` or `unzip -p <file> app/a.py`.

| File | Contents | Used by |
|---|---|---|
| `sample-repo-v1.zip` | `app/a.py`: `def run(x): return eval(x)`; `app/b.py`: a function with a bare `except:` | E2E-02 to E2E-06 |
| `sample-repo-v2.zip` | Same as v1, but `app/a.py` returns `int(x)` (the eval is fixed); `app/b.py` unchanged | E2E-05 |
| `no-python.zip` | `README.md` and `notes/data.txt`, no `.py` file | E2E-02 (rejected upload) |

What a full scan of `sample-repo-v1.zip` reports with the real analysers (ML has no model in the
E2E stack):

- Started from the UI (Static Analysis only, the one analyser the UI offers while it is scoped to
  M1, M5, M6 and M8): 2 Open findings, CA-SEC-001 "Unsafe code execution" (CRITICAL) at
  `app/a.py:2` and CA-REL-001 "Bare except" (LOW) at `app/b.py:4` (E2E-03, E2E-06 scan 2).
- Started through the API with Static Analysis, Architecture and SE Standards (`SCAN_ANALYSERS` in
  `support/api.ts`): 6 Open findings, the two above plus missing-docstring and unused-code
  findings (E2E-04 to E2E-06 setup).

`support/fixtures.ts` holds the values the tests assert on.
