"""PER-5 benchmark: a 300-file repository through all four analysers, timed (SRS PER-5).

    uv run python -m pipeline.bench_static --out results/per5_dev.json

PER-5: "On the scan-worker environment in OE-6, a full scan with all four analysis modules of
a repository with up to 300 Python files shall complete within 10 minutes." OE-6: the
production scan worker has at least 2 vCPUs, 4 GB RAM and 10 GB of temporary storage.

The repository is generated and the same on every run: 10 packages of 30 files (an
__init__.py and 29 modules). Each module imports the standard library, the module before it
and a package of the layer below; it holds a class with methods, ordinary clean functions and
one seeded defect of a kind Module 8 looks for. The packages are mapped to three layers, with
one import against the allowed direction and one module cycle, so ARCHITECTURE has work.

Every run records the machine (Python, tool versions, CPUs, memory, free workspace space),
the analyser configuration, each step's duration, the total and wall-clock time, peak memory,
every analyser that was skipped or failed and whether the ML model was installed and loaded.

Acceptance mode (--acceptance) checks that environment against PER-5 and OE-6 and lists every
way it differs under "deviations". "per5_status" is "Met" only when there is none; otherwise
it is "Not Met" and the command exits with status 1. The run is only acceptance evidence when
made on the OE-6 scan worker itself, from the worker image built with the ML runtime and the
model installed; name that worker with --environment:

    uv run python -m pipeline.bench_static --acceptance --environment "OE-6 worker <id>" \\
        --out results/per5_oe6.json

The command never changes what it measured: the result file is the run's complete output.
"""

import argparse
import json

from app.business.rules.registry import get_analyser
from app.business.services.evaluation.static_eval import (
    benchmark,
    environment,
    peak_memory_mb,
    save_result,
)

PACKAGES = 10
FILES_PER_PACKAGE = 30  # an __init__.py and 29 modules
REQUIRED_FILES = PACKAGES * FILES_PER_PACKAGE
ALL_ANALYSERS = ("STATIC", "ML", "ARCHITECTURE", "SE_STANDARDS")
LIMIT_SECONDS = 600  # PER-5: 10 minutes
OE6_MIN_CPUS = 2  # OE-6: at least 2 vCPUs
OE6_MIN_MEMORY_MB = 4096  # at least 4 GB RAM
OE6_MIN_TEMP_MB = 10 * 1024  # at least 10 GB of temporary storage
WORKER_LABEL = "OE-6"  # --environment must name the OE-6 worker, e.g. "OE-6 worker 1"
WORKER_PYTHON = "3.12"  # the scan worker image (backend/Dockerfile, python:3.12-slim)

# Three layers over the ten packages; a layer may import only the one below it.
LAYERS = {"api": (0, 1, 2), "service": (3, 4, 5, 6), "data": (7, 8, 9)}
ARCHITECTURE = {
    "layers": [
        {"name": name, "paths": [f"pkg{p}" for p in packages]} for name, packages in LAYERS.items()
    ],
    "allowed": [["api", "service"], ["service", "data"]],
}
LOWER = {0: 3, 1: 4, 2: 5, 3: 7, 4: 8, 5: 9, 6: 7}  # the package each package imports from
VIOLATION = (8, 0)  # pkg8 (data) imports pkg0 (api): CA-ARCH-001
CYCLE_PACKAGE = 4  # pkg4.mod0 imports pkg4.mod1, which imports mod0: a module cycle

CLASS = '''

class Store{m}:
    """Keeps the totals computed by this module."""

    def __init__(self, name, limit=10):
        self.name = name
        self.limit = limit
        self.items = []

    def add(self, value):
        if len(self.items) >= self.limit:
            raise ValueError("store is full")
        self.items.append(value)
        return len(self.items)

    def total(self):
        return sum(v for v in self.items if v is not None)
'''

CLEAN = '''

def {name}(items, limit=10):
    """Sum the first values of items that pass the filter."""
    total = 0
    seen = []
    for index, item in enumerate(items):
        if index >= limit:
            break
        if item is None:
            continue
        value = int(item) * 2
        if value % 3 == 0:
            seen.append(value)
        total += value
    return total, seen
'''

# One seeded defect per module, in turn: security, correctness and reliability patterns.
DEFECTS = [
    """

def {name}(cur, ref):
    q = f"SELECT * FROM orders WHERE ref = '{{ref}}'"
    cur.execute(q)
    return cur.fetchone()
""",
    """

def {name}(path):
    fh = open(path)
    data = fh.read()
    fh.close()
    return data
""",
    """

def {name}(x, cache={{}}):
    if x in cache:
        return cache[x]
    try:
        cache[x] = int(x)
    except:
        pass
""",
    """

def {name}(status):
    if status is "ok":
        return 1
    return 0
    print(status)
""",
    """

def {name}(expression):
    return eval(expression)
""",
    """

def {name}(command):
    import subprocess

    return subprocess.run(command, shell=True, check=False)
""",
    """

def {name}(data):
    import pickle

    return pickle.loads(data)
""",
    """

def {name}(text):
    import yaml

    return yaml.load(text)
""",
]


def module_source(p: int, m: int) -> str:
    lines = [f'"""Generated module {m} of package {p}."""', "", "import json", "import os"]
    if m:
        lines.append(f"from pkg{p}.mod{m - 1} import f{m - 1}_0")
    if p == CYCLE_PACKAGE and m == 0:
        lines.append(f"from pkg{p} import mod1")
    if p in LOWER and m == 1:
        lines.append(f"from pkg{LOWER[p]}.mod0 import f0_0 as lower")
    if (p, m) == (VIOLATION[0], 2):
        lines.append(f"from pkg{VIOLATION[1]}.mod0 import f0_0 as upper")
    body = "\n".join(lines) + "\n" + CLASS.format(m=m)
    for i in range(8):
        template = DEFECTS[(p * 29 + m) % len(DEFECTS)] if i == 3 else CLEAN
        body += template.format(name=f"f{m}_{i}")
    return body


def repository() -> dict[str, str]:
    """The benchmark repository: exactly REQUIRED_FILES Python files, the same on every run."""
    files = {}
    for p in range(PACKAGES):
        files[f"pkg{p}/__init__.py"] = f'"""Package {p}."""\n'
        for m in range(FILES_PER_PACKAGE - 1):
            files[f"pkg{p}/mod{m}.py"] = module_source(p, m)
    return files


def available_analysers() -> tuple[list, dict[str, str]]:
    """The analysers that can run here, and why each other one cannot."""
    analysers, skipped = [], {}
    for name in ALL_ANALYSERS:
        analyser = get_analyser(name)
        ok, why = analyser.available() if analyser else (False, "not installed")
        if ok:
            analysers.append(analyser)
        else:
            skipped[name] = why or "not available"
    return analysers, skipped


def analyser_status(result: dict) -> dict[str, str]:
    """For each of the four analysers: "operational", "skipped: why" or "failed: why"."""
    status = {}
    for name in ALL_ANALYSERS:
        if name in result["skipped"]:
            status[name] = f"skipped: {result['skipped'][name]}"
        elif name in result["failures"]:
            status[name] = f"failed: {result['failures'][name]}"
        elif name in result["seconds"]:
            status[name] = "operational"
        else:
            status[name] = "not run"
    return status


def run(environment_name: str | None) -> dict:
    analysers, skipped = available_analysers()
    result = benchmark(repository(), analysers, ARCHITECTURE)
    result["skipped"] = skipped
    result["analysers"] = analyser_status(result)
    result["ml_model"] = {
        "installed": "ML" not in skipped,
        "loaded": result["analysers"].get("ML") == "operational",
        "detail": skipped.get("ML") or result["failures"].get("ML"),
    }
    result["environment"] = {"declared_name": environment_name, **environment()}
    result["peak_memory_mb"] = peak_memory_mb()
    result["per5_limit_seconds"] = LIMIT_SECONDS
    return result


def deviations(result: dict) -> list[str]:
    """Every way this run falls short of PER-5 or of the OE-6 scan worker. Empty only when the
    run is on a declared worker with the required resources, all four analysers ran and the
    full scan finished within the limit."""
    found = []
    for name, status in result["analysers"].items():
        if status != "operational":
            found.append(f"{name} {status}")
    if not result["ml_model"]["installed"]:
        found.append("ML model is not installed")
    elif not result["ml_model"]["loaded"]:
        found.append("ML model did not load and run")
    if result["files"] != REQUIRED_FILES:
        found.append(f"{result['files']} files instead of {REQUIRED_FILES}")
    for key in ("elapsed_seconds", "total_seconds"):
        if result[key] > LIMIT_SECONDS:
            found.append(f"{key} {result[key]} s, over the {LIMIT_SECONDS} s limit")
    env = result["environment"]
    declared = env.get("declared_name") or ""
    if not declared.startswith(WORKER_LABEL):
        found.append(f"not declared as the {WORKER_LABEL} scan worker (--environment {declared!r})")
    cpus = env["cpus_available"]
    if env.get("cpu_quota") is not None:
        cpus = min(cpus, env["cpu_quota"])
    if cpus < OE6_MIN_CPUS:
        found.append(f"{cpus} CPUs available, OE-6 requires at least {OE6_MIN_CPUS}")
    memory = env.get("effective_memory_mb")
    if memory is None or memory < OE6_MIN_MEMORY_MB:
        found.append(f"{memory} MB memory, OE-6 requires at least {OE6_MIN_MEMORY_MB} MB")
    temp = env.get("workspace_free_mb")
    if temp is None or temp < OE6_MIN_TEMP_MB:
        found.append(f"{temp} MB free temporary storage, OE-6 requires {OE6_MIN_TEMP_MB} MB")
    if not env["python"].startswith(WORKER_PYTHON + "."):
        found.append(f"Python {env['python']}, the scan worker runs {WORKER_PYTHON}")
    missing = [n for n, v in env.get("tools", {}).items() if v is None]
    if missing:
        found.append("tools not installed: " + ", ".join(missing))
    return found


def accept(result: dict) -> dict:
    """Add the PER-5 verdict to a run. Nothing measured is changed."""
    result["mode"] = "acceptance"
    result["deviations"] = deviations(result)
    result["per5_met"] = not result["deviations"]
    result["per5_status"] = "Met" if result["per5_met"] else "Not Met"
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", help="write the complete result as JSON here")
    parser.add_argument(
        "--acceptance",
        action="store_true",
        help="PER-5 acceptance run: check the environment and exit 1 unless PER-5 is met",
    )
    parser.add_argument(
        "--environment",
        help='the scan worker this runs on, as the operator names it (e.g. "OE-6 worker 1")',
    )
    args = parser.parse_args(argv)
    result = run(args.environment)
    if args.acceptance:
        accept(result)
    else:
        result["mode"] = "development"
        result["per5_status"] = "Not assessed (development run, not acceptance evidence)"
    if args.out:
        save_result(args.out, result)
    print(json.dumps(result, indent=2))
    return 1 if args.acceptance and not result["per5_met"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
