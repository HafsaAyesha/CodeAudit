"""Static checks written directly against the ast (no third-party tool needed)."""

import ast
from collections.abc import Iterator
from dataclasses import dataclass

SQL_WORDS = ("select ", "insert ", "update ", "delete ", "create ", "drop ", "alter ", " where ")
SECRET_NAMES = ("password", "passwd", "secret", "token", "api_key", "apikey", "private_key")
NOT_SECRET_SUFFIXES = ("_url", "_name", "_field", "_header", "_env", "_path", "_file", "_type")
SECURITY_NAMES = ("token", "password", "secret", "key", "nonce", "salt", "otp", "session")
RANDOM_FUNCS = {"random", "randint", "choice", "choices", "randrange", "getrandbits", "sample"}
EXEC_FUNCS = {"eval", "exec", "compile"}
SUBPROCESS_FUNCS = {"run", "call", "check_call", "check_output", "Popen"}
HTTP_FUNCS = {"get", "post", "put", "patch", "delete", "request", "head", "options"}


@dataclass
class Hit:
    rule_id: str
    node: ast.AST
    message: str
    extra: str = ""


def dotted(node: ast.AST) -> str:
    """'os.path.join' for an attribute chain, '' when it is not a plain name chain."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def is_constant(node: ast.AST | None) -> bool:
    if node is None or isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.List, ast.Tuple)):
        return all(is_constant(e) for e in node.elts)
    return False


def is_formatted_string(node: ast.AST) -> bool:
    """f-string, '...' % x, '...'.format(x) or '...' + x."""
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mod, ast.Add)):
        return not (is_constant(node.left) and is_constant(node.right))
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "format"
    )


def string_text(node: ast.AST) -> str:
    """Constant text inside a (possibly formatted) string expression, lower-cased."""
    return " ".join(
        sub.value
        for sub in ast.walk(node)
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str)
    ).lower()


def keyword(call: ast.Call, name: str) -> ast.expr | None:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


def _is_false(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is False


def _always_returns(body: list[ast.stmt]) -> bool:
    if not body:
        return False
    last = body[-1]
    if isinstance(last, (ast.Return, ast.Raise)):
        return True
    if isinstance(last, ast.If):
        return _always_returns(last.body) and _always_returns(last.orelse)
    if isinstance(last, (ast.With, ast.AsyncWith)):
        return _always_returns(last.body)
    if isinstance(last, ast.Try):
        if last.finalbody and _always_returns(last.finalbody):
            return True
        return _always_returns(last.body + last.orelse) and all(
            _always_returns(h.body) for h in last.handlers
        )
    if isinstance(last, ast.While) and isinstance(last.test, ast.Constant) and last.test.value:
        return not any(isinstance(n, ast.Break) for n in ast.walk(last))
    if isinstance(last, ast.Match):
        has_default = any(
            isinstance(c.pattern, ast.MatchAs) and c.pattern.pattern is None for c in last.cases
        )
        return has_default and all(_always_returns(c.body) for c in last.cases)
    return False


def own_nodes(func: ast.AST) -> Iterator[ast.AST]:
    """Nodes of a function body, not descending into nested functions, classes or lambdas."""
    stack = list(ast.iter_child_nodes(func))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(node))


def check(tree: ast.Module) -> list[Hit]:
    hits: list[Hit] = []
    in_with = {
        id(item.context_expr)
        for node in ast.walk(tree)
        if isinstance(node, (ast.With, ast.AsyncWith))
        for item in node.items
    }
    parents: dict[int, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[id(child)] = parent

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            hits.extend(_check_call(node, in_with, parents))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            hits.extend(_check_function(node))
        elif isinstance(node, ast.ExceptHandler):
            if node.type is None:
                hits.append(Hit("CA-REL-001", node, "Bare except: catches every exception."))
            if all(isinstance(s, ast.Pass) or _is_ellipsis(s) for s in node.body):
                hits.append(Hit("CA-REL-002", node, "Exception is caught and silently ignored."))
        elif isinstance(node, ast.Try) and node.finalbody:
            hits.extend(_check_finally(node, parents))
        elif isinstance(node, ast.Compare):
            hits.extend(_check_identity(node))
        elif isinstance(node, (ast.If, ast.While)):
            test = node.test
            # `while True:` is an intentional loop, not a mistake.
            loop_forever = isinstance(node, ast.While) and bool(getattr(test, "value", False))
            if isinstance(test, ast.Constant) and not loop_forever:
                state = "true" if test.value else "false"
                hits.append(Hit("CA-BUG-011", node, f"Condition is always {state}."))
        elif isinstance(node, ast.Assign):
            hits.extend(_check_secret_assign(node))
        for block in _blocks(node):
            hits.extend(_unreachable(block))
    return hits


def _is_ellipsis(stmt: ast.stmt) -> bool:
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and stmt.value.value is Ellipsis
    )


def _check_identity(node: ast.Compare) -> list[Hit]:
    for op, right in zip(node.ops, node.comparators, strict=False):
        if not isinstance(op, (ast.Is, ast.IsNot)):
            continue
        for side in (node.left, right):
            if (
                isinstance(side, ast.Constant)
                and isinstance(side.value, (str, bytes, int, float))
                and not isinstance(side.value, bool)
            ):
                word = "is not" if isinstance(op, ast.IsNot) else "is"
                return [
                    Hit(
                        "CA-BUG-010",
                        node,
                        f"'{word}' compares identity with the literal {side.value!r}; "
                        "use == or != instead.",
                    )
                ]
    return []


def _check_finally(node: ast.Try, parents: dict[int, ast.AST]) -> list[Hit]:
    hits = []
    for stmt in node.finalbody:
        for inner in [stmt, *own_nodes(stmt)]:
            if isinstance(inner, ast.Return) or (
                isinstance(inner, ast.Break) and not _loop_between(inner, node, parents)
            ):
                kind = type(inner).__name__.lower()
                hits.append(
                    Hit(
                        "CA-REL-005", inner, f"{kind} inside finally discards any active exception."
                    )
                )
    return hits


def _loop_between(node: ast.AST, stop: ast.AST, parents: dict[int, ast.AST]) -> bool:
    current = parents.get(id(node))
    while current is not None and current is not stop:
        if isinstance(current, (ast.For, ast.While, ast.AsyncFor)):
            return True
        current = parents.get(id(current))
    return False


def _blocks(node: ast.AST) -> list[list[ast.stmt]]:
    out = []
    for name in ("body", "orelse", "finalbody"):
        block = getattr(node, name, None)
        if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
            out.append(block)
    return out


def _unreachable(block: list[ast.stmt]) -> list[Hit]:
    for i, stmt in enumerate(block[:-1]):
        if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
            kind = type(stmt).__name__.lower()
            return [Hit("CA-BUG-007", block[i + 1], f"Unreachable code after {kind}.")]
    return []


def _check_function(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[Hit]:
    hits = []
    defaults = [*func.args.defaults, *[d for d in func.args.kw_defaults if d is not None]]
    for default in defaults:
        if isinstance(default, (ast.List, ast.Dict, ast.Set)) or (
            isinstance(default, ast.Call) and dotted(default.func) in ("list", "dict", "set")
        ):
            hits.append(
                Hit(
                    "CA-REL-004",
                    default,
                    f"Mutable default argument in {func.name}(); it is shared between calls.",
                )
            )
    nodes = list(own_nodes(func))
    returns = [n for n in nodes if isinstance(n, ast.Return)]
    is_generator = any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in nodes)
    if any(r.value is not None for r in returns) and not is_generator:
        bare = any(r.value is None for r in returns)
        if bare or not _always_returns(func.body):
            hits.append(
                Hit(
                    "CA-BUG-006",
                    func,
                    f"{func.name}() returns a value on some paths and None on others.",
                    extra=func.name,
                )
            )
    return hits


def _check_secret_assign(node: ast.Assign) -> list[Hit]:
    if not (isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
        return []
    value = node.value.value
    if len(value) < 8 or " " in value or value.lower() in ("changeme", "password"):
        return []
    for target in node.targets:
        name = dotted(target).lower().rsplit(".", 1)[-1]
        if name and any(s in name for s in SECRET_NAMES) and not name.endswith(NOT_SECRET_SUFFIXES):
            return [Hit("CA-SEC-004", node, f"Hardcoded secret assigned to {name}.", extra=name)]
    return []


def _check_call(call: ast.Call, in_with: set[int], parents: dict[int, ast.AST]) -> list[Hit]:
    name = dotted(call.func)
    short = name.rsplit(".", 1)[-1]
    hits: list[Hit] = []

    if name in EXEC_FUNCS and call.args and not is_constant(call.args[0]):
        hits.append(Hit("CA-SEC-001", call, f"{name}() runs code built from a non-constant value."))

    if short in ("execute", "executemany", "executescript", "raw", "text") and call.args:
        sql = call.args[0]
        if is_formatted_string(sql) and any(w in f" {string_text(sql)} " for w in SQL_WORDS):
            hits.append(
                Hit("CA-SEC-002", call, f"SQL built with string formatting is passed to {short}().")
            )

    if name in ("os.system", "os.popen"):
        if call.args and not is_constant(call.args[0]):
            hits.append(
                Hit("CA-SEC-003", call, f"{name}() runs a shell command built from a variable.")
            )
    elif name.startswith("subprocess.") and short in SUBPROCESS_FUNCS:
        shell = keyword(call, "shell")
        shell_on = isinstance(shell, ast.Constant) and shell.value is True
        if shell_on and call.args and not is_constant(call.args[0]):
            hits.append(
                Hit(
                    "CA-SEC-003",
                    call,
                    f"{name}(shell=True) runs a command built from a variable.",
                )
            )

    if name in ("pickle.load", "pickle.loads", "marshal.load", "marshal.loads", "dill.loads"):
        hits.append(Hit("CA-SEC-005", call, f"{name}() can run code from untrusted data."))
    elif name in ("yaml.load", "yaml.load_all"):
        loader = keyword(call, "Loader") or (call.args[1] if len(call.args) > 1 else None)
        if loader is None or "safe" not in dotted(loader).lower():
            hits.append(
                Hit("CA-SEC-005", call, f"{name}() without SafeLoader can build arbitrary objects.")
            )

    weak_new = (
        name == "hashlib.new"
        and call.args
        and isinstance(call.args[0], ast.Constant)
        and str(call.args[0].value).lower() in ("md5", "sha1")
    )
    if (name in ("hashlib.md5", "hashlib.sha1") or weak_new) and not _is_false(
        keyword(call, "usedforsecurity")
    ):
        hits.append(Hit("CA-SEC-006", call, f"Weak hash function {name}()."))

    if name.startswith("random.") and short in RANDOM_FUNCS:
        target = _assigned_name(call, parents)
        if target and any(s in target.lower() for s in SECURITY_NAMES):
            hits.append(
                Hit(
                    "CA-SEC-007",
                    call,
                    f"{name}() is not cryptographically secure; use the secrets module "
                    f"for {target}.",
                )
            )

    if _is_false(keyword(call, "verify")) and (
        name.startswith(("requests.", "httpx.")) or short in HTTP_FUNCS or short == "Client"
    ):
        hits.append(Hit("CA-SEC-008", call, f"{name}() disables TLS certificate verification."))

    # Only `x = open(...)` is reported; chains like open(p).read() are left alone.
    if (
        name in ("open", "io.open", "socket.socket", "sqlite3.connect")
        and id(call) not in in_with
        and isinstance(parents.get(id(call)), (ast.Assign, ast.AnnAssign))
    ):
        hits.append(Hit("CA-REL-003", call, f"{name}() result is not closed by a with block."))
    return hits


def _assigned_name(call: ast.Call, parents: dict[int, ast.AST]) -> str:
    """The variable, keyword or function a value flows into (for security-name checks)."""
    node: ast.AST | None = call
    for _ in range(4):
        node = parents.get(id(node))
        if isinstance(node, ast.Assign):
            return dotted(node.targets[0])
        if isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            return dotted(node.target)
        if isinstance(node, ast.keyword):
            return node.arg or ""
        if isinstance(node, ast.Return):
            func: ast.AST | None = node
            while func is not None and not isinstance(
                func, (ast.FunctionDef, ast.AsyncFunctionDef)
            ):
                func = parents.get(id(func))
            return func.name if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)) else ""
        if node is None or isinstance(node, ast.stmt):
            return ""
    return ""
