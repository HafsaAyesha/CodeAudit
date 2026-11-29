"""Function extraction and GraphCodeBERT input preparation (FR14.2, CON-5).

The offline pipeline (``backend/pipeline``) imports this module too, so training and runtime
always prepare inputs the same way. Any change to the output of this module must bump
``PREPROCESSING_VERSION``: a model exported with another version is refused (FR14.1).

Each sample is one bounded function: its docstring and its code with comments and the
docstring removed. The code's data flow is a graph over variable occurrences, as in
GraphCodeBERT: a use "comes from" the definitions that can reach it, and an assignment target
is "computed from" the variables on its right-hand side. The original GraphCodeBERT parser
uses tree-sitter; this one uses Python's own ``ast`` and ``tokenize`` modules, which give the
same graph for Python without a native dependency. Repository code is only parsed, never run.
"""

import ast
import io
import textwrap
import tokenize
from dataclasses import dataclass, field
from typing import Protocol

PREPROCESSING_VERSION = "codeaudit-gcb-dfg-1"

MAX_FUNCTION_LINES = 400  # longer functions are skipped: they cannot fit in 512 positions anyway
_SKIP_TOKENS = {
    tokenize.COMMENT,
    tokenize.NL,
    tokenize.NEWLINE,
    tokenize.INDENT,
    tokenize.DEDENT,
    tokenize.ENCODING,
    tokenize.ENDMARKER,
}


@dataclass
class FunctionSample:
    file_path: str
    qualname: str
    lineno: int
    end_lineno: int
    code: str  # dedented source of the function, docstring included
    docstring: str


@dataclass
class DataFlowEdge:
    name: str
    token: int  # index into code_tokens
    relation: str  # "comesFrom" | "computedFrom" | "" for a definition with no source
    sources: list[int] = field(default_factory=list)  # token indices


@dataclass
class Prepared:
    doc_tokens: list[str]
    code_tokens: list[str]
    dataflow: list[DataFlowEdge]


# ----------------------------------------------------------------------------- extraction


def extract_functions(source: str, file_path: str) -> list[FunctionSample]:
    """Every function and method in a module, outermost first. Nested functions stay part of
    the function that contains them and are not separate samples."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    lines = source.splitlines()
    out: list[FunctionSample] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                start = min([d.lineno for d in child.decorator_list] + [child.lineno])
                end = child.end_lineno or child.lineno
                if end - start + 1 > MAX_FUNCTION_LINES:
                    continue
                code = textwrap.dedent("\n".join(lines[start - 1 : end]))
                out.append(
                    FunctionSample(
                        file_path=file_path,
                        qualname=f"{prefix}{child.name}",
                        lineno=child.lineno,
                        end_lineno=end,
                        code=code,
                        docstring=ast.get_docstring(child) or "",
                    )
                )

    visit(tree, "")
    return out


# ----------------------------------------------------------------------------- tokens + DFG


def prepare(code: str, docstring: str = "") -> Prepared:
    """Code tokens (comments and the docstring removed) and the data-flow graph over them."""
    tree = ast.parse(code)
    func = tree.body[0] if tree.body else None
    doc_pos = None
    if isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef) and ast.get_docstring(func):
        first = func.body[0]
        doc_pos = (first.lineno, first.col_offset)

    tokens: list[str] = []
    positions: dict[tuple[int, int], int] = {}
    for tok in tokenize.generate_tokens(io.StringIO(code).readline):
        if tok.type in _SKIP_TOKENS:
            continue
        if tok.type == tokenize.STRING and tok.start == doc_pos:
            continue
        positions[tok.start] = len(tokens)
        tokens.append(tok.string)

    flow = _DataFlow(positions)
    if func is not None:
        flow.visit(func)
    return Prepared(doc_tokens=docstring.split(), code_tokens=tokens, dataflow=flow.edges)


class _DataFlow(ast.NodeVisitor):
    """Builds the GraphCodeBERT data-flow edges in evaluation order. Each name maps to the set
    of definitions (token indices) that may reach the current point; branches are merged."""

    def __init__(self, positions: dict[tuple[int, int], int]):
        self.positions = positions
        self.defs: dict[str, set[int]] = {}
        self.edges: list[DataFlowEdge] = []
        self.depth = 0

    # -- helpers
    def _token(self, node: ast.AST) -> int | None:
        return self.positions.get((node.lineno, node.col_offset))  # type: ignore[attr-defined]

    def _uses(self, node: ast.AST | None) -> list[int]:
        """Record every variable read in an expression; return their token indices."""
        if node is None:
            return []
        out: list[int] = []
        for sub in _walk_in_order(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                idx = self._token(sub)
                if idx is None:
                    continue
                self.edges.append(
                    DataFlowEdge(sub.id, idx, "comesFrom", sorted(self.defs.get(sub.id, ())))
                )
                out.append(idx)
        return out

    def _define(self, target: ast.AST, sources: list[int], relation: str) -> None:
        for sub in _walk_in_order(target):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store | ast.Del):
                idx = self._token(sub)
                if idx is None:
                    continue
                self.edges.append(DataFlowEdge(sub.id, idx, relation if sources else "", sources))
                self.defs[sub.id] = {idx}
            elif isinstance(sub, ast.Subscript | ast.Attribute):
                self._uses(sub.value)
                if isinstance(sub, ast.Subscript):
                    self._uses(sub.slice)

    def _branch(self, *bodies: list[ast.stmt]) -> None:
        before = {k: set(v) for k, v in self.defs.items()}
        merged: dict[str, set[int]] = {}
        for body in bodies:
            self.defs = {k: set(v) for k, v in before.items()}
            for stmt in body:
                self.visit(stmt)
            for k, v in self.defs.items():
                merged.setdefault(k, set()).update(v)
        self.defs = merged

    # -- statements
    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.depth += 1
        if self.depth > 1:  # a nested function: its name is a definition
            idx = self._name_token(node)
            if idx is not None:
                self.edges.append(DataFlowEdge(node.name, idx, "", []))
                self.defs[node.name] = {idx}
        args = node.args
        for d in [*args.defaults, *[d for d in args.kw_defaults if d is not None]]:
            self._uses(d)
        for a in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
            if a is None:
                continue
            idx = self._token(a)
            if idx is not None:
                self.edges.append(DataFlowEdge(a.arg, idx, "", []))
                self.defs[a.arg] = {idx}
        for stmt in node.body:
            self.visit(stmt)
        self.depth -= 1

    visit_AsyncFunctionDef = visit_FunctionDef

    def _name_token(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> int | None:
        idx = self.positions.get((node.lineno, node.col_offset))
        if idx is None:
            return None
        return idx + (2 if isinstance(node, ast.AsyncFunctionDef) else 1)  # after "[async] def"

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for b in node.bases:
            self._uses(b)
        for stmt in node.body:
            self.visit(stmt)

    def visit_Assign(self, node: ast.Assign) -> None:
        sources = self._uses(node.value)
        for t in node.targets:
            self._define(t, sources, "computedFrom")

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        sources = self._uses(node.value)
        if node.value is not None:
            self._define(node.target, sources, "computedFrom")

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        sources = self._uses(node.value)
        if isinstance(node.target, ast.Name):
            # x += y: the new x is computed from y and from the definitions of x before it.
            sources = sorted(self.defs.get(node.target.id, ())) + sources
        self._define(node.target, sources, "computedFrom")

    def visit_For(self, node: ast.For | ast.AsyncFor) -> None:
        sources = self._uses(node.iter)
        self._define(node.target, sources, "computedFrom")
        # The body may run zero, one or several times: run it twice so uses in the body also
        # see definitions from the previous iteration, then merge with "not run".
        self._loop(node.body)
        for stmt in node.orelse:
            self.visit(stmt)

    visit_AsyncFor = visit_For

    def visit_While(self, node: ast.While) -> None:
        self._uses(node.test)
        self._loop(node.body)
        for stmt in node.orelse:
            self.visit(stmt)

    def _loop(self, body: list[ast.stmt]) -> None:
        before = {k: set(v) for k, v in self.defs.items()}
        edges_before = len(self.edges)
        for stmt in body:
            self.visit(stmt)
        # Second pass with the loop-carried definitions; keep only its edges.
        carried = {k: set(v) for k, v in self.defs.items()}
        for k, v in before.items():
            carried.setdefault(k, set()).update(v)
        self.edges = self.edges[:edges_before]
        self.defs = carried
        for stmt in body:
            self.visit(stmt)
        for k, v in before.items():
            self.defs.setdefault(k, set()).update(v)

    def visit_If(self, node: ast.If) -> None:
        self._uses(node.test)
        self._branch(node.body, node.orelse)

    def visit_Try(self, node: ast.Try) -> None:
        for stmt in node.body:
            self.visit(stmt)
        for h in node.handlers:
            if h.type is not None:
                self._uses(h.type)
        self._branch(*[h.body for h in node.handlers], node.orelse)
        for stmt in node.finalbody:
            self.visit(stmt)

    visit_TryStar = visit_Try

    def visit_With(self, node: ast.With | ast.AsyncWith) -> None:
        for item in node.items:
            sources = self._uses(item.context_expr)
            if item.optional_vars is not None:
                self._define(item.optional_vars, sources, "computedFrom")
        for stmt in node.body:
            self.visit(stmt)

    visit_AsyncWith = visit_With

    def visit_Return(self, node: ast.Return) -> None:
        self._uses(node.value)

    def visit_Expr(self, node: ast.Expr) -> None:
        self._uses(node.value)

    def generic_visit(self, node: ast.AST) -> None:
        # Any other statement (assert, raise, del, match, ...): record the reads it makes.
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.stmt):
                self.visit(child)
            elif isinstance(child, ast.expr):
                self._uses(child)


def _walk_in_order(node: ast.AST):
    """ast.walk in source order (ast.walk is breadth first)."""
    yield node
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.expr_context):
            continue
        if isinstance(child, ast.Lambda | ast.FunctionDef | ast.AsyncFunctionDef):
            continue  # a nested scope
        yield from _walk_in_order(child)


# ----------------------------------------------------------------------------- encoding


class Tokenizer(Protocol):
    """The subset of a Hugging Face RoBERTa tokenizer the encoder needs."""

    cls_token_id: int
    sep_token_id: int
    pad_token_id: int
    unk_token_id: int

    def tokenize(self, text: str) -> list[str]: ...
    def convert_tokens_to_ids(self, tokens: list[str]) -> list[int]: ...


@dataclass
class Encoded:
    input_ids: list[int]
    position_ids: list[int]
    attention: list[list[bool]]  # max_length x max_length, graph-guided (GraphCodeBERT)


def _subwords(tokenizer: Tokenizer, words: list[str]) -> list[list[str]]:
    # RoBERTa's BPE marks a leading space; "@ " + word then dropping "@" gives the in-text form.
    out = []
    for i, w in enumerate(words):
        out.append(tokenizer.tokenize(w) if i == 0 else tokenizer.tokenize("@ " + w)[1:])
    return out


def encode(
    prepared: Prepared,
    tokenizer: Tokenizer,
    max_length: int = 512,
    max_dataflow: int = 128,
    max_doc: int = 64,
) -> Encoded:
    """[CLS] doc [SEP] code [SEP] dfg-nodes, at most ``max_length`` positions in all (FR14.2).

    Code tokens get positions from 2 (RoBERTa's padding index is 1), data-flow nodes get
    position 0 and padding gets 1, which is how GraphCodeBERT tells them apart. Long inputs are
    shortened the same way as in training: the docstring to ``max_doc`` subwords, then the code
    so that up to ``max_dataflow`` data-flow nodes still fit, then the nodes to what is left.
    """
    doc = [s for w in _subwords(tokenizer, prepared.doc_tokens) for s in w][:max_doc]
    code_sub = _subwords(tokenizer, prepared.code_tokens)
    flow = [e for e in prepared.dataflow if e.token < len(code_sub)]

    budget = max_length - 3 - len(doc) - min(len(flow), max_dataflow)
    spans: list[tuple[int, int] | None] = []  # code token index -> subword span in sequence
    seq: list[str] = []
    offset = 2 + len(doc)  # [CLS] doc [SEP]
    for subs in code_sub:
        if len(seq) + len(subs) > budget:
            spans.extend([None] * (len(code_sub) - len(spans)))
            break
        spans.append((offset + len(seq), offset + len(seq) + len(subs)))
        seq.extend(subs)

    flow = [e for e in flow if spans[e.token] is not None]
    room = max_length - 3 - len(doc) - len(seq)
    flow = flow[: max(0, room)]
    node_of = {e.token: i for i, e in enumerate(flow)}

    ids = (
        [tokenizer.cls_token_id]
        + tokenizer.convert_tokens_to_ids(doc)
        + [tokenizer.sep_token_id]
        + tokenizer.convert_tokens_to_ids(seq)
        + [tokenizer.sep_token_id]
    )
    n_text = len(ids)
    ids += [tokenizer.unk_token_id] * len(flow)
    positions = list(range(2, n_text + 2)) + [0] * len(flow)
    pad = max_length - len(ids)
    ids += [tokenizer.pad_token_id] * pad
    positions += [1] * pad

    attn = [[False] * max_length for _ in range(max_length)]
    for i in range(n_text):
        row = attn[i]
        for j in range(n_text):
            row[j] = True
    for k, e in enumerate(flow):
        node = n_text + k
        attn[node][0] = attn[0][node] = True  # [CLS]
        start, end = spans[e.token]  # type: ignore[misc]
        for j in range(start, end):
            attn[node][j] = attn[j][node] = True
        attn[node][node] = True
        for src in e.sources:
            other = node_of.get(src)
            if other is not None:
                attn[node][n_text + other] = True
    return Encoded(ids, positions, attn)
