# Module 8: Static Analysis Engine

This page records how Module 8 behaves after the owner's review of 9 December 2026. It covers
what each rule detects, what it does not, how Module 8 connects to the other modules, and
the measured results for BO-3 and PER-5. The rule-to-tool table is in [analysers.md](analysers.md).

Code:

| File | What it holds |
|---|---|
| `backend/app/business/services/analysis/analysers/static.py` | The analyser: it runs the checks and tools and merges their results |
| `backend/app/business/services/analysis/analysers/_ast_checks.py` | CodeAudit's own AST and control-flow checks |
| `backend/app/business/services/analysis/analysers/_flow.py` | Limited reaching-value analysis |
| `backend/app/business/services/analysis/redaction.py` | The redaction boundary |
| `backend/app/persistence/static_tools/runner.py` | Runs the tools as separate processes |

## 1. Scope: 24 rules, not 79 detectors

The 79-pattern bug list maps concrete examples to the 24 approved rules. Several patterns
share one check, some come only from a tool, and some are only partly covered. The patterns
below were considered and are **not** detected. They are outside the approved 24-rule scope,
and no claim is made that they are found:

| Pattern | Why it is excluded | Owner if ever added |
|---|---|---|
| HTTP request without a timeout (Bandit B113) | Not one of the 24 rules | M8, only if the SRS adds it |
| `assert` used in production code (Bandit B101) | Not one of the 24 rules | M8, only if the SRS adds it |
| Path traversal (CWE-22) | Needs source-to-sink reasoning across functions. Checking `open()` alone would not find it | Future, would need taint analysis |
| XSS and unescaped template rendering | Needs framework-aware taint analysis | Future |
| Unused variables and parameters | Maintainability | M12 (CA-SE-008 covers unused code) |
| Redefined built-ins and shadowed names | Maintainability and convention | M12 |
| Duplicate branches | Maintainability | M12 |
| Late-binding closures, mutation during iteration | Not in the 24 rules | Future rules, not current coverage |

### Claims that need qualifying

- **CA-SEC-001.** The rule reports only non-constant input (owner decision, 9 Dec 2026). Constant `eval("1+1")` and `exec("print(1)")` are not reported, and neither is a name that holds a constant on every path. Bandit B102 and B307 only confirm an AST finding.
- **CA-SEC-002.** It reports where the SQL is executed. If the SQL was built in a variable first, `evidence.flow` gives the line where it was built. Bandit B608 reports the building line; it is merged into the execute-line finding (separate-line case) or joins it (same-line case). B608 never creates a finding on its own, because it also reports SQL-like text in log messages. SQL built in one function and executed in another is not followed (LI-2).
- **CA-SEC-003.** This covers `os.system`, `os.popen`, `subprocess.getoutput` and `getstatusoutput`, and the `subprocess` calls with `shell=True`, but only for non-constant commands. Bandit B602 and B605 only confirm. `os.popen2` to `popen4` are Python 2 and are not claimed.
- **CA-SEC-004.**
  - The AST check covers a string of 8 or more characters, with no spaces and not a placeholder, used with a secret-looking name in an assignment, keyword argument, default, dict value or comparison.
  - A placeholder is a known word (`changeme`, `example` and others), or a whole value in an instructional shape (Phase 12 correction): `<your-api-key>`, `${DB_PASSWORD}`, `{{ secret }}`, `{api_key}`, `%(password)s`, a masked value such as `********` or `xxxx-xxxx`, `your-api-key` / `YOUR_TOKEN`, `api_key_here`, and `replace-me` / `insert_your_key`. Only the whole value is matched, so a real secret that contains one of these words is still reported.
  - detect-secrets runs every plugin. Its high-entropy plugins count only on a line that has a secret word.
  - Bandit B105 to B107 only confirm.
  - A test plants one secret for each of the 17 detect-secrets plugin families and checks that each is found and masked.
- **CA-SEC-005.**
  - The AST check covers `pickle.load(s)`, `marshal.load(s)`, `dill.loads`, and `yaml.load` / `yaml.load_all` without a safe Loader.
  - Bandit B301, B302 and B506 still create findings, so `pandas.read_pickle`, `shelve.open`, `jsonpickle.decode`, `dill.load` and `pickle.Unpickler` are found only through Bandit.
- **CA-SEC-007.**
  - The AST check covers `random.random`, `randint`, `choice`, `choices`, `randrange`, `getrandbits`, `sample`, `uniform`, `triangular`, `randbytes` and `Random`, but only when the value flows (within 4 parent nodes) into a name with one of the words token, password, secret, key, nonce, salt, otp or session.
  - Bandit B311 only confirms.
  - The name is split into words at underscores, dots, digits and camelCase (Phase 12 correction). A security word must be a whole word (`session_id`, `sessionKey`, `reset_tokens`), or end a word whose start is a known prefix (`apikey`, `authtoken`, `csrftoken`). A name that only contains the letters, such as `keyboard_layout`, `monkey` or `tokenizer`, is not reported.
  - A name such as `sort_key` is still a known false positive: "key" is a whole word in it.
- **CA-BUG-007.**
  - It reports the first statement after `return`, `raise`, `break` or `continue`, and only the first one in that block.
  - It also reports the first statement after a compound statement that cannot complete normally, and the message names the construct and its line:
    - `if`/`else` when both branches end;
    - `with` when its body ends;
    - `try` when its `finally` ends, or when the body (or its `else`) and every handler end;
    - `match` with an unguarded `case _` (or capture pattern) when every case ends;
    - `while True`, or another truthy constant, with no `break` of its own.
  - A `break` belongs to the innermost loop around it. A `break` in an inner loop's body, or in a nested function or class, does not leave the outer loop. A `break` in an inner loop's `else` block does leave it, because that block runs after the inner loop has finished.
  - It is not a general control-flow proof. `for` loops and ordinary `while` loops are assumed to complete. A `with` whose context manager suppresses exceptions (such as `contextlib.suppress`) is still treated as ending when its body ends.
  - Helpers: `_ends(stmt)`, `_ends_block(body)`, `_live_prefix(body)` and `_own_breaks(loop)`. They are tested in `tests/unit/static_analysis/test_static_controlflow.py`.
- **CA-BUG-006.**
  - Only live code counts. A `return` after a terminal statement in its own block (for example, a bare `return` after `return 1`, after an `if`/`else` that returns or raises, or after `while True`) is dead and is not a return path.
  - A `yield` anywhere, even in dead code, still makes the function a generator, as it does in Python, so the function is not checked.
  - It remains a warning heuristic, not proof of a defect: a function that returns a value on some paths and falls off the end on others is often a bug, but sometimes intended.
- **CA-BUG-009.**
  - It reports imports of modules inside the repository's own packages that do not exist.
  - It also reports `from pkg.mod import name` when `pkg.mod` exists but binds no such name at top level. A module with `import *` or a module-level `__getattr__` is skipped.
  - It never checks dependency direction or layers. That is Module 11's job (see section 3).

### Bandit roles

CodeAudit's own checks define each security rule; Bandit cannot change a rule's meaning by
changing version (owner decision, 9 Dec 2026). Every Bandit code Module 8 runs has exactly one
role (`CONFIRM_ONLY_BANDIT` and `INDEPENDENT_BANDIT` in `static.py`). Other Bandit codes,
such as B404 and B607, are ignored.

| Code | Rule | Role | What it does |
|---|---|---|---|
| B102 | CA-SEC-001 | Confirm-only | `exec`. Adds `bandit:B102` to the AST finding on a non-constant argument. |
| B307 | CA-SEC-001 | Confirm-only | `eval`. As B102. |
| B602 | CA-SEC-003 | Confirm-only | `subprocess` with `shell=True`. Constant commands are not reported. |
| B605 | CA-SEC-003 | Confirm-only | `os.system`, `os.popen` and other shell starters. Constant commands are not reported. |
| B311 | CA-SEC-007 | Confirm-only | Any `random` call. Only values flowing into a security name are reported. |
| B608 | CA-SEC-002 | Confirm-only | SQL-like text built with formatting. Joins the execute-line finding, including through `evidence.flow`; text in a log message is not reported. |
| B105 | CA-SEC-004 | Confirm-only | Password-like assignment or comparison. Placeholders and names such as `TOKEN_URL` are not reported. |
| B106 | CA-SEC-004 | Confirm-only | Password-like keyword argument. As B105. |
| B107 | CA-SEC-004 | Confirm-only | Password-like default. As B105. |
| B301 | CA-SEC-005 | Independent | pickle, `dill.load`, `pickle.Unpickler`, `shelve.open`, `jsonpickle.decode`, `pandas.read_pickle`. |
| B302 | CA-SEC-005 | Independent | `marshal`. |
| B506 | CA-SEC-005 | Independent | `yaml.load` without a safe loader. |
| B303 | CA-SEC-006 | Independent | MD2, MD4, MD5 and SHA1 in PyCrypto, Cryptodome and `cryptography`. |
| B324 | CA-SEC-006 | Independent | `hashlib` MD4, MD5 and SHA1 unless `usedforsecurity=False`. |
| B501 | CA-SEC-008 | Independent | `verify=False` on requests and httpx calls. |

- A confirm-only code adds its source to the CodeAudit finding on the same line (or, for
  B608, the line in that finding's `evidence.flow`). With no such finding, it is dropped.
- An independent code creates a finding with the catalogue's rule and severity, and merges
  with the AST finding on the same line when there is one, so one defect gives one finding.
- The AST checks were widened so the confirm-only change lost no coverage: `subprocess.getoutput`
  and `getstatusoutput`; `random.uniform`, `triangular`, `randbytes` and `Random`; secrets in
  keywords, defaults, dict values and comparisons. The tier-2 APIs were not added to the AST
  checks; Bandit remains their source.
- **Version control.** Bandit is pinned at `bandit==1.9.4` in `pyproject.toml`. An upgrade
  fails `test_bandit_is_pinned_and_matches_the_recorded_bo3_evaluation` until the tier-2 tests
  pass on the new version and BO-3 is run again with its results committed under
  `backend/pipeline/results`.
- `tests/business_rules/static_analysis/test_bandit_roles.py` checks this table against the code, and for each
  confirm-only code: Bandit reports both forms, the unsafe form gives exactly one finding
  with the right rule, severity, location, snippet and `bandit:<code>` source, and the safe
  form gives none. The tier-2 cases are in `tests/unit/static_analysis/test_static_engine.py`.

## 2. Detection techniques

All three techniques are intra-procedural (LI-2). Nothing in the repository is imported or run.

- **AST rules.** These are checks on single nodes, matched by dotted name. Names bound by absolute imports are normalised first (`import subprocess as sp` makes `sp.run` match as `subprocess.run`; `from pickle import loads` makes `loads` match as `pickle.loads`). A name bound to two different modules in one file is not normalised.
- **Control-flow rules.**
  - `_ends(stmt)` answers "can control reach the next statement?" for `if`, `try`, `with`, `match` and `while True`.
  - `_always_returns(body)` answers "does every path leave the function by return or raise?". It ignores dead code, so code that cannot run never causes a CA-BUG-006.
- **Definite assignment for CA-BUG-008** (`_definite.py`, added 13 December 2026 after the Phase 12 corrections). For each function on its own, it follows every path from the start and reports the first read of each local name that some path reaches before the name is assigned. It adds to Pylint's E0601 and E0606: `+=` on an unbound name, a name assigned in only some `match` cases, a name assigned only in a `while` or `for` body, and a name assigned in `try` and read in a handler, in `finally`, or after a handler that does not leave the block. When both report the same line, the findings merge (sources `ast` and `pylint:...`).
  - **Paths that stop.** `return`, `raise`, `break`, `continue`, `sys.exit`, `os._exit`, `exit`, `quit`, `os.abort`, a method call named `fail`, `skip`, `skipTest`, `xfail` or `abort`, and a call to a function of the same file that never returns (annotated `NoReturn` or `Never`, or with no `return` and no path to the end of its body).
  - **Loops.** A `for` over a non-empty literal list or tuple, or over `range(N)` with a positive constant N, runs at least once. `while True` ends only by `break`. The `for` target read after the loop is not reported (a common idiom).
  - **Conditions.** A second `if` with exactly the same condition as an earlier one is taken to go the same way. A `match` whose cases are all members of one class (`case Colour.RED`) may be exhaustive, so its no-match path is not assumed.
  - **Not covered.** Module-level code and class bodies (Pylint checks those), reads inside nested functions, lambdas and classes, related conditions written differently (`if a:` then `if not a: return`), helpers in other files or methods that always raise unless named as above, and `with` blocks whose context manager suppresses exceptions.
  - **Noise check (development evidence).** No findings on CodeAudit's own backend (232 files). On 808 files of installed libraries (Pylint, SQLAlchemy, FastAPI, Celery, Bandit, Alembic) it reported 85 reads. The ones sampled are paths that are possibly unbound to a static reader, mostly after a handler that calls a helper from another file that always raises.
- **Limited one-step reaching-value analysis** (`_flow.py`). This is not taint analysis and not interprocedural data flow. For a plain name used at a sink, it finds the assignments in the same scope that can reach that use:
  - **Scope.** The innermost function, class body or module. Nested function and class bodies are never entered. Module-level code is its own scope, and a class body is its own scope: a class attribute is not a local of its methods.
  - **Unknown values.** Parameters, globals, closure variables, names used inside a lambda, comprehension variables (except in a comprehension's first iterable, which Python evaluates in the enclosing scope: `g(c)` in `[x for c in g(c)]` sees the outer `c`), `for` targets, `with ... as`, `except ... as`, match captures, unpacking (`a, b = ...`), imports and call results are unknown. An unknown value is never treated as constant.
  - **Assignments.** Statements are followed in order, and a plain assignment (`x = ...`, `x: T = ...`) replaces earlier values. `q += x` extends each value `q` may hold. A walrus assignment (`(c := ...)`) is added to the values `c` may hold, never replaces them, because it may sit in a short-circuited expression.
  - **Branches.** `if`, `match` and `try` merge every branch that can fall through. A branch that returns, raises, breaks or continues adds nothing after it. A `match` without an unguarded `case _` also keeps the values from before it.
  - **Exceptions.** A handler sees every value the `try` body can hold, `else` sees the values at the end of the body, and `finally` sees both the normal and the exception paths.
  - **Loops.** Loop bodies are iterated to a fixed point. States only grow and are finite (one definition per statement), so this always terminates. The back edge carries every state seen in the body, which may over-approximate but never misses a value.
  - The answer is "may": a sink is unsafe if any reaching value is unsafe, and constant only if every reaching value is proven constant.
  - **CA-SEC-002.** The finding is on the execute line. `evidence.flow` holds `name`, `line` (the first line that formats non-constant text into the SQL) and `lines` (every such line). `q += " LIMIT 1"` adds only constant text, so it is not such a line, and constant SQL built with `+=` is not reported.
  - **Constant composition (Phase 12 correction).** SQL composed only of constants is not reported: string constants, local names that hold a constant on every path, and module-level names assigned only a string constant (never through `global`, an import, a loop or `+=`, and not shadowed by a parameter or local), joined with `+`, `%`, f-strings or `str.format`. Anything else may vary and is reported as before. SQL words are still looked for only in the literal text of the expression, so `execute(BASE + name)` with every SQL word inside `BASE` is not reported (unchanged limit).
  - **Bandit B608.** Bandit's result on a line in `evidence.flow.lines` joins that execute-line finding, and its result on the execute line itself joins the same finding. A B608 result anywhere else, such as SQL-like text in a log call, is dropped and never merged into an unrelated finding.
  - **Limits.** A second variable is not followed (`a = f"..."; b = a; execute(b)` is not reported), nor a value built in another function (`execute(build(x))`). `q = q + x` is a plain assignment, not followed through `q`'s earlier value. `del` is ignored.
  - `tests/unit/static_analysis/test_static_flow.py` covers each of these.
- **Resource release (CA-REL-003).** The resource calls are `open`, `io.open`, `socket.socket` and `sqlite3.connect`, also through import aliases (`from sqlite3 import connect`). A result assigned to a plain name (`x = ...` or `x: T = ...`) is not reported only when one of these approved patterns holds:
  - it is inside a `try` body whose `finally` calls `x.close()` unconditionally;
  - it is directly followed by such a `try`, by `with x:` or by `with closing(x):`;
  - it is acquired in the `with` statement itself (`with open(p) as x:`, `with closing(open(p)) as x:`);
  - it is directly followed by `return x`, `yield x` or `obj.attr = x` (ownership moves to the caller or the owning object).

  A result never assigned to a name (Phase 12 correction) is reported on the acquisition line when:
  - a method is called on it, as in `open(p).read()` or `sqlite3.connect(db).execute(...)`, except `.close()` itself;
  - it is passed as an argument or keyword to a function, as in `json.load(open(p))` or `csv.reader(open(p))`;
  - it is discarded as a statement of its own: `open(p)`.

  It is not reported when any expression around it is a `with` item (`with closing(open(p))`, `with io.TextIOWrapper(open(p, "rb"))`), or when it is passed to a class (a CapWords name such as `io.TextIOWrapper(open(p))` or `Reader(open(p))`), which is taken as handing it to an object that may close it. `return open(p)` and `yield open(p)` hand it to the caller, as before. Other inline uses (in a container, a comparison or a default) are not checked.

  Anything else assigned to a name is reported on the acquisition line. That includes a `close()` without `finally`, a close only in a branch, a conditional close in `finally`, a close in a nested function, and any statement between the acquisition and its protection, because an exception there leaks the resource. A whole-function search for `close()` is never used.

  This is a supported-pattern check, not resource-lifetime or ownership analysis, and it cannot prove release on every path. Known limits, each pinned by `tests/unit/static_analysis/test_static_rel003.py`:

  | Limit | Example | Result |
  |---|---|---|
  | Aliases | `y = x` then `finally: y.close()` | Reported (false positive) |
  | Branch reassignment | `x = open(a)`, `if c: x = open(b)`, then try/finally | Both lines reported; the second is a false positive |
  | None-guarded close | `x = None`, then `finally: if x is not None: x.close()` | Reported (false positive) |
  | Transfer into a constructor or container | `return Reader(x)`, `self.items.append(x)`, `self.items[k] = x` | Reported (false positive when the receiver closes it) |
  | Caller-side cleanup | a helper returns `x`; its caller never closes it | Not reported (false negative): the helper is not a known resource call |
  | Exception paths outside the patterns | closed in both `except` and `else` | Reported (false positive) |
  | Resource passed to a class | `Reader(open(p))`, `self.r = Reader(open(p))` | Not reported (false negative if the class does not close it) |
  | Resource passed to a function that keeps and closes it | `make_reader(open(p))` where `make_reader` owns the file | Reported (false positive) |

  Storing into a container item (`obj[k] = x`) was accepted as a hand-over before Phase 6. It is not an approved pattern, so it is now reported like `append`.

## 3. Module boundaries

| Pair | Boundary |
|---|---|
| M8 and M11 | CA-BUG-009 is a correctness check: the imported module or name does not exist. M11 judges dependency directions between modules that exist. A test checks that neither reports the other's case. |
| M8 and M12 | Mutable default arguments are CA-REL-004 in Module 8 only. Module 12 has no rule for them and must not enable Pylint W0102. Bare `except:` is CA-REL-001 in Module 8 only: Module 12's PEP 8 rule (CA-SE-011) skips pycodestyle E722 (`STYLE_CODES_OWNED_ELSEWHERE`), and `test_m8_and_m12_never_store_two_findings_for_one_defect` checks that one bare except gives one finding. A unit test checks that CA-REL-004 is the only rule that mentions mutable defaults, and an integration scan with STATIC and SE_STANDARDS checks that one mutable default gives exactly one stored finding. |
| M8 and M13 | Module 8 merges its own sources by (rule, file, line). `evidence.sources` names each detection mechanism once, in first-seen order: a second occurrence of the rule on that line, or a second report from the same tool, adds nothing (`tests/unit/static_analysis/test_static_sources.py`). The aggregator's identity is the fingerprint: rule, file, anchor (enclosing symbol and normalised line) and occurrence. Two analysers' findings merge only when all of these match, so different rules on the same line are never merged. |
| M8 and M4 | Fix validation runs the same `StaticAnalyser` on a patched copy. `AnalysisContext` needs no scan or database: `deadline` defaults to None. |

## 4. Interface and behaviour (SDS 3.4.1 extension notes)

**`AnalysisContext`.** Required fields:

| Field | Meaning |
|---|---|
| `root` | The snapshot folder |
| `index` | The M5 `RepositoryIndex` |
| `target_files` | The files to report on |
| `rule_settings` | Per-rule enabled flag and severity override |
| `thresholds` | Quality thresholds (used by M12) |
| `architecture` | Layer configuration (used by M11) |

Optional: `deadline`, a `time.monotonic()` value, or None for no limit.

**`AnalyserResult`.** `findings` is a list of `RawFinding`. `covered_files` lists the files actually analysed.

**`RawFinding`.**

| Field | Required | Meaning |
|---|---|---|
| `rule_id` | Yes | |
| `file_path` | Yes | |
| `line_start`, `line_end` | Yes (may be None) | |
| `message` | Yes | |
| `anchor` | Yes | |
| `evidence` | Yes (dict) | |
| `confidence` | No (always None for STATIC) | |
| `default_severity` | No (ML only) | |

**Evidence.**

- `snippet` is `{start_line, code}`.
- `sources` lists every engine that reported the finding, for example `ast`, `bandit:B608` or `pylint:no-member`.
- `flow` is `{name, line, lines}`, for CA-SEC-002 found through a variable.

The SDS defines `findings.evidence` as JSONB without fixing its keys, so `flow` is a CodeAudit extension of the evidence structure, not an SDS-required field.

**Tool failure.**

- A tool that exits with an unexpected code, prints invalid JSON or times out raises out of `run()`. STATIC is then recorded as Failed with the message, other analysers continue, and the scan ends Completed with Warnings.
- Output is checked before it is used. Bandit, detect-secrets and Pylint always print a JSON document, even when they find nothing, so empty output (`<tool> returned no output`) or a document without the expected shape (`<tool> returned output CodeAudit could not read`) is a `ToolError`, never "nothing found". mypy prints nothing when it finds nothing, so its empty output is a clean result. The messages name only the tool, never its output (`tests/functional/static_analysis/test_static_tool_output.py`).
- Partial STATIC results are never returned as a success.
- STATIC records no coverage in that scan, so its earlier findings stay Open and are not marked Fixed.

**Deadline.**

- Each tool call gets `min(TOOL_TIMEOUT_SECONDS, remaining)` seconds, where `remaining = int(deadline - time.monotonic())`.
- If `remaining <= 0`, the analyser raises `ToolError("Scan deadline exceeded")`.
- The deadline is checked before each tool starts and after it finishes.
- The orchestrator still enforces the 30-minute limit and discards partial results (FR12.7).

**Coverage.**

- Every target file is recorded as ANALYSED, or as SKIPPED if the analyser did not cover it.
- Files that failed to parse are recorded as PARSE_FAILED. They have no tree and are not sent to the tools.
- Findings in PARSE_FAILED or SKIPPED files are never marked Fixed.
- **Files a tool could not analyse.** Module 5 can parse a file that Bandit or Pylint cannot (for example, a coding cookie naming an unknown codec is ignored when Module 5 parses the decoded text, but both tools read the raw bytes and stop). Bandit 1.9.4 lists such files under `errors` (its parser failed, the file could not be read, or one of its checks raised) and still exits 0, or 1 when another file had issues; findings for other files are in the same report. Pylint reports them as E0001, F0001, F0002 or F0010 with an accepted exit code. STATIC leaves each such file out of its covered files, so it is recorded SKIPPED and its findings are never marked Fixed; findings already found in it, and all other files, are kept. A malformed `errors` list, or an error for a file the tool was not given, is a `ToolError`. The tool's reason is never stored. Tests: `tests/functional/static_analysis/test_static_unanalysed_files.py`.
- **Limit.** A SKIPPED file raises no scan warning: it shows only in the coverage records. detect-secrets reads every file Module 5 can parse (always valid UTF-8) and reports no per-file errors; mypy stops with exit code 2 on a file it cannot read, which fails STATIC as a whole. mypy exits 1 only after printing its errors, but any Python crash also exits 1 with nothing on stdout, so exit 1 with no output is a `ToolError` (`mypy exited with code 1 (...) and printed nothing`); exit 0 with no output is a clean result.

**Diff-aware scans.**

- `target_files` holds only the changed Python files, and only they produce findings and ANALYSED coverage.
- The index still covers the whole repository, so imports and symbols used by the changed files resolve. It is context only: no finding or coverage comes from an unchanged file.
- If no file in the repository parses, the scan fails at indexing. If only some files fail, they get PARSE_FAILED coverage and the scan continues.

**Redaction.**

- `redaction.redact()` is the single boundary. It runs inside `StaticAnalyser.run()`, again over every analyser's results before aggregation, and in fix validation. That is before fingerprints, storage, API responses, exports and PR comments.
- It masks:
  - string literals in the message and anchor of findings on secret lines;
  - the secret lines inside every snippet in the evidence, at any depth. A secret line with a string literal keeps its shape, with each literal shown as `"***"` and any trailing comment as `# ***`. Any other secret line (a comment, or a line inside a multi-line string such as a key block) is hidden completely;
  - each secret value wherever else it appears in the finding: every literal on a secret line, the text of a secret line with no literal, and every word of 12 or more characters in a secret line's comment. The last covers a token repeated on another line, because detect-secrets reports each value only once per file.
- Redaction is idempotent. `StaticAnalyser.run()` redacts its own results and the scan redacts every analyser's results again, so a masked line must stay masked, not become hidden.
- Secret lines come from two detectors:
  - **Always on (AST):** every string literal that is assigned, passed as a keyword, used as a default, used as a dict value or compared with a secret-looking name (`password`, `passwd`, `secret`, `token`, `api_key`, `apikey`, `private_key`, but not names ending `_url`, `_name`, `_field`, `_header`, `_env`, `_path`, `_file` or `_type`). It runs even when CA-SEC-004 or STATIC is switched off, and it marks every such literal, including short values and placeholders that CA-SEC-004 itself does not report.
  - **detect-secrets, only when CA-SEC-004 is enabled:** the lines it reports as CA-SEC-004, including secrets in comments and every plugin family tested (17). Its high-entropy results (`Base64 High Entropy String`, `Hex High Entropy String`) count only on a line that also contains a secret-looking name.
- Error text is redacted before it is logged or stored. `redaction.redact_text()` masks every quoted string and every value the AST detector identifies anywhere in the repository, quoted or not. It is used for analyser failures in scans and in fix validation. Tool errors no longer quote tool output at all (Phase 2).
- When an analyser, a scan or a fix validation crashes, the log keeps the stack and the exception type (`redaction.frames()`) but never the exception's message. The stored reason names only the type.
- detect-secrets runs with `--no-verify`, so no secret it finds is sent to a provider's API to check it.
- **What is not identified, and so not masked.** The guarantee covers identified secrets only; no detector can promise to find every secret. Not identified are:
  - with CA-SEC-004 disabled: secrets in comments, and any secret held by a name that does not look secret (for example `CHECKSUM = "9f8e..."` or `DSN = "postgres://user:pw@host/db"`);
  - with CA-SEC-004 enabled: a high-entropy string with no secret-looking name on its line (filtered to keep false positives down), and any secret that matches neither a detect-secrets plugin nor a secret-looking name;
  - a secret in a file that did not parse: the AST detector needs a tree, and M7 gives the file to no analyser, so no finding or snippet of it is produced.
  `tests/business_rules/static_analysis/test_redaction.py` pins these limits, so a change to them fails a test.
- Changing anchors changes the fingerprints of existing CA-SEC-004 findings once. The next scan marks the old rows Fixed and opens new rows for the same secrets.

## 5. Tests

| File | What it covers |
|---|---|
| `tests/unit/static_analysis/test_static_engine.py` | Each review edge case: reaching values (reassignment, branches, returning branches, loops, nested functions and classes, augmented assignment, module level, handlers), resource release (the review's example and 14 others), unreachable code (8 flagged, 5 not), Bandit confirm-only codes, B608 merging, the deadline, redaction with CA-SEC-004 on and off, every detect-secrets plugin family (17) in a comment, a fingerprint that does not change when the secret changes, the six tier-2 Bandit codes (finding, severity, location, source), the CA-REL-003 alias, reassignment, acquisition and ownership cases, the six correctness rules that had no test, and the M8/M11/M12 boundary |
| `tests/unit/static_analysis/test_static_rule_matrix.py` | Phase 9: one positive and one negative case for each of the 24 rules through the real tools (location, message, evidence, category, severity, no duplicates), rule enablement, tool failure, every Pylint and mypy code mapping, and the M9, M11 and M12 boundaries. The matrix is in [module8-rule-coverage.md](module8-rule-coverage.md) |
| `tests/business_rules/static_analysis/test_redaction.py` | Phase 4: redaction of message, anchor, snippet and nested evidence; error text quoted or not; crash frames without the message; CA-SEC-004 on and off with the documented limits; tokens in comments beside a literal and repeated on another line; idempotency; fix validation findings, analyser failures and crashes |
| `tests/integration/static_analysis/test_static_pipeline.py` | The real STATIC through M5, M7 and M13: parse failures, analyser failure, coverage, Fixed status, diff-aware targets, PR comments, redaction in the database, API (list and detail), CSV and JSON exports and GitHub, with CA-SEC-004 on and off, an unquoted secret in a tool error masked in the run record, warning and debug log, an analyser crash whose message never reaches the logs at debug level, and one finding for a mutable default with STATIC and SE_STANDARDS |
| `tests/unit/static_analysis/test_static_analyser.py` | The fixture repository, plugin isolation and duplicate module names |
| `tests/business_rules/static_analysis/test_per5_benchmark.py` | Phase 11: no tool starts after the deadline (fake clock), each tool's timeout is the time left, the benchmark uses Module 7's limit; the repository has exactly 300 files; CPU, CPU quota, memory, storage, Python and worker-name deviations; missing model, skipped and failed analysers; acceptance exits 1 when unmet; a valid result is saved and printed unchanged |

## 6. BO-3 accuracy

**Final evaluation (13 December 2026): see [module8-bo3-report.md](module8-bo3-report.md).** It used a fresh held-out split (484 files, 10 positives and 10 look-alikes per rule), was frozen before the run and was run once on Python 3.12.3:

- Overall recall was 95.45% and the false-positive rate 0.11%.
- CA-BUG-008 (50%) and CA-REL-003 (70%) are below the recall target.
- BO-3 is not marked Met.

The 9 December results below are history: that held-out split has been inspected and is now retired.

**Phase 12 corrections (after the final run).** The owner kept BO-3 Not Met, and these defects were then corrected: the CA-REL-003 unassigned resource gap, the CA-SEC-004 angle-bracket placeholder, CA-SEC-002 constant composition, and CA-SEC-007 substring matching. The corrections are described in section 1 and in the CA-REL-003 section. They have **not** been evaluated on held-out data:

- held-out v2 is spent, because its cases were inspected after the run;
- a new, frozen held-out split is needed before any new BO-3 decision;
- CA-BUG-008 was unchanged by the corrections. It was expanded afterwards, on the owner's instruction, by the definite-assignment check in section 2. That expansion has not been evaluated on held-out data either. On development evidence it finds every CA-BUG-008 case in the development split (3/3, previously 2/3) and the retired 9 December split (4/4), with no new false positives on either.

The one label error found after the run is recorded separately and does not change the conclusion (report section 9).

### 9 December 2026 (history)

**Method.** `uv run python -m pipeline.eval_static --split heldout` runs STATIC on labelled files in `backend/pipeline/data/static_eval/`.

- Each file lists every rule it must trigger, so one file can be a positive for several rules.
- A file is scored for every rule: it is a positive if it is labelled with the rule, otherwise a negative.
- Rates are reported per rule and overall (summed counts).
- "Look-alike" FPR counts only the clean files written to resemble that rule.

The splits:

| Split | Files | Positives | Clean files | When written | Use |
|---|---|---|---|---|---|
| Development | 146 | 76 | 74 | From the specification's examples | Rules were fixed against it |
| Held-out | 150 | 85 | 75 | After the rule logic was frozen, using other idioms | Not used to tune the rules |

The held-out split also includes three realistic multi-defect modules (`billing/`). Full results, with versions, are in `backend/pipeline/results/`.

**Versions.** Python 3.13.18; Bandit 1.9.4, detect-secrets 1.5.0, Pylint 4.1.4, mypy 2.4.1; STATIC 1.0 with every rule enabled at its default severity. The dataset SHA-256 is recorded in each result file.

| Run | Recall | FP rate (all negatives) | Look-alike FP rate | Clean files with any finding |
|---|---|---|---|---|
| Held-out, first run | 96.3% (78/81) | 0.26% (9/3,519) | 5.6% | 4 of 75 |
| Held-out, after the fixes below | 96.5% (82/85) | 0.09% (3/3,515) | 2.8% | 2 of 75 |
| Development | 98.7% (75/76) | 0% | 0% | 0 of 74 |

What changed between the two held-out runs, so the second is not a blind result:

- **Labels corrected.** Four labels were wrong: each file held a second real defect that was reported correctly. These were an undefined attribute, a missing argument on two calls (one of them PyYAML's required `Loader`), and a swallowed exception. The four "false positives" became true positives.
- **Rule bug fixed.** CA-REL-005 reported a `return` inside a function defined in a `finally` block.
- **Decision applied in full.** Bandit B602 was added to the confirm-only codes, which the owner's decision on constant shell commands already required.

**Rules below target on the held-out split.** None is averaged away.

| Rule | Result | Cause |
|---|---|---|
| CA-BUG-008 | 2 of 4 (50%) | Pylint does not report a variable assigned only inside a `while` loop, or one possibly unbound in `finally` after a failed `open`. The development split has the same gap (a variable assigned only in `try`). This is a tool limitation, not fixed. |
| CA-BUG-004 | 2 of 3 (67%) | `sorted(xs, reversed=True)` is reported by mypy as CA-BUG-005, not by Pylint as CA-BUG-004. The defect is found, but under another rule. |

**Remaining false positives:**

- `PASSWORD_FIELD = "password"`: detect-secrets' keyword plugin.
- `sort_key = random.random()`: the CA-SEC-007 name match on "key".

**Limits of this evidence.**

- There are 3 to 4 positives per rule, so one miss moves a rule's recall by 25 to 33 points.
- The "all negatives" FPR is low partly because most negatives are unrelated files.
- Both splits were written by the same team as the rules.

These figures meet BO-3 overall. They are not a final benchmark: before submission, add more varied cases per rule (especially for CA-SEC-007, CA-SEC-004 and the Pylint-based rules), and write a fresh held-out split that nobody looks at until the final run.

**Recall investigation (11 December 2026).** CA-BUG-004 (held-out 2/3) and CA-BUG-008 (held-out 2/4, development 2/3) stay below acceptance; the threshold is not lowered. All four misses are outside the documented scope: keywords of a built-in function (`sorted(xs, reversed=True)`, which mypy reports as CA-BUG-005), a name assigned only in a `while` body, a name assigned in `try` and read in `finally`, and a name assigned in `try` and read after a handler that does not exit. Pylint does not model these paths. Possible fixes, not applied: map mypy's "Unexpected keyword argument" errors to CA-BUG-004; an AST check on `_flow.py` reaching values for CA-BUG-008. Either must be judged on a fresh held-out split, because these examples have now been inspected. Owner decision (11 December 2026): both rules stay unchanged and their documented limits are accepted. This is a scope and risk decision, not a claim that the missed cases are unimportant. BO-3 reports for these rules give both overall and in-scope recall and name every out-of-scope miss.

**Revalidation required after Phase 7 (12 December 2026).** Phase 7 (PR #34, implementation commit `8b22edc`) changed CA-SEC-002:
- constant SQL extended with `+=` is no longer reported;
- `evidence.flow.lines` now names the lines that format non-constant text into the SQL;
- comprehension variables are unknown in reaching values, which affects CA-SEC-001 and CA-SEC-003. A follow-up fix in the same PR lets a comprehension's first iterable see the enclosing scope.

The figures above were measured on 9 December, before this change, so they do not validate it. The held-out split has since been inspected, so it cannot serve as the fresh held-out evaluation. CA-SEC-002, and with it the CA-SEC-001 and CA-SEC-003 constant handling, needs a fresh BO-3 run on a new, unseen held-out split. That run belongs to the planned evaluation phase and must evaluate the merged head of PR #34 or a later commit, because it includes both `8b22edc` and the follow-up fix. The acceptance thresholds are unchanged, and no new result is claimed here.

## 7. PER-5 performance

**Status: Not Met.** PER-5 is met only by an acceptance run on the OE-6 scan worker with all four analysers operational. That run has not been made. Every run so far is development evidence.

**Requirement.** PER-5: "On the scan-worker environment in OE-6, a full scan with all four analysis modules of a repository with up to 300 Python files shall complete within 10 minutes." OE-6: at least 2 vCPUs, 4 GB RAM and 10 GB of temporary storage.

**Deadline.** The benchmark gives the analysers the same deadline a scan worker does: Module 7's `SCAN_TIME_LIMIT_SECONDS` (30 minutes), counted from the start. Module 8 sets no deadline of its own. PER-5's 10 minutes is checked on the result, not enforced by the scan.

**Repository.** `pipeline.bench_static` generates the same repository on every run:

- 300 Python files: 10 packages, each with an `__init__.py` and 29 modules, about 137 lines per module.
- Each module has imports (the standard library, the previous module and a package in the layer below), a class with methods, seven clean functions and one seeded defect.
- The eight defect kinds rotate: SQL built from an f-string, an unclosed file, a mutable default with a bare except, `is` with a literal plus unreachable code, `eval`, `subprocess` with `shell=True`, `pickle.loads` and `yaml.load`.
- The packages map to three layers (api, service, data). One import goes against the allowed direction and one module cycle is seeded, so ARCHITECTURE has work to do.

**What every run records.**

- Environment: declared worker name, Python, platform, host name, CPUs available, total and the cgroup CPU quota, cgroup memory limit, physical memory, effective memory, free workspace space and tool versions.
- Configuration: the analysers run, the rule settings, the thresholds, the architecture map, the target files and the scan time limit.
- Each step's duration (index, each analyser, aggregation), their total, and wall-clock time.
- Peak memory of the benchmark process and of the largest tool process (Linux).
- Findings per analyser and after aggregation, and files covered per analyser.
- Each analyser's status (operational, skipped with the reason, or failed with the error) and whether the ML model was installed and loaded.

**Acceptance mode.** `--acceptance` lists every deviation under `deviations`:

- an analyser that was skipped, failed or not run;
- the ML model not installed, or installed but not loading and running;
- a file count other than 300;
- total or wall-clock time over 600 s;
- `--environment` not naming the OE-6 worker (it must start with "OE-6");
- fewer than 2 CPUs (affinity, or the cgroup CPU quota when that is lower);
- less than 4096 MB memory (the cgroup limit when one is set, otherwise physical RAM);
- less than 10 GB free in the workspace directory;
- Python other than 3.12, which is what the worker image uses;
- an analysis tool not installed.

`per5_status` is "Met" only with no deviation; otherwise it is "Not Met" and the command exits 1. The result file is the run's complete output, written as produced. A run without `--acceptance` is marked "development" and never sets `per5_met`.

**Acceptance run (still to do).** On the OE-6 worker, from the image built with `--build-arg WITH_ML=1` and with the trained model installed:

    uv run python -m pipeline.bench_static --acceptance --environment "OE-6 worker <id>" --out results/per5_oe6.json

Commit that file unchanged and record it in the test report.

**Development run (13 December 2026).** File: `backend/pipeline/results/per5_development.json`. Command: `python -m pipeline.bench_static --acceptance --environment "development container (not the OE-6 worker)"`. It ran on Python 3.12.3 in the development container (4 CPUs, 16 GB, not capped).

| Step | Time |
|---|---|
| Index | 0.46 s |
| STATIC (all four tools) | 11.15 s |
| ARCHITECTURE | under 0.01 s |
| SE_STANDARDS | 3.22 s |
| Aggregation | 0.23 s |
| **Wall clock** | **15.08 s** |

41,008 lines. 470 STATIC findings across 12 rules, 3 ARCHITECTURE findings, 4,976 after aggregation. Peak memory 136 MB.

Verdict: Not Met, exit status 1. Deviations: ML skipped (no trained model), and not the OE-6 worker. This is not acceptance evidence.

The 9 December run (`per5_benchmark.json`, 15.3 s, from the earlier version of the script) is kept as it was produced.
