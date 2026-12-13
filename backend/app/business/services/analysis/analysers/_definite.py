"""CA-BUG-008: definite assignment of a function's local names, checked on the ast.

Pylint reports a name used before it is assigned along straight-line code and simple `if`
branches (E0601, E0606). This check adds the paths Pylint does not follow, for local names of
one function at a time:

* a name read by `x += ...` before any assignment;
* a name assigned in only some `match` cases (or with no case that always matches);
* a name assigned only inside a `while` or `for` body and read after the loop or earlier in
  the body (the body may not run, or not yet have run);
* a name assigned in a `try` body and read in an `except` handler, in `finally`, or after a
  handler that does not leave the block.

A name is definitely assigned at a point when every path from the start of the function to
that point assigns it. Paths that end in `return`, `raise`, `break`, `continue`, a call to
`sys.exit`, `os._exit`, `exit`, `quit` or `os.abort`, a method call named `fail`, `skip`,
`skipTest`, `xfail` or `abort` (pytest.fail, self.fail, flask.abort), or a call to a function
of the same file that never returns (annotated `NoReturn` or `Never`, or with no `return` and
no path that reaches the end of its body) do not reach the code after them.

A `for` loop over a non-empty literal list or tuple, or over `range(N)` with a positive
constant N, runs its body at least once. A second `if` with exactly the same condition as an
earlier one is taken to go the same way.

Not covered, by design:
* module-level code and class bodies (Pylint checks those);
* names read inside nested functions, lambdas or classes (they run later);
* the target of a `for` loop read after the loop (Pylint's undefined-loop-variable warning,
  a common deliberate idiom);
* conditions that are related but not written the same way, such as `if a: x = 1` followed by
  `if not a: return` and `use(x)`;
* a `with` whose context manager suppresses exceptions: its body is taken to run to the end;
* a `match` whose cases are all members of one class, such as `case Color.RED`: it may cover
  every member (an enum), so the no-match path is not assumed.
"""

import ast
from collections.abc import Iterator
from dataclasses import dataclass

# None stands for "no path reaches here" (after return, raise, break or continue).
State = frozenset[str] | None

NO_RETURN = {"sys.exit", "os._exit", "exit", "quit", "os.abort"}
# Test and web helpers that always raise, matched by the last part of the called name
# (pytest.fail, self.fail, self.skipTest, flask.abort and the like).
NO_RETURN_METHODS = {"fail", "skip", "skipTest", "xfail", "abort"}
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


@dataclass(frozen=True)
class Unassigned:
    node: ast.Name
    message: str


def _join(*states: State) -> State:
    """Names assigned on every path that reaches here."""
    live = [s for s in states if s is not None]
    if not live:
        return None
    out = live[0]
    for s in live[1:]:
        out = out & s
    return out


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else ""
    return ""


def _target_names(target: ast.AST) -> Iterator[str]:
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            yield from _target_names(elt)
    elif isinstance(target, ast.Starred):
        yield from _target_names(target.value)


def _pattern_names(pattern: ast.AST) -> Iterator[str]:
    for node in ast.walk(pattern):
        if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            yield node.name
        elif isinstance(node, ast.MatchMapping) and node.rest:
            yield node.rest


def _irrefutable(case: ast.match_case) -> bool:
    pattern = case.pattern
    while isinstance(pattern, ast.MatchAs) and pattern.pattern is not None:
        pattern = pattern.pattern
    return case.guard is None and isinstance(pattern, ast.MatchAs) and pattern.pattern is None


def _enum_cases(cases: list[ast.match_case]) -> bool:
    """True when every case compares with a member of one class, such as `case Color.RED`.
    The cases may cover every member, so the no-match path is not assumed."""
    bases = set()
    for case in cases:
        pattern = case.pattern
        options = pattern.patterns if isinstance(pattern, ast.MatchOr) else [pattern]
        for option in options:
            if not (isinstance(option, ast.MatchValue) and isinstance(option.value, ast.Attribute)):
                return False
            bases.add(_dotted(option.value.value))
    return len(bases) == 1 and "" not in bases


def _always_true(test: ast.expr) -> bool:
    return isinstance(test, ast.Constant) and bool(test.value)


def _runs_once(iterable: ast.expr) -> bool:
    """True when a for loop over iterable always runs its body at least once: a non-empty
    literal list or tuple, or range() of a positive constant."""
    if isinstance(iterable, (ast.List, ast.Tuple)):
        return bool(iterable.elts) and not any(isinstance(e, ast.Starred) for e in iterable.elts)
    if (
        isinstance(iterable, ast.Call)
        and _dotted(iterable.func) == "range"
        and len(iterable.args) == 1
        and not iterable.keywords
    ):
        arg = iterable.args[0]
        return isinstance(arg, ast.Constant) and type(arg.value) is int and arg.value > 0
    return False


def local_names(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """Names the function binds in its own scope (Python makes them local), minus those it
    declares global or nonlocal. Parameters are included."""
    bound: set[str] = set()
    declared: set[str] = set()
    stack: list[ast.AST] = list(func.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            declared.update(node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
            stack.extend(node.decorator_list)
            continue
        elif isinstance(node, ast.Lambda):
            continue
        elif isinstance(node, COMPREHENSIONS):
            # Only a walrus inside a comprehension binds in the function.
            stack.extend(n for n in ast.walk(node) if isinstance(n, ast.NamedExpr))
            continue
        elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            bound.add(node.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            bound.update((a.asname or a.name).split(".")[0] for a in node.names)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        elif isinstance(node, ast.match_case):
            bound.update(_pattern_names(node.pattern))
        stack.extend(ast.iter_child_nodes(node))
    args = func.args
    params = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    params |= {a.arg for a in (args.vararg, args.kwarg) if a is not None}
    return (bound | params) - declared


def _own_statements(func: ast.AST) -> Iterator[ast.AST]:
    stack = list(ast.iter_child_nodes(func))
    while stack:
        node = stack.pop()
        if isinstance(node, SCOPES):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def no_return_functions(tree: ast.Module) -> frozenset[str]:
    """Names of the file's top-level functions that never return normally: annotated
    NoReturn or Never, or with no `return` or `yield` and no path that reaches the end of
    the body (every path raises or exits)."""
    names: set[str] = set()
    functions = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    for node in functions:
        returns = _dotted(node.returns) if node.returns is not None else ""
        if returns.split(".")[-1] in {"NoReturn", "Never"}:
            names.add(node.name)
    # A helper may raise only by calling another helper, so repeat until nothing changes.
    changed = True
    while changed:
        changed = False
        for node in functions:
            if node.name in names or any(
                isinstance(n, (ast.Return, ast.Yield, ast.YieldFrom)) for n in _own_statements(node)
            ):
                continue
            checker = _Checker(node, frozenset(names))
            checker.quiet += 1
            if checker.block(node.body, frozenset()) is None:
                names.add(node.name)
                changed = True
    return frozenset(names)


class _Checker:
    def __init__(
        self,
        func: ast.FunctionDef | ast.AsyncFunctionDef,
        no_return: frozenset[str] = frozenset(),
    ) -> None:
        self.locals = local_names(func)
        args = func.args
        self.params = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
        self.params |= {a.arg for a in (args.vararg, args.kwarg) if a is not None}
        self.loop_targets: set[str] = set()
        self.found: dict[str, Unassigned] = {}
        self.quiet = 0
        self.breaks: list[list[State]] = []
        self.continues: list[list[State]] = []
        self.func = func
        self.no_return = NO_RETURN | no_return
        # For an `if` condition seen before, the names only its true branch assigned and
        # the names only its false branch assigned.
        self.decided: dict[str, tuple[frozenset[str], frozenset[str]]] = {}

    # Expressions -------------------------------------------------------------------------

    def read(self, expr: ast.AST | None, state: State) -> State:
        """Check every name the expression reads now, and return the state after its own
        bindings (a walrus)."""
        if expr is None or state is None:
            return state
        stack = [expr]
        order: list[ast.AST] = []
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.Lambda, *SCOPES)):
                continue
            order.append(node)
            if isinstance(node, COMPREHENSIONS):
                inner = {
                    n
                    for comp in ast.walk(node)
                    if isinstance(comp, COMPREHENSIONS)
                    for gen in comp.generators
                    for n in _target_names(gen.target)
                }
                children = [g.iter for g in node.generators[:1]]
                # A walrus inside binds in the function, so later parts can read it.
                walrus = {n.target.id for n in ast.walk(node) if isinstance(n, ast.NamedExpr)}
                inner |= walrus
                state = state | walrus
                rest = [
                    n
                    for n in ast.walk(node)
                    if isinstance(n, ast.Name)
                    and isinstance(n.ctx, ast.Load)
                    and n.id not in inner
                    and not any(n is g.iter for g in node.generators[:1])
                ]
                stack.extend(children)
                order.extend(rest)
                continue
            stack.extend(reversed(list(ast.iter_child_nodes(node))))
        for node in order:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                self.use(node, state, "is read")
            elif isinstance(node, ast.NamedExpr):
                state = state | {node.target.id}
        return state

    def use(self, name: ast.Name, state: State, how: str) -> None:
        if (
            self.quiet
            or state is None
            or name.id not in self.locals
            or name.id in state
            or name.id in self.loop_targets
        ):
            return
        # One finding per name: the first read that can see it unassigned.
        if name.id not in self.found:
            self.found[name.id] = Unassigned(
                name,
                f"'{name.id}' {how} before it is assigned on every path to this line.",
            )

    # Statements --------------------------------------------------------------------------

    def block(self, body: list[ast.stmt], state: State) -> State:
        for stmt in body:
            state = self.stmt(stmt, state)
        return state

    def stmt(self, stmt: ast.stmt, state: State) -> State:
        if state is None:
            return None
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for d in stmt.decorator_list:
                state = self.read(d, state)
            if not isinstance(stmt, ast.ClassDef):
                for d in (*stmt.args.defaults, *[k for k in stmt.args.kw_defaults if k]):
                    state = self.read(d, state)
            return state | {stmt.name}
        if isinstance(stmt, ast.Assign):
            state = self.read(stmt.value, state)
            for t in stmt.targets:
                state = self.store(t, state)
            return state
        if isinstance(stmt, ast.AnnAssign):
            if stmt.value is None:
                return state
            return self.store(stmt.target, self.read(stmt.value, state))
        if isinstance(stmt, ast.AugAssign):
            state = self.read(stmt.value, state)
            if isinstance(stmt.target, ast.Name):
                self.use(stmt.target, state, "is updated with an augmented assignment")
                return state | {stmt.target.id}
            return self.read(stmt.target, state)
        if isinstance(stmt, (ast.Return, ast.Expr)):
            state = self.read(stmt.value, state)
            if isinstance(stmt, ast.Return):
                return None
            call = stmt.value
            if isinstance(call, ast.Call) and self.never_returns(call):
                return None
            return state
        if isinstance(stmt, ast.Raise):
            self.read(stmt.exc, state)
            self.read(stmt.cause, state)
            return None
        if isinstance(stmt, (ast.Break, ast.Continue)):
            if self.breaks:
                stack = self.breaks if isinstance(stmt, ast.Break) else self.continues
                stack[-1].append(state)
            return None
        if isinstance(stmt, ast.Delete):
            for t in stmt.targets:
                if isinstance(t, ast.Name):
                    self.use(t, state, "is deleted")
                    state = state - {t.id}
                else:
                    state = self.read(t, state)
            return state
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            return state | {(a.asname or a.name).split(".")[0] for a in stmt.names}
        if isinstance(stmt, ast.If):
            return self.if_(stmt, state)
        if isinstance(stmt, (ast.While, ast.For, ast.AsyncFor)):
            return self.loop(stmt, state)
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                state = self.read(item.context_expr, state)
                if item.optional_vars is not None:
                    state = self.store(item.optional_vars, state)
            return self.block(stmt.body, state)
        if isinstance(stmt, (ast.Try, ast.TryStar)):
            return self.try_(stmt, state)
        if isinstance(stmt, ast.Match):
            return self.match(stmt, state)
        if isinstance(stmt, ast.Assert):
            self.read(stmt.test, state)
            fails = isinstance(stmt.test, ast.Constant) and not stmt.test.value
            return None if fails else state
        for child in ast.iter_child_nodes(stmt):  # Pass, Global, Nonlocal and the rest
            if isinstance(child, ast.expr):
                state = self.read(child, state)
        return state

    def store(self, target: ast.AST, state: State) -> State:
        if state is None:
            return None
        if isinstance(target, (ast.Attribute, ast.Subscript)):
            return self.read(target, state)
        if isinstance(target, ast.Starred):
            return self.store(target.value, state)
        if isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                state = self.store(elt, state)
            return state
        return state | set(_target_names(target))

    def loop(self, stmt: ast.While | ast.For | ast.AsyncFor, state: State) -> State:
        once = False
        if isinstance(stmt, ast.While):
            state = self.read(stmt.test, state)
            body_in = state
            forever = _always_true(stmt.test)
        else:
            state = self.read(stmt.iter, state)
            self.loop_targets |= set(_target_names(stmt.target))
            body_in = self.store(stmt.target, state)
            forever = False
            once = _runs_once(stmt.iter)
        self.breaks.append([])
        self.continues.append([])
        body_out = self.block(stmt.body, body_in)
        breaks = self.breaks.pop()
        continues = self.continues.pop()
        if forever:
            normal = None  # while True ends only by break
        elif once:
            # The body runs at least once, so the loop ends after a full pass or a continue.
            normal = self.block(stmt.orelse, _join(body_out, *continues))
        else:
            normal = self.block(stmt.orelse, state)  # the body may never run
        return _join(normal, *breaks)

    def try_(self, stmt: ast.Try | ast.TryStar, state: State) -> State:
        body_out = self.block(stmt.body, state)
        # An exception can come from any point of the body, so a handler starts with only
        # what was assigned before the try.
        handler_outs = []
        for handler in stmt.handlers:
            hstate = self.read(handler.type, state)
            if handler.name and hstate is not None:
                hstate = hstate | {handler.name}
            out = self.block(handler.body, hstate)
            if handler.name and out is not None:
                out = out - {handler.name}
            handler_outs.append(out)
        else_out = self.block(stmt.orelse, body_out)
        normal = _join(else_out, *handler_outs)
        if not stmt.finalbody:
            return normal
        # finally can also run after an exception anywhere in the try: check it against the
        # names assigned before the try, then carry on along the normal path.
        self.block(stmt.finalbody, state)
        self.quiet += 1
        try:
            return self.block(stmt.finalbody, normal)
        finally:
            self.quiet -= 1

    def never_returns(self, call: ast.Call) -> bool:
        name = _dotted(call.func)
        if name in self.no_return:
            return True
        return isinstance(call.func, ast.Attribute) and call.func.attr in NO_RETURN_METHODS

    def if_(self, stmt: ast.If, state: State) -> State:
        state = self.read(stmt.test, state)
        key = ast.dump(stmt.test)
        when_true, when_false = self.decided.get(key, (frozenset(), frozenset()))
        assert state is not None
        body_out = self.block(stmt.body, state | when_true)
        else_out = self.block(stmt.orelse, state | when_false)
        if key not in self.decided and body_out is not None and else_out is not None:
            self.decided[key] = (body_out - else_out, else_out - body_out)
        return _join(body_out, else_out)

    def match(self, stmt: ast.Match, state: State) -> State:
        state = self.read(stmt.subject, state)
        outs = []
        for case in stmt.cases:
            cstate = state | set(_pattern_names(case.pattern)) if state is not None else None
            cstate = self.read(case.guard, cstate)
            outs.append(self.block(case.body, cstate))
        if not any(_irrefutable(c) for c in stmt.cases) and not _enum_cases(stmt.cases):
            outs.append(state)  # no case matched
        return _join(*outs)


def check_function(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    no_return: frozenset[str] = frozenset(),
) -> list[Unassigned]:
    """The first read of each local name of func that some path reaches before the name is
    assigned. no_return names functions of the same file that never return."""
    checker = _Checker(func, no_return)
    checker.block(func.body, frozenset(checker.params))
    return sorted(checker.found.values(), key=lambda u: (u.node.lineno, u.node.col_offset))
