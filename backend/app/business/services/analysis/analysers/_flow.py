"""Limited one-step, intra-procedural reaching-value analysis (FE-1, technique 3).

Answers one question for the security rules: which assignments to a plain local name can reach
a given use of that name? It is not a taint analysis. It follows a value through assignments in
one scope only: never into another function, class body, module or attribute (LI-2), and never
through a second variable (`a = f"..."; b = a; execute(b)` is not followed).

The walk follows the structure of the code instead of the line numbers:

* statements are visited in order, and a later plain assignment replaces earlier ones;
* `if`, `match` and `try` merge the values from every branch that can fall through, and a
  branch that always returns or raises contributes nothing after it;
* loop bodies are iterated to a fixed point, so a value assigned late in a loop reaches a use
  earlier in the loop;
* nested function and class bodies are never entered: their assignments bind other scopes;
* a name bound by a comprehension's own `for` is that comprehension's variable: unknown.

The result is a "may" answer: every assignment that can reach the use on some path. A
definition whose value is unknown (a parameter, a global, a loop variable, an import, an
unpacking) is represented with value None, so a caller can tell "always this constant" from
"possibly something else".
"""

import ast
from dataclasses import dataclass, field

SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda, ast.Module)
NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
LOOPS = (ast.For, ast.AsyncFor, ast.While)
TRIES = (ast.Try, ast.TryStar)


@dataclass(eq=False)
class Definition:
    """One assignment that may reach a use. value None means the value is unknown.

    Definitions compare by identity, and the walker makes one per statement, so states stay
    small and loops reach a fixed point. For `q += x`, value is `q + x` and priors holds the
    definitions q may have had before it.
    """

    value: ast.expr | None
    line: int | None  # None: bound outside this scope (parameter, global, builtin)
    priors: set["Definition"] = field(default_factory=set)


OUTSIDE = Definition(None, None)
State = frozenset[Definition]


class _Found(Exception):
    def __init__(self, state: State) -> None:
        self.state = state


def enclosing_scope(node: ast.AST, parents: dict[int, ast.AST]) -> tuple[ast.AST | None, set[int]]:
    """The innermost function, class, lambda or module around node, and the ids of the
    statements between them (the path the walk has to follow to reach node)."""
    path: set[int] = set()
    current = parents.get(id(node))
    while current is not None and not isinstance(current, SCOPES):
        if isinstance(current, ast.stmt):
            path.add(id(current))
        current = parents.get(id(current))
    return current, path


COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _comprehension_binds(use: ast.Name, parents: dict[int, ast.AST]) -> bool:
    """use is inside a comprehension whose own `for` binds its name. A comprehension is a
    scope of its own, so the name is then the loop variable, never the enclosing one. Only
    the first generator's iterable is evaluated outside it."""
    below: list[ast.AST] = [use]  # the path from use up to node
    node = parents.get(id(use))
    while node is not None and not isinstance(node, SCOPES):
        if isinstance(node, COMPREHENSIONS):
            first = node.generators[0]
            # The walk passes the `comprehension` node before reaching its iterable.
            outside = len(below) >= 2 and below[-1] is first and below[-2] is first.iter
            if not outside and any(_unpacks(g.target, use.id) for g in node.generators):
                return True
        below.append(node)
        node = parents.get(id(node))
    return False


def reaching_values(use: ast.Name, parents: dict[int, ast.AST]) -> State:
    """Every definition of use.id that can reach use, within its own scope."""
    scope, path = enclosing_scope(use, parents)
    if scope is None or isinstance(scope, ast.Lambda) or _comprehension_binds(use, parents):
        return frozenset({OUTSIDE})
    walker = _Reach(use.id, path)
    try:
        walker.block(scope.body, frozenset({OUTSIDE}), True, None)
    except _Found as found:
        return found.state
    return frozenset()


def _binds(target: ast.AST, name: str) -> bool:
    return isinstance(target, ast.Name) and target.id == name


def _unpacks(target: ast.AST, name: str) -> bool:
    if isinstance(target, (ast.Tuple, ast.List)):
        return any(_unpacks(e, name) for e in target.elts)
    if isinstance(target, ast.Starred):
        return _unpacks(target.value, name)
    return _binds(target, name)


def _walrus(stmt: ast.stmt, name: str) -> list[ast.NamedExpr]:
    """`(name := value)` inside the statement's own expressions."""
    out = []
    stack: list[ast.AST] = [
        child for child in ast.iter_child_nodes(stmt) if not isinstance(child, ast.stmt)
    ]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.NamedExpr) and node.target.id == name:
            out.append(node)
        if not isinstance(node, (ast.Lambda, ast.stmt)):
            stack.extend(ast.iter_child_nodes(node))
    return out


def _pattern_binds(pattern: ast.AST, name: str) -> bool:
    return any(
        isinstance(p, (ast.MatchAs, ast.MatchStar)) and p.name == name for p in ast.walk(pattern)
    ) or any(isinstance(p, ast.MatchMapping) and p.rest == name for p in ast.walk(pattern))


class _Reach:
    def __init__(self, name: str, path: set[int]) -> None:
        self.name = name
        self.path = path
        self.made: dict[tuple[int, str], Definition] = {}

    def make(self, node: ast.AST, value: ast.expr | None, line: int | None) -> Definition:
        key = (id(node), "value" if value is not None else "opaque")
        if key not in self.made:
            self.made[key] = Definition(value, line)
        return self.made[key]

    def _contains(self, stmts: list[ast.stmt]) -> bool:
        return any(id(s) in self.path for s in stmts)

    def block(
        self, stmts: list[ast.stmt], state: State, search: bool, seen: set[Definition] | None
    ) -> State:
        """The state after stmts; empty when control can't get past them. While searching,
        raise _Found with the state at the statement that holds the use."""
        for stmt in stmts:
            if seen is not None:
                seen |= state
            state = self.stmt(stmt, state, search and id(stmt) in self.path, seen)
        if seen is not None:
            seen |= state
        return state

    def opaque(self, node: ast.stmt | ast.excepthandler) -> State:
        return frozenset({self.make(node, None, node.lineno)})

    def stmt(
        self, stmt: ast.stmt, state: State, on_path: bool, seen: set[Definition] | None
    ) -> State:
        name = self.name
        blocks = _sub_blocks(stmt)
        if on_path and not any(self._contains(b) for b in blocks):
            raise _Found(state)  # the use is in this statement's own expressions

        def sub(stmts: list[ast.stmt], entry: State) -> State:
            return self.block(stmts, entry, on_path and self._contains(stmts), seen)

        if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
            return frozenset()
        if isinstance(stmt, ast.If):
            return sub(stmt.body, state) | sub(stmt.orelse, state)
        if isinstance(stmt, LOOPS):
            return self._loop(stmt, state, on_path, seen)
        if isinstance(stmt, TRIES):
            return self._try(stmt, state, on_path, seen)
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            if any(i.optional_vars and _unpacks(i.optional_vars, name) for i in stmt.items):
                state = self.opaque(stmt)
            return sub(stmt.body, state)
        if isinstance(stmt, ast.Match):
            out: State = frozenset()
            irrefutable = False
            for case in stmt.cases:
                entry = self.opaque(stmt) if _pattern_binds(case.pattern, name) else state
                out |= sub(case.body, entry)
                if isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None:
                    irrefutable = irrefutable or case.guard is None
            return out if irrefutable else out | state
        return self._simple(stmt, state)

    def _simple(self, stmt: ast.stmt, state: State) -> State:
        name = self.name
        walrus = _walrus(stmt, name)
        if walrus:
            state = state | frozenset(self.make(w, w.value, w.lineno) for w in walrus)
        if isinstance(stmt, ast.Assign):
            if any(_binds(t, name) for t in stmt.targets):
                return frozenset({self.make(stmt, stmt.value, stmt.lineno)})
            if any(_unpacks(t, name) for t in stmt.targets):
                return self.opaque(stmt)
        elif isinstance(stmt, ast.AnnAssign):
            if stmt.value is not None and _binds(stmt.target, name):
                return frozenset({self.make(stmt, stmt.value, stmt.lineno)})
        elif isinstance(stmt, ast.AugAssign):
            if _binds(stmt.target, name):
                # q += x builds a new value from each value q may hold.
                key = (id(stmt), "value")
                if key not in self.made:
                    value = ast.BinOp(left=ast.Name(name, ast.Load()), op=stmt.op, right=stmt.value)
                    self.made[key] = Definition(value, stmt.lineno)
                aug = self.made[key]
                aug.priors |= state
                return frozenset({aug})
        elif isinstance(stmt, NESTED):
            if stmt.name == name:
                return self.opaque(stmt)
        elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for alias in stmt.names:
                bound = alias.asname or alias.name.split(".")[0]
                if bound == name:
                    return self.opaque(stmt)
        elif isinstance(stmt, (ast.Global, ast.Nonlocal)) and name in stmt.names:
            return frozenset({OUTSIDE})
        return state

    def _loop(
        self,
        stmt: ast.For | ast.AsyncFor | ast.While,
        state: State,
        on_path: bool,
        seen: set[Definition] | None,
    ) -> State:
        binds = isinstance(stmt, (ast.For, ast.AsyncFor)) and _unpacks(stmt.target, self.name)

        def body_entry(entry: State) -> State:
            return self.opaque(stmt) if binds else entry

        # Iterate to a fixed point: the back edge carries every state seen in the body.
        entry = state
        while True:
            inside: set[Definition] = set()
            self.block(stmt.body, body_entry(entry), False, inside)
            grown = entry | frozenset(inside)
            if grown == entry:
                break
            entry = grown
        if on_path and self._contains(stmt.body):
            self.block(stmt.body, body_entry(entry), True, seen)
        if seen is not None:
            seen |= entry
        # Leaving the loop: normally (then else) or by break, from any state seen inside.
        return self.block(stmt.orelse, entry, on_path and self._contains(stmt.orelse), seen)

    def _try(
        self, stmt: ast.Try | ast.TryStar, state: State, on_path: bool, seen: set[Definition] | None
    ) -> State:
        inside: set[Definition] = set()
        body_out = self.block(stmt.body, state, on_path and self._contains(stmt.body), inside)
        if seen is not None:
            seen |= inside
        # An exception can leave the body at any point, so a handler sees every state in it.
        raised = state | frozenset(inside)
        joined = self.block(stmt.orelse, body_out, on_path and self._contains(stmt.orelse), seen)
        for handler in stmt.handlers:
            entry = self.opaque(handler) if handler.name == self.name else raised
            joined |= self.block(
                handler.body, entry, on_path and self._contains(handler.body), seen
            )
        if on_path and self._contains(stmt.finalbody):
            # finally also runs while an exception propagates.
            self.block(stmt.finalbody, joined | raised, True, seen)
        return self.block(stmt.finalbody, joined, False, seen)


def _sub_blocks(stmt: ast.stmt) -> list[list[ast.stmt]]:
    if isinstance(stmt, NESTED):
        return []
    blocks: list[list[ast.stmt]] = []
    for attr in ("body", "orelse", "finalbody"):
        value = getattr(stmt, attr, None)
        if isinstance(value, list) and value and isinstance(value[0], ast.stmt):
            blocks.append(value)
    blocks.extend(h.body for h in getattr(stmt, "handlers", []))
    blocks.extend(c.body for c in getattr(stmt, "cases", []))
    return blocks


def lineage(definition: Definition) -> list[Definition]:
    """definition plus, for `q += x`, every definition q may have held before (transitively)."""
    out: list[Definition] = []
    stack = [definition]
    seen: set[int] = set()
    while stack:
        d = stack.pop()
        if id(d) in seen:
            continue
        seen.add(id(d))
        out.append(d)
        stack.extend(d.priors)
    return out
