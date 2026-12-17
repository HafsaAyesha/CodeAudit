"""Architecture Conformance module (Module 11, FR15).

Maps repository files to the configured layers by path, then checks every repository-internal
import against the allowed layer dependencies (CA-ARCH-001), looks for cycles between layers
(CA-ARCH-002) and for cycles between modules (CA-ARCH-003). With no layers configured only
module cycles are checked (E6.9).
"""

import networkx as nx

from app.business.services.analysis.base import (
    Analyser,
    AnalyserResult,
    AnalysisContext,
    RawFinding,
)

MAX_CYCLES_REPORTED = 200


def layer_of(path: str, layers: list[dict]) -> str | None:
    """The layer whose path is the longest prefix of this file's path."""
    best, best_len = None, -1
    for layer in layers:
        for prefix in layer.get("paths", []):
            prefix = prefix.strip("/")
            if (path == prefix or path.startswith(prefix + "/")) and len(prefix) > best_len:
                best, best_len = layer["name"], len(prefix)
    return best


class ArchitectureAnalyser(Analyser):
    id = "ARCHITECTURE"
    version = "1.0"

    def run(self, ctx: AnalysisContext) -> AnalyserResult:
        findings: list[RawFinding] = []
        index = ctx.index
        targets = set(ctx.target_files)
        layers = ctx.architecture.get("layers", [])
        allowed = {tuple(pair) for pair in ctx.architecture.get("allowed", [])}
        layer_by_module = {
            name: layer_of(info.path, layers) for name, info in index.modules.items()
        }
        edges = [e for e in index.import_edges() if not e[2].type_only]

        if layers and ctx.rule_enabled("CA-ARCH-001"):
            for src, dst, imp in edges:
                path = index.modules[src].path
                a, b = layer_by_module.get(src), layer_by_module.get(dst)
                if path not in targets or not a or not b or a == b or (a, b) in allowed:
                    continue
                findings.append(
                    RawFinding(
                        rule_id="CA-ARCH-001",
                        file_path=path,
                        line_start=imp.lineno,
                        line_end=imp.lineno,
                        message=f"{a} layer imports {dst} from the {b} layer, "
                        f"which {a} is not allowed to depend on.",
                        anchor=f"dep|{dst}",
                        evidence={
                            "snippet": ctx.snippet(path, imp.lineno, imp.lineno),
                            "from_layer": a,
                            "to_layer": b,
                            "imported_module": dst,
                        },
                    )
                )

        if layers and ctx.rule_enabled("CA-ARCH-002"):
            graph = nx.DiGraph()
            witness: dict[tuple[str, str], tuple[str, int]] = {}
            for src, dst, imp in edges:
                a, b = layer_by_module.get(src), layer_by_module.get(dst)
                if a and b and a != b:
                    graph.add_edge(a, b)
                    path = index.modules[src].path
                    current = witness.get((a, b))
                    if current is None or (path, imp.lineno) < current:
                        witness[(a, b)] = (path, imp.lineno)
            for component in nx.strongly_connected_components(graph):
                if len(component) < 2:
                    continue
                names = sorted(component)
                path, line = min(witness[(a, b)] for a, b in graph.subgraph(component).edges())
                findings.append(
                    RawFinding(
                        rule_id="CA-ARCH-002",
                        file_path=path,
                        line_start=line,
                        line_end=line,
                        message="Layers depend on each other in a cycle: "
                        + " ↔ ".join(names)
                        + ".",
                        anchor="layers|" + ",".join(names),
                        evidence={
                            "snippet": ctx.snippet(path, line, line),
                            "layers": names,
                            "imports": [
                                {
                                    "from": a,
                                    "to": b,
                                    "file": witness[(a, b)][0],
                                    "line": witness[(a, b)][1],
                                }
                                for a, b in sorted(graph.subgraph(component).edges())
                            ],
                        },
                    )
                )

        if ctx.rule_enabled("CA-ARCH-003"):
            reported = 0
            # M11 policy: type-only imports are not runtime dependencies, so they are not
            # layer violations or cycles. This is a view of M5's graph, not a new graph.
            runtime = nx.subgraph_view(
                index.graph, filter_edge=lambda a, b: not index.graph.edges[a, b]["type_only"]
            )
            for component in nx.strongly_connected_components(runtime):
                if len(component) < 2 or reported >= MAX_CYCLES_REPORTED:
                    continue
                members = sorted(component, key=lambda m: index.modules[m].path)
                sub = runtime.subgraph(component)
                first = members[0]
                cycle = _cycle_through(sub, first)
                path = index.modules[first].path
                nxt = cycle[1] if len(cycle) > 1 else members[1]
                line = _runtime_line(sub, first, nxt)
                findings.append(
                    RawFinding(
                        rule_id="CA-ARCH-003",
                        file_path=path,
                        line_start=line,
                        line_end=line,
                        message="Modules import each other in a cycle: "
                        + " → ".join([*cycle, cycle[0]])
                        + ".",
                        anchor="modules|" + ",".join(sorted(component)),
                        evidence={
                            "snippet": ctx.snippet(path, line, line),
                            "modules": sorted(component),
                            "cycle": cycle,
                        },
                    )
                )
                reported += 1

        # A cycle is reported in one file of the cycle; keep it only when that file is a target.
        findings = [f for f in findings if f.file_path in targets]
        return AnalyserResult(findings, list(ctx.target_files))


def _runtime_line(graph: nx.DiGraph, src: str, dst: str) -> int | None:
    """First line of a runtime import from src to dst (a type-only import on the same edge
    is not part of the cycle)."""
    if not graph.has_edge(src, dst):
        return None
    return min(i.lineno for i in graph.edges[src, dst]["imports"] if not i.type_only)


def _cycle_through(graph: nx.DiGraph, start: str) -> list[str]:
    """A shortest cycle that starts and ends at `start`, as a list of modules."""
    best: list[str] | None = None
    for succ in sorted(graph.successors(start)):
        try:
            path = nx.shortest_path(graph, succ, start)
        except nx.NetworkXNoPath:
            continue
        candidate = [start, *path[:-1]]
        if best is None or len(candidate) < len(best):
            best = candidate
    return best or [start]
