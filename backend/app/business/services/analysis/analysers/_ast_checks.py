"""Static checks written directly against the ast (no third-party tool needed)."""

import ast
from collections.abc import Iterator
from dataclasses import dataclass

from app.business.services.analysis.analysers._flow import (
    Definition,
    lineage,
    reaching_values,
)

SQL_WORDS = ("select ", "insert ", "update ", "delete ", "create ", "drop ", "alter ", " where ")
SECRET_NAMES = ("password", "passwd", "secret", "token", "api_key", "apikey", "private_key")
NOT_SECRET_SUFFIXES = ("_url", "_name", "_field", "_header", "_env", "_path", "_file", "_type")
SECURITY_NAMES = ("token", "password", "secret", "key", "nonce", "salt", "otp", "session")
RANDOM_FUNCS = {
    "random",
    "randint",
    "choice",
    "choices",
    "randrange",
    "getrandbits",
    "sample",
    "uniform",
    "triangular",
    "randbytes",
    "Random",
}
EXEC_FUNCS = {"eval", "exec", "compile"}
SUBPROCESS_FUNCS = {"run", "call", "check_call", "check_output", "Popen"}
# These always run their argument through a shell.
SHELL_FUNCS = {"os.system", "os.popen", "subprocess.getoutput", "subprocess.getstatusoutput"}
RESOURCE_FUNCS = {"open", "io.open", "socket.socket", "sqlite3.connect"}
JUMPS = (ast.Return, ast.Raise, ast.Break, ast.Continue)
HTTP_FUNCS = {"get", "post", "put", "patch", "delete", "request", "head", "options"}


@dataclass
class Hit:
    rule_id: str
    node: ast.AST
    message: str
    extra: str = ""
    detail: dict | None = None  # extra evidence fields, such as flow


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


def import_aliases(tree: ast.Module) -> dict[str, str]:
    """Local names bound by absolute imports anywhere in the file, mapped to the dotted name
    they stand for: `import subprocess as sp` gives sp -> subprocess and `from os import
    system` gives system -> os.system. A name bound to two different targets is left out,
    because which one a call uses cannot be known without running the code. Relative imports
    name the repository's own modules and are not mapped."""
    seen: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    seen.setdefault(alias.asname, set()).add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                if alias.name != "*":
                    local = alias.asname or alias.name
                    seen.setdefault(local, set()).add(f"{node.module}.{alias.name}")
    return {local: next(iter(t)) for local, t in seen.items() if len(t) == 1}


def resolve(name: str, aliases: dict[str, str]) -> str:
    """The normalised dotted name of a call target: its first part replaced by what an
    import bound it to ('sp.run' -> 'subprocess.run'), or name unchanged."""
    if not name:
        return name
    head, _, rest = name.partition(".")
    target = aliases.get(head)
    if target is None:
        return name
    return f"{target}.{rest}" if rest else target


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


def _own_breaks(loop: ast.For | ast.AsyncFor | ast.While) -> bool:
    """A break that leaves this loop: not one in an inner loop's body or in a nested function
    or class. A break in an inner loop's `else` block leaves this loop, because that block
    runs after the inner loop has finished."""
    stack: list[ast.AST] = list(loop.body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Break):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            stack.extend(node.orelse)
            continue
        stack.extend(ast.iter_child_nodes(node))
    return False


def _loops_forever(node: ast.While) -> bool:
    return isinstance(node.test, ast.Constant) and bool(node.test.value) and not _own_breaks(node)


def _ends(stmt: ast.stmt) -> bool:
    """Control never reaches the statement after this one: every path through it returns,
    raises, breaks, continues or loops forever."""
    if isinstance(stmt, JUMPS):
        return True
    if isinstance(stmt, ast.If):
        return _ends_block(stmt.body) and _ends_block(stmt.orelse)
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        return _ends_block(stmt.body)
    if isinstance(stmt, (ast.Try, ast.TryStar)):
        if _ends_block(stmt.finalbody):
            return True
        through = _ends_block(stmt.body) or _ends_block(stmt.orelse)
        return through and all(_ends_block(h.body) for h in stmt.handlers)
    if isinstance(stmt, ast.While):
        return _loops_forever(stmt)
    if isinstance(stmt, ast.Match):
        return _has_default(stmt) and all(_ends_block(c.body) for c in stmt.cases)
    return False


def _ends_block(body: list[ast.stmt]) -> bool:
    return any(_ends(s) for s in body)


def _has_default(node: ast.Match) -> bool:
    return any(
        isinstance(c.pattern, ast.MatchAs) and c.pattern.pattern is None and c.guard is None
        for c in node.cases
    )


def _live_prefix(body: list[ast.stmt]) -> list[ast.stmt]:
    """The statements up to and including the first one after which nothing runs."""
    for i, stmt in enumerate(body):
        if _ends(stmt):
            return body[: i + 1]
    return body


def _always_returns(body: list[ast.stmt]) -> bool:
    """Every path through body leaves the function by return or raise (dead code ignored)."""
    body = _live_prefix(body)
    if not body:
        return False
    last = body[-1]
    if isinstance(last, (ast.Return, ast.Raise)):
        return True
    if isinstance(last, ast.If):
        return _always_returns(last.body) and _always_returns(last.orelse)
    if isinstance(last, (ast.With, ast.AsyncWith)):
        return _always_returns(last.body)
    if isinstance(last, (ast.Try, ast.TryStar)):
        if last.finalbody and _always_returns(last.finalbody):
            return True
        return _always_returns(last.body + last.orelse) and all(
            _always_returns(h.body) for h in last.handlers
        )
    if isinstance(last, ast.While):
        return _loops_forever(last)
    if isinstance(last, ast.Match):
        return _has_default(last) and all(_always_returns(c.body) for c in last.cases)
    return False


def _live_statements(body: list[ast.stmt]) -> Iterator[ast.stmt]:
    """Statements of body that are not after a terminal statement in their own block, and
    the live statements of every block nested in them. Nested functions and classes are not
    entered."""
    for stmt in _live_prefix(body):
        yield stmt
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for name in ("body", "orelse", "finalbody"):
            block = getattr(stmt, name, None)
            if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
                yield from _live_statements(block)
        for handler in getattr(stmt, "handlers", []):
            yield from _live_statements(handler.body)
        for case in getattr(stmt, "cases", []):
            yield from _live_statements(case.body)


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
    hits.extend(_check_secrets(tree))
    aliases = import_aliases(tree)
    parents: dict[int, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[id(child)] = parent

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            hits.extend(_check_call(node, in_with, parents, aliases))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            hits.extend(_check_function(node))
        elif isinstance(node, ast.ExceptHandler):
            if node.type is None:
                hits.append(Hit("CA-REL-001", node, "Bare except: catches every exception."))
            if all(isinstance(s, ast.Pass) or _is_ellipsis(s) for s in node.body):
                hits.append(Hit("CA-REL-002", node, "Exception is caught and silently ignored."))
        elif isinstance(node, (ast.Try, ast.TryStar)) and node.finalbody:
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


def _check_finally(node: ast.Try | ast.TryStar, parents: dict[int, ast.AST]) -> list[Hit]:
    hits = []
    for stmt in node.finalbody:
        # A function or class defined in finally has its own returns.
        nested = isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        for inner in [stmt] if nested else [stmt, *own_nodes(stmt)]:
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
    """Statement lists directly inside node. Handler and case bodies are reached through their
    own ExceptHandler and match_case nodes, which ast.walk also visits."""
    out = []
    for name in ("body", "orelse", "finalbody"):
        block = getattr(node, name, None)
        if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
            out.append(block)
    return out


COMPOUND_NAMES = {
    ast.If: "if/else",
    ast.Try: "try",
    ast.TryStar: "try",
    ast.With: "with",
    ast.AsyncWith: "with",
    ast.Match: "match",
    ast.While: "while True",
}


def _unreachable(block: list[ast.stmt]) -> list[Hit]:
    for i, stmt in enumerate(block[:-1]):
        if not _ends(stmt):
            continue
        if isinstance(stmt, JUMPS):
            message = f"Unreachable code after {type(stmt).__name__.lower()}."
        else:
            message = (
                f"Unreachable code: every path through the {COMPOUND_NAMES[type(stmt)]} "
                f"above (line {stmt.lineno}) returns, raises, breaks or continues."
            )
        return [Hit("CA-BUG-007", block[i + 1], message)]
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
    # Only returns that can run count: a return after a terminal statement is dead code.
    # A yield anywhere, even in dead code, still makes the function a generator.
    returns = [n for n in _live_statements(func.body) if isinstance(n, ast.Return)]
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


def _secret_name(name: str) -> bool:
    name = name.lower().rsplit(".", 1)[-1]
    return (
        bool(name)
        and any(s in name for s in SECRET_NAMES)
        and not name.endswith(NOT_SECRET_SUFFIXES)
    )


def possible_secrets(tree: ast.Module) -> list[ast.Constant]:
    return [node for _, node in named_literals(tree)]


def named_literals(tree: ast.Module) -> list[tuple[str, ast.Constant]]:
    """String literals assigned, passed as a keyword or used as a default for a name that looks
    like a secret, with that name. possible_secrets() uses every one to redact evidence, even
    when CA-SEC-004 is off; the rule itself filters out short values and placeholders."""
    out: list[tuple[str, ast.Constant]] = []

    def literal(node: ast.AST | None) -> ast.Constant | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)) and node.value:
            return node
        return None

    for node in ast.walk(tree):
        pairs: list[tuple[str, ast.AST | None]] = []
        if isinstance(node, ast.Assign):
            pairs = [(dotted(t), node.value) for t in node.targets]
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            pairs = [(dotted(node.target), node.value)]
        elif isinstance(node, ast.keyword) and node.arg:
            pairs = [(node.arg, node.value)]
        elif isinstance(node, ast.Dict):
            pairs = [
                (k.value, v)
                for k, v in zip(node.keys, node.values, strict=False)
                if isinstance(k, ast.Constant) and isinstance(k.value, str)
            ]
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            args = node.args
            positional = [*args.posonlyargs, *args.args]
            pairs = [
                (a.arg, d)
                for a, d in zip(
                    positional[len(positional) - len(args.defaults) :], args.defaults, strict=False
                )
            ] + [(a.arg, d) for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=False)]
        elif isinstance(node, ast.Compare) and len(node.comparators) == 1:
            pairs = [(dotted(node.left), node.comparators[0])]
        for name, value in pairs:
            found = literal(value)
            if found is not None and _secret_name(name):
                out.append((name.lower().rsplit(".", 1)[-1], found))
    return out


PLACEHOLDERS = {"changeme", "password", "changeit", "example", "xxxxxxxx", "secret", "token"}


def _check_secrets(tree: ast.Module) -> list[Hit]:
    """CA-SEC-004: a string of at least 8 characters, with no spaces and not a placeholder,
    assigned, passed as a keyword, used as a default, used as a dict value or compared with
    a secret-looking name."""
    hits = []
    for name, node in named_literals(tree):
        value = node.value
        if not isinstance(value, str):
            continue
        if len(value) < 8 or " " in value or value.lower() in PLACEHOLDERS:
            continue
        hits.append(Hit("CA-SEC-004", node, f"Hardcoded secret in {name}.", extra=name))
    return hits


def _check_call(
    call: ast.Call, in_with: set[int], parents: dict[int, ast.AST], aliases: dict[str, str]
) -> list[Hit]:
    name = resolve(dotted(call.func), aliases)
    short = name.rsplit(".", 1)[-1]
    hits: list[Hit] = []

    if name in EXEC_FUNCS and call.args and _may_vary(call.args[0], parents):
        hits.append(Hit("CA-SEC-001", call, f"{name}() runs code built from a non-constant value."))

    if short in ("execute", "executemany", "executescript", "raw", "text") and call.args:
        hits.extend(_check_sql(call, short, parents))

    if name in SHELL_FUNCS:
        if call.args and _may_vary(call.args[0], parents):
            hits.append(
                Hit("CA-SEC-003", call, f"{name}() runs a shell command built from a variable.")
            )
    elif name.startswith("subprocess.") and short in SUBPROCESS_FUNCS:
        shell = keyword(call, "shell")
        shell_on = isinstance(shell, ast.Constant) and shell.value is True
        if shell_on and call.args and _may_vary(call.args[0], parents):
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

    # Only `x = open(...)` is reported; chains like open(p).read() are left alone, and a
    # resource stored on an attribute or in a container has been handed to its owner.
    if name in RESOURCE_FUNCS and id(call) not in in_with:
        stmt = parents.get(id(call))
        var = _resource_name(stmt, call)
        if var and not _released(stmt, var, parents):
            hits.append(
                Hit(
                    "CA-REL-003",
                    call,
                    f"{name}() result {var} is not closed on every path; "
                    "use a with block or close it in finally.",
                )
            )
    return hits


def _sql_words(node: ast.AST) -> bool:
    return any(w in f" {string_text(node)} " for w in SQL_WORDS)


def _dynamic_lines(definition: Definition) -> list[int]:
    """Lines in the value's lineage that add non-constant text with string formatting: a
    formatted assignment, or `q += x` where x is not constant. `q += " LIMIT 1"` adds only
    constant text, so it is not one."""
    lines = []
    for d in lineage(definition):
        if d.value is None or d.line is None:
            continue
        if d.priors:  # q += part
            part = d.value.right  # type: ignore[attr-defined]
            dynamic = not is_constant(part) and not (
                isinstance(part, ast.JoinedStr) and not is_formatted_string(part)
            )
        else:
            dynamic = is_formatted_string(d.value)
        if dynamic:
            lines.append(d.line)
    return sorted(lines)


def _formatted_sql(definition: Definition) -> list[int]:
    """The lines where non-constant text is formatted into the value, when the value or any
    value it extends has SQL; empty otherwise."""
    chain = lineage(definition)
    if not any(d.value is not None and _sql_words(d.value) for d in chain):
        return []
    return _dynamic_lines(definition)


def _check_sql(call: ast.Call, short: str, parents: dict[int, ast.AST]) -> list[Hit]:
    sql = call.args[0]
    if is_formatted_string(sql) and _sql_words(sql):
        return [
            Hit("CA-SEC-002", call, f"SQL built with string formatting is passed to {short}().")
        ]
    if not isinstance(sql, ast.Name):
        return []
    # One step back: an assignment to this name that can reach the call (GAP 1). The flow
    # evidence names the lines that format non-constant text into it.
    unsafe = sorted({line for d in reaching_values(sql, parents) for line in _formatted_sql(d)})
    if not unsafe:
        return []
    return [
        Hit(
            "CA-SEC-002",
            call,
            f"SQL built with string formatting in {sql.id} (line {unsafe[0]}) is passed to "
            f"{short}().",
            detail={"flow": {"name": sql.id, "line": unsafe[0], "lines": unsafe}},
        )
    ]


def _may_vary(arg: ast.expr, parents: dict[int, ast.AST]) -> bool:
    """False only when arg is a constant, or a name that holds a constant on every path."""
    if is_constant(arg):
        return False
    if not isinstance(arg, ast.Name):
        return True
    values = reaching_values(arg, parents)
    if not values:
        return True
    return not all(_constant_lineage(d) for d in values)


def _constant_lineage(definition: Definition) -> bool:
    """The value is constant, and so is every part a `c += "..."` chain added to it."""
    for d in lineage(definition):
        if d.value is None:
            return False
        parts = [d.value.right] if d.priors else [d.value]
        if not all(is_constant(p) for p in parts):
            return False
    return True


def _resource_name(stmt: ast.AST | None, call: ast.Call) -> str:
    if isinstance(stmt, ast.Assign) and stmt.value is call:
        names = [t.id for t in stmt.targets if isinstance(t, ast.Name)]
        return names[0] if len(names) == len(stmt.targets) else ""
    if isinstance(stmt, ast.AnnAssign) and stmt.value is call and isinstance(stmt.target, ast.Name):
        return stmt.target.id
    return ""


def _is_var(node: ast.AST | None, var: str) -> bool:
    return isinstance(node, ast.Name) and node.id == var


def _closes(finalbody: list[ast.stmt], var: str) -> bool:
    """finally calls var.close() unconditionally (as one of its own statements)."""
    return any(
        isinstance(s, ast.Expr)
        and isinstance(s.value, ast.Call)
        and dotted(s.value.func) == f"{var}.close"
        for s in finalbody
    )


def _position(stmt: ast.stmt, parents: dict[int, ast.AST]) -> tuple[ast.AST | None, list, int]:
    parent = parents.get(id(stmt))
    for block in _blocks(parent) if parent is not None else []:
        for i, s in enumerate(block):
            if s is stmt:
                return parent, block, i
    return parent, [], -1


def _released(stmt: ast.stmt, var: str, parents: dict[int, ast.AST]) -> bool:
    """True only when the resource is released on every path, or clearly handed over.

    The check is deliberately conservative (GAP 3). Nothing else may run between opening the
    resource and the statement that protects it, because anything that raises there leaks it.
    Accepted:
    * `x = open(p)` inside a try body whose finally calls x.close() unconditionally;
    * `x = open(p)` directly followed by such a try, by `with x:` or `with closing(x):`;
    * `x = open(p)` directly followed by `return x`, `yield x` or `obj.attr = x`.
    The resource calls are open, io.open, socket.socket and sqlite3.connect, also through
    import aliases. A close() elsewhere (after other statements, in a branch, in a nested
    function or without finally) does not count.
    """
    parent, block, i = _position(stmt, parents)
    if i < 0:
        return False
    if (
        isinstance(parent, (ast.Try, ast.TryStar))
        and block is parent.body
        and _closes(parent.finalbody, var)
    ):
        return True
    if i + 1 >= len(block):
        return False
    nxt = block[i + 1]
    if isinstance(nxt, (ast.Try, ast.TryStar)):
        return _closes(nxt.finalbody, var)
    if isinstance(nxt, (ast.With, ast.AsyncWith)):
        return any(
            _is_var(item.context_expr, var)
            or (
                isinstance(item.context_expr, ast.Call)
                and dotted(item.context_expr.func).rsplit(".", 1)[-1] == "closing"
                and bool(item.context_expr.args)
                and _is_var(item.context_expr.args[0], var)
            )
            for item in nxt.items
        )
    if isinstance(nxt, ast.Return):
        return _is_var(nxt.value, var)
    if isinstance(nxt, ast.Expr) and isinstance(nxt.value, ast.Yield):
        return _is_var(nxt.value.value, var)
    if isinstance(nxt, ast.Assign):
        # obj.attr = x hands it to an owning object. obj[k] = x stores it in a container,
        # which is not an approved hand-over: the container may never close it.
        return _is_var(nxt.value, var) and all(isinstance(t, ast.Attribute) for t in nxt.targets)
    return False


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
