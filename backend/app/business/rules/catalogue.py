"""Catalogue of CodeAudit analysis rules (MK5.2, FR5.7).

Every finding carries one of these rule IDs. The catalogue fixes each rule's analyser,
category and default severity; projects can disable rules or override severities
(FR5.9, FR5.11). The ML classes here are the default label map; an exported model's own label
map replaces them when the classifier is enabled.
"""

from dataclasses import asdict, dataclass

ANALYSERS = ("STATIC", "ML", "ARCHITECTURE", "SE_STANDARDS")
ANALYSER_NAMES = {
    "STATIC": "Static Analysis",
    "ML": "ML Classifier",
    "ARCHITECTURE": "Architecture Conformance",
    "SE_STANDARDS": "SE Standards",
}
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


@dataclass(frozen=True)
class Rule:
    id: str
    analyser: str
    category: str
    name: str
    description: str
    severity: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def _r(id: str, analyser: str, category: str, name: str, description: str, severity: str) -> Rule:
    return Rule(id, analyser, category, name, description, severity)


RULES: list[Rule] = [
    # --- Static Analysis Engine: security (FR13.2) ---
    _r("CA-SEC-001", "STATIC", "Security", "Unsafe code execution",
       "eval, exec or compile called on a value that may not be constant", "CRITICAL"),
    _r("CA-SEC-002", "STATIC", "Security", "SQL injection pattern",
       "String-formatted SQL passed to a database call, directly or through a variable", "HIGH"),
    _r("CA-SEC-003", "STATIC", "Security", "Command injection pattern",
       "Shell command built from a value that may not be constant", "HIGH"),
    _r("CA-SEC-004", "STATIC", "Security", "Hardcoded secret",
       "Credential or API key written in source code, found by its name or a known key "
       "format", "CRITICAL"),
    _r("CA-SEC-005", "STATIC", "Security", "Unsafe deserialization",
       "pickle, marshal, shelve or yaml.load without a safe loader used on data that may "
       "be untrusted", "HIGH"),
    _r("CA-SEC-006", "STATIC", "Security", "Weak hash function",
       "MD5 or SHA-1 used without usedforsecurity=False", "MEDIUM"),
    _r("CA-SEC-007", "STATIC", "Security", "Insecure randomness",
       "random module value stored in a security-named variable, such as a token or "
       "password", "MEDIUM"),
    _r("CA-SEC-008", "STATIC", "Security", "TLS verification disabled",
       "HTTPS request made with certificate verification turned off", "HIGH"),
    # --- Static Analysis Engine: code defects (FR13.3) ---
    _r("CA-BUG-001", "STATIC", "Code defect", "Undefined name",
       "A name is used that is never defined or imported", "HIGH"),
    _r("CA-BUG-002", "STATIC", "Code defect", "Unknown attribute",
       "An attribute is accessed that the object's type does not have, when the type is "
       "known", "HIGH"),
    _r("CA-BUG-003", "STATIC", "Code defect", "Wrong number of arguments",
       "A function is called with too many or too few arguments", "HIGH"),
    _r("CA-BUG-004", "STATIC", "Code defect", "Unexpected keyword argument",
       "A function is called with a keyword it does not accept (built-ins are reported as "
       "type mismatches)", "HIGH"),
    _r("CA-BUG-005", "STATIC", "Code defect", "Type mismatch",
       "A value of the wrong type is passed, returned or combined", "MEDIUM"),
    _r("CA-BUG-006", "STATIC", "Code defect", "Inconsistent return",
       "Some paths return a value and others fall through and return None (a warning, not "
       "proof)", "MEDIUM"),
    _r("CA-BUG-007", "STATIC", "Code defect", "Unreachable code",
       "Statements after return, raise, break, continue or a block that never completes "
       "never run", "LOW"),
    _r("CA-BUG-008", "STATIC", "Code defect", "Used before assignment",
       "A function's local variable may be read before any value is assigned to it on some "
       "path, including += on an unbound name, match cases, loops and try/except/finally",
       "HIGH"),
    _r("CA-BUG-009", "STATIC", "Code defect", "Unresolved local import",
       "An import refers to a module of this repository, or a name in it, that does not "
       "exist", "MEDIUM"),
    _r("CA-BUG-010", "STATIC", "Code defect", "Identity comparison with literal",
       "is or is not used to compare with a string or number literal", "MEDIUM"),
    _r("CA-BUG-011", "STATIC", "Code defect", "Constant condition",
       "An if or while condition is always true or always false", "MEDIUM"),
    # --- Static Analysis Engine: reliability (FR13.4) ---
    _r("CA-REL-001", "STATIC", "Reliability", "Bare except",
       "except: clause that catches every exception", "LOW"),
    _r("CA-REL-002", "STATIC", "Reliability", "Swallowed exception",
       "An exception is caught and silently ignored", "MEDIUM"),
    _r("CA-REL-003", "STATIC", "Reliability", "Resource not closed",
       "A file, socket or database connection assigned to a name is not released by the "
       "supported patterns: a with or closing() block, a try/finally close() right after it, "
       "or a hand-over by return, yield or obj.attr = x. Release through an alias, a "
       "constructor, a container or a None-guarded close is reported, and whether a caller "
       "closes a returned resource is not checked. A resource never assigned to a name is "
       "reported when a method is called on it, it is passed to a function or it is "
       "discarded, unless it is part of a with item or passed to a class", "MEDIUM"),
    _r("CA-REL-004", "STATIC", "Reliability", "Mutable default argument",
       "A list, dict or set is used as a default argument value", "MEDIUM"),
    _r("CA-REL-005", "STATIC", "Reliability", "Exception lost in finally",
       "return or break inside finally discards an active exception", "MEDIUM"),
    # --- ML Defect Classifier: semantic defect classes (FR14.3) ---
    _r("CA-ML-001", "ML", "Semantic defect", "Incorrect condition",
       "A condition or comparison does not match the intended logic", "HIGH"),
    _r("CA-ML-002", "ML", "Semantic defect", "Boundary error",
       "Off-by-one or wrong range limit in an index, slice or loop", "HIGH"),
    _r("CA-ML-003", "ML", "Semantic defect", "Missing edge-case handling",
       "Empty, None or extreme inputs are not handled", "MEDIUM"),
    _r("CA-ML-004", "ML", "Semantic defect", "Incorrect return value",
       "The function returns a wrong or incomplete result", "HIGH"),
    _r("CA-ML-005", "ML", "Semantic defect", "API misuse",
       "A library or built-in function is used against its contract", "MEDIUM"),
    _r("CA-ML-006", "ML", "Semantic defect", "Incorrect state update",
       "A variable, accumulator or collection is updated incorrectly", "MEDIUM"),
    # --- Architecture Conformance Checker (FR15) ---
    _r("CA-ARCH-001", "ARCHITECTURE", "Architecture", "Forbidden layer dependency",
       "A module imports from a layer that its layer is not allowed to depend on", "HIGH"),
    _r("CA-ARCH-002", "ARCHITECTURE", "Architecture", "Layer dependency cycle",
       "Configured layers depend on each other in a cycle", "HIGH"),
    _r("CA-ARCH-003", "ARCHITECTURE", "Architecture", "Module dependency cycle",
       "Repository modules import each other in a cycle", "MEDIUM"),
    # --- SE Standards Checker (FR16) ---
    _r("CA-SE-001", "SE_STANDARDS", "Maintainability", "Long function",
       "A function or method is longer than the configured limit", "MEDIUM"),
    _r("CA-SE-002", "SE_STANDARDS", "Maintainability", "Long class",
       "A class is longer than the configured limit", "MEDIUM"),
    _r("CA-SE-003", "SE_STANDARDS", "Maintainability", "Long module",
       "A module is longer than the configured limit", "LOW"),
    _r("CA-SE-004", "SE_STANDARDS", "Maintainability", "Deep nesting",
       "Blocks are nested deeper than the configured limit", "MEDIUM"),
    _r("CA-SE-005", "SE_STANDARDS", "Maintainability", "High cyclomatic complexity",
       "A function's cyclomatic complexity is above the configured limit", "MEDIUM"),
    _r("CA-SE-006", "SE_STANDARDS", "Documentation", "Missing docstring",
       "A module, class or function that must be documented has no docstring", "LOW"),
    _r("CA-SE-007", "SE_STANDARDS", "Maintainability", "Duplicated code",
       "A block of code is repeated at least the configured number of lines", "MEDIUM"),
    _r("CA-SE-008", "SE_STANDARDS", "Maintainability", "Unused code",
       "A function, class or variable is never used", "LOW"),
    _r("CA-SE-009", "SE_STANDARDS", "Maintainability", "Unused import",
       "A module or name is imported but never used", "LOW"),
    _r("CA-SE-010", "SE_STANDARDS", "Convention", "Naming convention",
       "A name does not follow PEP 8 naming conventions", "LOW"),
    _r("CA-SE-011", "SE_STANDARDS", "Convention", "PEP 8 style",
       "Layout does not follow PEP 8 (indentation, whitespace, line length)", "LOW"),
    _r("CA-SE-012", "SE_STANDARDS", "Convention", "Wildcard import",
       "from module import * hides which names are used", "LOW"),
]  # fmt: skip

RULES_BY_ID = {r.id: r for r in RULES}
assert len(RULES_BY_ID) == len(RULES), "duplicate rule id"

DEFAULT_THRESHOLDS: dict = {
    "max_function_lines": 50,
    "max_class_lines": 300,
    "max_module_lines": 1000,
    "max_nesting": 5,
    "max_complexity": 10,
    "min_duplicate_lines": 4,
    "docstrings_required": ["CLASS", "PUBLIC_FUNCTION"],
}
DOCSTRING_TARGETS = ("MODULE", "CLASS", "PUBLIC_FUNCTION", "METHOD")
DEFAULT_EXCLUSIONS = [".git", "venv", ".venv", "__pycache__"]

# The ML confidence threshold is fixed by model calibration (FR5.10). This value is used until
# a calibrated model is installed; it is shown read-only.
DEFAULT_ML_THRESHOLD = 0.72


def rules_for(analyser: str) -> list[Rule]:
    return [r for r in RULES if r.analyser == analyser]


def effective_rule(rule_id: str, rule_settings: dict) -> tuple[bool, str]:
    """(enabled, severity) for a rule after the project's settings are applied (FR17.1)."""
    rule = RULES_BY_ID[rule_id]
    setting = rule_settings.get(rule_id) or {}
    return bool(setting.get("enabled", True)), setting.get("severity_override") or rule.severity
