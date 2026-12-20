# Module 8 rule coverage matrix (Phase 9)

Every approved Module 8 rule has at least one positive and one negative test through the real
`StaticAnalyser`, with the real Bandit 1.9.4, detect-secrets, Pylint and mypy. The fixtures
are controlled code written for the tests. Nothing is imported or run, no secret is real and
nothing is sent over the network.

The matrix cases are in `backend/tests/unit/static_analysis/test_static_rule_matrix.py` (`CASES`). Each rule's
positive file is `pkg/pos_<rule>.py` and its negative file is `pkg/neg_<rule>.py`.
`test_matrix_document_lists_every_rule` checks that this table lists the 24 rules in
catalogue order, with the catalogue name and severity.

## What every rule is tested for

| Requirement | Test |
|---|---|
| Canonical rule ID, file path, line range, message, evidence (snippet, sources, anchor), one finding per defect and no other rule on the same defect | `test_positive_case_gives_one_correct_finding` |
| Catalogue category and severity after aggregation, one normalised finding, analyser `STATIC` | `test_positive_case_normalises_to_one_finding_with_catalogue_category_and_severity`, `test_category_follows_the_rule_family` |
| Clean example gives no finding of any rule | `test_negative_case_gives_no_finding`, `test_only_the_positive_files_have_findings` |
| Rule enablement: each rule is disabled in one run and enabled in another | `test_disabling_a_rule_removes_only_its_findings`, `test_with_every_rule_disabled_no_tool_runs_and_nothing_is_reported` |
| Supporting tool fails (error exit or malformed output): the whole run fails, so no partial result is used | `test_a_failing_tool_fails_the_whole_run` (4 tools x 2 failure kinds) |
| A file Bandit or Pylint could not analyse is not covered (SKIPPED), so its findings are never marked Fixed; empty or malformed output fails the run | `tests/functional/static_analysis/test_static_unanalysed_files.py`, `tests/functional/static_analysis/test_static_tool_output.py` |
| A broken tool is not run when every rule it supports is disabled | `test_a_failing_tool_is_not_run_when_its_rules_are_disabled` |
| End to end: stored finding and API show the catalogue category, severity, location and message; negatives store nothing | `tests/integration/static_analysis/test_static_pipeline.py::test_every_rule_through_the_pipeline_and_api` |
| Real-tool mapping of every Pylint code (7) and mypy code (6) | `test_each_pylint_code_maps_to_its_rule`, `test_each_mypy_code_maps_to_ca_bug_005` |
| Real-tool mapping of every Bandit code (15) | `tests/business_rules/static_analysis/test_bandit_roles.py` (9 confirm-only codes), `test_static_engine.py::test_independent_bandit_codes_*` (6 tier-2 codes) |
| Real-tool mapping of every detect-secrets family (17) | `test_static_engine.py::test_each_detect_secrets_family_is_found_and_masked` |
| An analyser failure in the scan pipeline keeps earlier findings open | `test_static_pipeline.py::test_failed_static_run_does_not_fix_old_findings` |

## Matrix

Tools: B = Bandit, DS = detect-secrets, PL = Pylint, MY = mypy, IDX = the Module 5 repository
index. "Status" is the result of the Phase 9 run on this branch.

| Rule | Name | Detection | Tool | Positive test | Negative test | Expected location | Severity | Known limitations | Status |
|---|---|---|---|---|---|---|---|---|---|
| CA-SEC-001 | Unsafe code execution | AST: `eval`/`exec`/`compile` on a value that may not be constant (reaching values) | B (B102, B307 confirm only) | `eval(expr)` | `eval("1 + 1")` | Call line, 2-2 | CRITICAL | One-step reaching values only; a value built in another function is unknown | Pass |
| CA-SEC-002 | SQL injection pattern | AST: formatted SQL reaching an execute call, with `evidence.flow` | B (B608 confirm only, merged via flow) | `cur.execute(f"... {ref}")` | parameterised `execute("... %s", (ref,))` | Execute line, 2-2 | HIGH | A second variable or another function is not followed (LI-2) | Pass |
| CA-SEC-003 | Command injection pattern | AST: shell calls and `shell=True` with a non-constant command | B (B602, B605 confirm only) | `subprocess.run(f"ls {name}", shell=True)` | `subprocess.run(["ls", name])` | Call line, 5-5 | HIGH | Python 2 `os.popen2` to `popen4` not claimed | Pass |
| CA-SEC-004 | Hardcoded secret | AST: secret-looking name with a literal; detect-secrets plugins | DS (independent), B (B105 to B107 confirm only) | `DB_PASSWORD = "<literal>"` | `DB_PASSWORD = os.environ[...]` | Assignment line, 1-1 | CRITICAL | Not every possible secret is found; placeholders such as `changeme` may be reported by detect-secrets | Pass |
| CA-SEC-005 | Unsafe deserialization | AST: `pickle`, `marshal`, `dill.loads`, unsafe `yaml.load` | B (B301, B302, B506 independent) | `pickle.loads(blob)` | `json.loads(blob)` | Call line, 5-5 | HIGH | `pandas.read_pickle`, `shelve`, `jsonpickle` found only through Bandit | Pass |
| CA-SEC-006 | Weak hash function | AST: MD5 or SHA-1 without `usedforsecurity=False` | B (B303, B324 independent) | `hashlib.md5(data)` | `hashlib.md5(data, usedforsecurity=False)` | Call line, 5-5 | MEDIUM | Library hashes other than `hashlib` found only through Bandit | Pass |
| CA-SEC-007 | Insecure randomness | AST: `random` value flowing into a security-named variable | B (B311 confirm only) | `reset_token = str(random.randint(...))` | `value = random.randint(1, 6)` | Assignment line, 5-5 | MEDIUM | Name-based; `sort_key` is a known false positive | Pass |
| CA-SEC-008 | TLS verification disabled | AST: `verify=False` on an HTTPS request | B (B501 independent) | `requests.get(url, verify=False)` | `requests.get(url, timeout=5)` | Call line, 5-5 | HIGH | Only literal `verify=False` | Pass |
| CA-BUG-001 | Undefined name | Pylint E0602 | PL | `sum(items) + missing_offset` | name defined at module level | Use line, 2-2 | HIGH | Pylint inference; names created dynamically are not known | Pass |
| CA-BUG-002 | Unknown attribute | Pylint E1101 | PL | `"abc".uppercase()` | `"abc".upper()` | Access line, 3-3 | HIGH | Only when Pylint can infer the type | Pass |
| CA-BUG-003 | Wrong number of arguments | Pylint E1120, E1121 | PL | `area(2)` for `area(width, height)` | `area(2, 3)` | Call line, 5-5 | HIGH | Only calls Pylint can resolve | Pass |
| CA-BUG-004 | Unexpected keyword argument | Pylint E1123 | PL | `area(2, height=3, depth=4)` | `area(2, height=3)` | Call line, 5-5 | HIGH | Built-ins are reported as type mismatches (CA-BUG-005) | Pass |
| CA-BUG-005 | Type mismatch | mypy `arg-type`, `return-value`, `assignment`, `operator`, `index`, `call-overload` | MY | `double("two")` for `double(x: int)` | `double(2)` | Call line, 5-5 | MEDIUM | Missing imports are ignored; untyped code gives little | Pass |
| CA-BUG-006 | Inconsistent return | AST control flow over live code | none | `if x > 0: return 1` then falls off the end | every path returns | `def` line, 1-1 | MEDIUM | A warning heuristic, not proof; generators are skipped | Pass |
| CA-BUG-007 | Unreachable code | AST control flow (`_ends`, `_live_prefix`, `_own_breaks`) | none | statement after `return` | statement before `return` | First dead statement, 3-3 | LOW | `for` and ordinary `while` loops are assumed to complete; `contextlib.suppress` not modelled | Pass |
| CA-BUG-008 | Used before assignment | AST definite assignment of function locals; Pylint E0601, E0606 | AST, PL | value set only in `if` | value set in `if` and `else` | Use line, 4-4 | HIGH | Module-level and class-body code is left to Pylint; related conditions written differently, and helpers in other files that always raise, are not followed (see `_definite.py`) | Pass |
| CA-BUG-009 | Unresolved local import | M5 index: repository module or name that does not exist | IDX | `from pkg.does_not_exist import helper` | import of an existing module and name | Import line, 1-1 | MEDIUM | Modules with `import *` or `__getattr__` are skipped; never judges layers (M11) | Pass |
| CA-BUG-010 | Identity comparison with literal | AST: `is`/`is not` with a str or number literal | none | `role is "admin"` | `role == "admin" or role is None` | Comparison line, 2-2 | MEDIUM | Literals only, not constant names | Pass |
| CA-BUG-011 | Constant condition | AST: `if`/`while` on a constant | none | `if 0:` | `if x:` | Whole statement, 2-3 | MEDIUM | `while True` is not reported (an idiom) | Pass |
| CA-REL-001 | Bare except | AST: `except:` with no type | none | `except:` that logs and re-raises | `except ValueError:` | Handler, 7-9 | LOW | None beyond syntax | Pass |
| CA-REL-002 | Swallowed exception | AST: handler whose body only passes | none | `except ValueError: pass` | handler that logs | Handler, 4-5 | MEDIUM | A handler that only returns a default is not reported | Pass |
| CA-REL-003 | Resource not closed | AST: supported release patterns for `open`, `io.open`, `socket.socket`, `sqlite3.connect` | none | `handle = open(path)` with no release | `with open(path) as handle:` | Acquisition line, 2-2 | MEDIUM | Aliases, constructors, containers and None-guarded closes are reported; caller cleanup not checked; an unassigned resource is reported when a method is called on it, it is passed to a function or it is discarded (Phase 12 correction), but not when passed to a class | Pass |
| CA-REL-004 | Mutable default argument | AST: list, dict or set default | none | `items=[]` | `items=None` | `def` line, 1-1 | MEDIUM | Only literal and constructor defaults | Pass |
| CA-REL-005 | Exception lost in finally | AST: `return` or `break` in `finally` | none | `finally: return None` | `finally: print(path)` | The `return`, 5-5 | MEDIUM | Functions defined inside `finally` are other scopes | Pass |

## Module boundaries

| Boundary | Test |
|---|---|
| M8 reports nothing for M11 architecture problems (a forbidden layer import and a module cycle); M11 does report them | `test_m8_reports_nothing_for_m11_architecture_problems`, `test_static_engine.py::test_static_does_not_overlap_architecture_or_se_standards` |
| M8 reports nothing for M12 style and maintainability problems (deep nesting, missing docstrings, duplicated code, unused code and import, naming, PEP 8 layout, wildcard import); M12 does report them | `test_m8_reports_nothing_for_m12_style_problems` |
| A mutable default is CA-REL-004 only; M12 reports nothing about it | `test_mutable_default_is_reported_by_ca_rel_004_only`, `test_static_pipeline.py::test_one_mutable_default_gives_one_finding_across_m8_and_m12` |
| M8 reports nothing for runtime-only or semantic defects owned by M9 (off-by-one, wrong comparison, empty input, wrong state update), and no M8 rule claims them | `test_m8_reports_nothing_for_m9_semantic_defects`, `test_m8_rule_descriptions_claim_no_runtime_or_semantic_detection` |
| M8 cannot emit an M9, M11 or M12 rule ID | `test_m8_cannot_emit_another_modules_rule_ids` |
