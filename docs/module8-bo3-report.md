# Module 8: BO-3 evaluation report (final run, 13 December 2026)

**Status: BO-3 Not Met (owner decision, 13 December 2026: fix the rules later).** The overall recall and false-positive rate meet the targets. Two rules are below the 80% recall target: CA-BUG-008 and CA-REL-003. This evaluation counts BO-3 as Met only when every rule is on target, so it is not marked Met. How per-rule results apply to BO-3 is an owner decision (section 7).

BO-3 (SRS): "Evaluate the Static Analysis Engine on labelled security, correctness, reliability, and non-defective cases, targeting at least 80% recall and a false-positive rate of no more than 10%."

## 1. Run

| Item | Value |
|---|---|
| Command | `python -m pipeline.eval_static --split heldout_v2 --final --out pipeline/results/static_heldout_v2.json` |
| Result file | `backend/pipeline/results/static_heldout_v2.json`, saved as produced |
| Evaluated at | 2026-12-13T02:49:09Z (7:49 AM PKT) |
| Python | 3.12.3 |
| Tools | Bandit 1.9.4, detect-secrets 1.5.0, Pylint 4.1.4, mypy 2.4.1 |
| Analyser | STATIC 1.0, rules as on `main` at 661559c (no rule changed in Phase 12) |
| Rule configuration | Defaults: all 24 STATIC rules on, default severities and thresholds. The list is in the result file. |
| Dataset | `backend/pipeline/data/static_eval/heldout_v2.json`, 484 files |
| Dataset SHA-256 | `5e66b8eaa87e57d8efd227b3a57a49f0a27fe516b4522fa18e948fce1767145f` |
| Frozen | `heldout_v2.lock.json`, committed in af1cd4e before the run |
| Runs | One. `--final` refuses a second run, a changed split and any Python other than 3.12. |

## 2. Dataset

- **Size:** 484 files. 240 are defective, 240 are look-alike negatives (10 for each rule), and 4 are clean support files: the `h2shop` package that the CA-BUG-009 cases import from.
- **Positives:** 10 for each rule. CA-REL-002 has 12, because two CA-REL-001 cases (`except: pass` and `except: ...`) are also correctly labelled CA-REL-002.
- **Look-alikes:** each one names the rule it resembles (`lookalike_for`). They are code that should not be reported, for example a constant `eval`, a parameterised query, a placeholder key, `is None`, or `with open`.
- **Negatives for a rule:** every file not labelled with that rule, which is 474 for most rules. That is the denominator of the false-positive rate. The look-alike rate is reported beside it.
- **Provenance:** each case records its author, date, role (positive, look-alike or support), idiom, and how it was written.
- **No overlap:** `--check` confirms that no case shares code with the development split or with the retired 9 December split.
- **Out-of-scope positives:** marked before the run, only for the owner-accepted limits:
  - CA-BUG-004: two keywords passed to built-in functions.
  - CA-BUG-008: three path-sensitive cases, exactly the three documented kinds: a name assigned only in a `while` body, one assigned in `try` and read in `finally`, and one assigned in `try` and read after a handler that does not exit.
  - These cases count in every overall figure. They are left out only of the separate in-scope recall.

**Blindness.** The split was written after the rules were frozen at 661559c and committed with its hash before the first evaluation. No rule was changed afterwards and no label has been edited. One limit applies: the cases were written by the same assistant that maintains the rules, working from the rule documentation. No independent author was available.

## 3. Overall results

| Metric | Calculation | Result | Target | |
|---|---|---|---|---|
| Recall | 231 / (231 + 11) | **95.45%** | at least 80% | met |
| False-positive rate | 12 / (12 + 11,362) | **0.11%** | at most 10% | met |
| In-scope recall | 231 / (231 + 6) | 97.47% | | |
| Look-alike false-positive rate | 8 / 240 | 3.33% | | |
| Clean files with any finding | 8 of 244 | | | |

The overall false-positive rate is low partly because most negatives for a rule are unrelated files. The look-alike rate is the harder test.

## 4. Per-rule results

Recall = TP / (TP + FN). FPR = FP / (FP + TN). "In-scope" is recall without the positives marked out of scope; "same" means the rule has none.

| Rule | Pos | Neg | Look-alikes | TP | FN | FP | TN | Recall | FPR | Look-alike FPR | In-scope recall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| CA-SEC-001 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-SEC-002 | 10 | 474 | 10 | 10 | 0 | 1 | 473 | 100% (10/10) | 0.21% (1/474) | 10% (1/10) | same |
| CA-SEC-003 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-SEC-004 | 10 | 474 | 10 | 10 | 0 | 3 | 471 | 100% (10/10) | 0.63% (3/474) | 30% (3/10) | same |
| CA-SEC-005 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-SEC-006 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-SEC-007 | 10 | 474 | 10 | 10 | 0 | 2 | 472 | 100% (10/10) | 0.42% (2/474) | 20% (2/10) | same |
| CA-SEC-008 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-BUG-001 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-BUG-002 | 10 | 474 | 10 | 9 | 1 | 0 | 474 | 90% (9/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-BUG-003 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-BUG-004 | 10 | 474 | 10 | 8 | 2 | 0 | 474 | 80% (8/10) | 0.00% (0/474) | 0% (0/10) | 8/8 |
| CA-BUG-005 | 10 | 474 | 10 | 10 | 0 | 3 | 471 | 100% (10/10) | 0.63% (3/474) | 0% (0/10) | same |
| CA-BUG-006 | 10 | 474 | 10 | 10 | 0 | 2 | 472 | 100% (10/10) | 0.42% (2/474) | 10% (1/10) | same |
| CA-BUG-007 | 10 | 474 | 10 | 10 | 0 | 1 | 473 | 100% (10/10) | 0.21% (1/474) | 10% (1/10) | same |
| CA-BUG-008 | 10 | 474 | 10 | 5 | 5 | 0 | 474 | 50% (5/10) | 0.00% (0/474) | 0% (0/10) | 5/7 |
| CA-BUG-009 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-BUG-010 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-BUG-011 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-REL-001 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-REL-002 | 12 | 472 | 10 | 12 | 0 | 0 | 472 | 100% (12/12) | 0.00% (0/472) | 0% (0/10) | same |
| CA-REL-003 | 10 | 474 | 10 | 7 | 3 | 0 | 474 | 70% (7/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-REL-004 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |
| CA-REL-005 | 10 | 474 | 10 | 10 | 0 | 0 | 474 | 100% (10/10) | 0.00% (0/474) | 0% (0/10) | same |

**Rules below target.**

| Rule | Metric | Calculation | Target |
|---|---|---|---|
| CA-BUG-008 | recall | 5/10 = 50.00% (in-scope 5/7 = 71.43%) | at least 80% |
| CA-REL-003 | recall | 7/10 = 70.00% | at least 80% |

No rule's false-positive rate is above 10%. Two rules have a **look-alike** false-positive rate above 10%: CA-SEC-004 at 3/10 (30%) and CA-SEC-007 at 2/10 (20%).

## 5. Every false negative and false positive

| Kind | Rule | File | What happened |
|---|---|---|---|
| FN | CA-BUG-002 | `bug002_p01.py` | `name.startwith(...)` on an untyped parameter. Pylint cannot infer that `name` is a `str`, so it has no attribute to check. |
| FN | CA-BUG-004 | `bug004_p08.py` | `sorted(dates, reversed=True)`. Out of scope (built-in keyword). mypy reported it as CA-BUG-005 instead. |
| FN | CA-BUG-004 | `bug004_p09.py` | `print(..., seperator=...)`. Out of scope (built-in keyword). mypy reported it as CA-BUG-005 instead. |
| FN | CA-BUG-008 | `bug008_p05.py` | `count += ...` in a loop with no earlier assignment. In scope; not reported. |
| FN | CA-BUG-008 | `bug008_p06.py` | A name assigned only in some `match` cases. In scope; not reported. |
| FN | CA-BUG-008 | `bug008_p07.py` | Assigned in `try`, read after a handler that does not exit. Out of scope. |
| FN | CA-BUG-008 | `bug008_p08.py` | Assigned only in a `while` body. Out of scope. |
| FN | CA-BUG-008 | `bug008_p09.py` | Assigned in `try`, read in `finally`. Out of scope. |
| FN | CA-REL-003 | `rel003_p01.py` | `open(path).read()`: an `open` call not assigned to a name. |
| FN | CA-REL-003 | `rel003_p06.py` | `json.load(open(path))`: the same gap. |
| FN | CA-REL-003 | `rel003_p07.py` | `parts.append(open(path).read())` in a loop: the same gap. |
| FP | CA-BUG-005 | `bug004_p08.py` | mypy `call-overload` for the `sorted` keyword. The defect is real but belongs to CA-BUG-004 (documented). |
| FP | CA-BUG-005 | `bug004_p09.py` | mypy `call-overload` for the `print` keyword. The same. |
| FP | CA-BUG-005 | `rel001_p04.py` | mypy infers `list[int]` and reports `values.append(None)`. Arguable: the list really does mix types. |
| FP | CA-BUG-006 | `bug006_n10.py` | A function ending in `sys.exit(...)`. The check does not know `sys.exit` never returns. |
| FP | CA-BUG-006 | `rel005_p03.py` | Returns `False` on one path and `None` on the other. **This is a real defect the label missed.** |
| FP | CA-BUG-007 | `bug007_n08.py` | Code after `with contextlib.suppress(...)` whose body returns. This is the documented limit. |
| FP | CA-SEC-002 | `sec002_n05.py` | Module constant + constant (`BASE + " WHERE done = 0"`) is treated as formatted SQL. |
| FP | CA-SEC-004 | `sec004_n03.py` | `API_KEY = "<your-api-key>"`. The AST check is documented to skip placeholders but reported this one. |
| FP | CA-SEC-004 | `sec004_n05.py` | `SECRET_HEADER_NAME = "X-Api-Key"`, from detect-secrets' keyword plugin. |
| FP | CA-SEC-004 | `sec004_n09.py` | `secret_name = "prod/db/credentials"`, from detect-secrets' keyword plugin. |
| FP | CA-SEC-007 | `sec007_n06.py` | `sort_key = random.random()`. This is the documented known false positive. |
| FP | CA-SEC-007 | `sec007_n07.py` | `keyboard_layout = random.choice(...)`: "key" inside "keyboard". |

**Label review after the run.** One label is wrong. `rel005_p03.py` also has an inconsistent return, so its CA-BUG-006 "false positive" is a true positive. `rel001_p04.py` is arguable. Neither label has been edited, because that would make the result no longer blind. If `rel005_p03.py` were relabelled, the overall FP count would go from 12 to 11 and TP from 231 to 232. No BO-3 conclusion changes either way.

## 6. Limitations

- **CA-BUG-004 (owner-accepted).** Keywords of built-in functions are not checked by Pylint. mypy finds them and reports them as CA-BUG-005. The 2 out-of-scope positives were missed as CA-BUG-004. Unchanged.
- **CA-BUG-008 (owner-accepted).** Pylint does not model these paths. All 3 out-of-scope positives were missed. The 2 in-scope misses (augmented assignment of an unbound local, `match` without a default) are also outside what Pylint reports, but they were not marked out of scope before the run, so they count as in-scope misses. Unchanged.
- **CA-REL-003 (new finding).** A resource call used directly, without assigning it to a name, is not reported: `open(p).read()`, `json.load(open(p))`. This is not a documented limit. It is the most common file-leak idiom.
- **False positives:** CA-SEC-004 on a placeholder in angle brackets, and from detect-secrets on secret-like names. CA-SEC-007 on names containing "key" (`sort_key`, `keyboard_layout`). CA-SEC-002 on constant + constant at module level. CA-BUG-006 on `sys.exit`.
- **Evidence limits:** 10 positives per rule, so one miss moves a rule's recall by 10 points. The cases are short single-function files written by one author. The 9 December held-out split is retired and is development evidence only.

No heuristic was changed to improve the score.

## 7. Decision needed

The SRS states the BO-3 targets for the Static Analysis Engine as a whole. Measured that way, both targets are met. Two rules miss the recall target. This report does not mark BO-3 Met; the owner decides how per-rule results apply. Any change to CA-REL-003, CA-BUG-008 or the false-positive cases above needs a new held-out split, because these cases have now been inspected.

**Owner decision (13 December 2026): keep BO-3 Not Met and fix the rules later.** A later phase fixes the CA-REL-003 gap for `open()` calls whose result is not assigned to a name. That fix will be re-tested on another fresh held-out split, because heldout_v2 has now been inspected. Until then, BO-3 stays Not Met.

## 8. Earlier results

The 9 December results in [module8-static-analysis.md](module8-static-analysis.md) section 6 are kept as history. They were run on Python 3.13 against a split that has since been inspected, so they are not BO-3 evidence.
