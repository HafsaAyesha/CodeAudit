# Analysers

CodeAudit runs four analysis modules. Each one reports findings against the rule catalogue
in `backend/app/business/rules/catalogue.py`. This page lists what each rule is checked with.

## Safety

Analysed code is never imported or run. CodeAudit's own checks use the `ast` module.
Radon, Vulture and pycodestyle run as libraries on source text that is already loaded.

Bandit, detect-secrets, Pylint and mypy run as separate processes, with these protections:
- **Minimal environment:** no database URL, API keys or other secrets.
- **Isolated Python (`-I`):** a file in the repository can't shadow a tool module.
- **Time limit:** 15 minutes per tool run, and never past the scan's 30-minute deadline.
- **Empty configuration files:** a `pylintrc`, `mypy.ini` or `setup.cfg` in the repository can't load plugins or run init hooks. A test checks this.

## Symbols and locations

Every analyser reads names and lines from the Repository Index (M5), so all findings use the
same locations.

- **Symbol:** a name bound at module level by an assignment (also names unpacked from a
  tuple or list, and annotated names that get a value), a class, a function or an import.
  Names inside classes and functions are not symbols. A name bound twice keeps its first
  binding.
- **Kinds:** `variable`, `constant`, `class`, `function` and `import`.
- **Constant rule:** an assigned name in ALL_CAPS (letters, digits and underscores, with at
  least one capital letter, leading underscores allowed) is a `constant`; any other
  assigned name is a `variable`.
- **Imports:** an import binds its `as` name when there is one, else its name;
  `import a.b` binds `a`; `from m import *` binds nothing.
- **Qualified names:** classes and functions are named by their dotted path inside the
  module: `C.D.m` for a method of a nested class, and `f.g` for a function inside `f`
  (not `f.<locals>.g`).
- **Lines:** line numbers start at 1. `lineno` is the first line of the definition and
  `end_lineno` the last. A decorated function or class starts at its `def` or `class`
  line, not at the decorator.
- The same lines are used for findings, for the enclosing symbol shown with a finding, and
  for the code shown on the Finding Details screen (MK8.2).

## Static Analysis (STATIC)

| Rule | Checked with |
|---|---|
| CA-SEC-001 Unsafe code execution | ast (eval/exec/compile on a value that may not be constant); Bandit B102/B307 only confirm |
| CA-SEC-002 SQL injection pattern | ast (formatted SQL passed to execute/raw/text, directly or through a variable); Bandit B608 only confirms |
| CA-SEC-003 Command injection pattern | ast (os.system, os.popen, subprocess.getoutput/getstatusoutput, subprocess with shell=True, on a non-constant command); Bandit B602/B605 only confirm |
| CA-SEC-004 Hardcoded secret | ast (string literals assigned, passed, defaulted, used as dict values or compared with secret-like names), detect-secrets; Bandit B105-B107 only confirm |
| CA-SEC-005 Unsafe deserialization | ast (pickle/marshal, yaml.load without SafeLoader), Bandit B301/B302/B506 |
| CA-SEC-006 Weak hash function | ast (hashlib md5/sha1 unless usedforsecurity=False), Bandit B303/B324 |
| CA-SEC-007 Insecure randomness | ast (random.* flowing into token/password/key-like names); Bandit B311 only confirms |
| CA-SEC-008 TLS verification disabled | ast (verify=False on HTTP calls), Bandit B501 |
| CA-BUG-001 Undefined name | Pylint E0602 |
| CA-BUG-002 Unknown attribute | Pylint E1101 |
| CA-BUG-003 Wrong number of arguments | Pylint E1120/E1121 |
| CA-BUG-004 Unexpected keyword argument | Pylint E1123 |
| CA-BUG-005 Type mismatch | mypy (arg-type, return-value, assignment, operator, index, call-overload) |
| CA-BUG-006 Inconsistent return | ast |
| CA-BUG-007 Unreachable code | ast |
| CA-BUG-008 Used before assignment | AST definite-assignment check of function locals; Pylint E0601/E0606 |
| CA-BUG-009 Unresolved local import | repository index (missing module, or a name the module does not bind) |
| CA-BUG-010 Identity comparison with literal | ast |
| CA-BUG-011 Constant condition | ast (`while True` is allowed) |
| CA-REL-001 to CA-REL-005 | ast |

Secrets are masked in every field of every finding (message, anchor and evidence) before
findings are stored, exported or posted. When a check and a tool report the same rule on the
same line, they become one finding that lists both sources. "Only confirm" means the Bandit
code adds a source to a finding the ast check made but never creates one by itself. See
[module8-static-analysis.md](module8-static-analysis.md) for exclusions, limits, the module
boundaries and the measured BO-3 and PER-5 results.

## Architecture Conformance (ARCHITECTURE)

- **How files map to layers:** each file belongs to the layer whose path is its longest prefix.
- **What counts as a dependency:** imports between repository modules. Imports under `if TYPE_CHECKING:` are left out.
- **Type-only imports:** M11 ignores graph edges where every import is type-only when it checks layers and cycles. A cycle is reported at the first runtime import of its first edge.
- **With no layers configured:** only CA-ARCH-003 runs.

| Rule | Checked with |
|---|---|
| CA-ARCH-001 Forbidden layer dependency | an import from layer A to layer B, where A → B is not allowed |
| CA-ARCH-002 Layer dependency cycle | strongly connected layers in the actual layer graph (networkx) |
| CA-ARCH-003 Module dependency cycle | strongly connected modules in the import graph (networkx) |

## SE Standards (SE_STANDARDS)

Limits come from each project's Quality Thresholds.

| Rule | Checked with |
|---|---|
| CA-SE-001/002/003 Long function/class/module | ast line spans |
| CA-SE-004 Deep nesting | ast block depth per function |
| CA-SE-005 High cyclomatic complexity | Radon |
| CA-SE-006 Missing docstring | ast, for the targets chosen in thresholds |
| CA-SE-007 Duplicated code | repeated windows of N meaningful lines (imports, docstrings and comments ignored) |
| CA-SE-008 Unused code | Vulture (60% confidence and above) |
| CA-SE-009 Unused import | Vulture (`__init__.py` re-exports ignored) |
| CA-SE-010 Naming convention | ast (CapWords classes, snake_case functions) |
| CA-SE-011 PEP 8 style | pycodestyle with a 99-character line limit, one finding per file and error code |
| CA-SE-012 Wildcard import | ast (`__init__.py` ignored) |

## ML Classifier (ML)

The GraphCodeBERT classifier classifies every function of the target files into the semantic
defect categories CA-ML-001 to CA-ML-006 and reports a finding when the predicted category is
a defect and its confidence is at or above the model's calibrated threshold (FR14.4, FR14.5).
It is switched off until a trained model is installed; the Start Scan dialog then shows why it
is unavailable. See [ml-classifier.md](ml-classifier.md) for installing a model and for the
offline training pipeline.
