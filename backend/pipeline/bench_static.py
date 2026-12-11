"""PER-5 benchmark: a 300-file repository through the analysers, timed (SRS PER-5).

    taskset -c 0,1 uv run python -m pipeline.bench_static --out results/per5.json

PER-5 asks for a 300-file repository, all four analysers, within 10 minutes on the OE-6
worker (2 vCPUs, 4 GB). The repository is generated: 10 packages of 30 modules, each about
150 lines of ordinary code with some of the defects Module 8 looks for, and imports between
modules. Run it pinned to two CPUs (taskset) to match the worker. The ML analyser runs only
when its model is installed; otherwise the result says it was skipped.

For the PER-5 acceptance run on the OE-6 worker itself, add --acceptance. The result then
records the worker's CPU count and memory limit, the Python and tool versions and any analyser
failure, sets "per5_met", lists every way the run differs from PER-5 under "deviations", and
the command exits with status 1 unless PER-5 is met:

    uv run python -m pipeline.bench_static --acceptance --out results/per5_oe6.json
"""

import argparse
import json
import os
import platform
import resource

from app.business.rules.registry import get_analyser
from app.business.services.evaluation.static_eval import benchmark, save_result, versions

PACKAGES = 10
MODULES = 30
ALL_ANALYSERS = ("STATIC", "ML", "ARCHITECTURE", "SE_STANDARDS")
LIMIT_SECONDS = 600
OE6_CPUS = 2
OE6_MEMORY_MB = 4096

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
]


def module_source(p: int, m: int) -> str:
    lines = [f'"""Generated module {m} of package {p}."""', "", "import os", "import json"]
    if m:
        lines.append(f"from pkg{p}.mod{m - 1} import f{m - 1}_0")
    body = "\n".join(lines) + "\n"
    for i in range(10):
        template = DEFECTS[(p + m + i) % len(DEFECTS)] if i == 3 else CLEAN
        body += template.format(name=f"f{m}_{i}")
    return body


def repository() -> dict[str, str]:
    files = {}
    for p in range(PACKAGES):
        files[f"pkg{p}/__init__.py"] = ""
        for m in range(MODULES - 1):
            files[f"pkg{p}/mod{m}.py"] = module_source(p, m)
    return files


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", help="write the result as JSON here")
    parser.add_argument(
        "--acceptance",
        action="store_true",
        help="PER-5 acceptance run: record the environment and exit 1 unless PER-5 is met",
    )
    args = parser.parse_args(argv)
    analysers, skipped = [], {}
    for name in ALL_ANALYSERS:
        analyser = get_analyser(name)
        ok, why = analyser.available() if analyser else (False, "not installed")
        if ok:
            analysers.append(analyser)
        else:
            skipped[name] = why
    result = benchmark(repository(), analysers)
    result["skipped"] = skipped
    result["machine"] = {
        "cpus_available": len(os.sched_getaffinity(0)),
        "python": platform.python_version(),
        "platform": platform.platform(),
    }
    result["peak_memory_mb"] = {
        "benchmark_process": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
        "largest_tool_process": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024,
    }
    result["per5_limit_seconds"] = LIMIT_SECONDS
    if args.acceptance:
        result["machine"]["memory_limit_mb"] = memory_limit_mb()
        result["versions"] = versions({})["tools"]
        result["deviations"] = deviations(result)
        result["per5_met"] = not result["deviations"]
    if args.out:
        save_result(args.out, result)
    print(json.dumps(result, indent=2))
    if args.acceptance and not result["per5_met"]:
        raise SystemExit(1)


def memory_limit_mb() -> int | None:
    """The cgroup memory limit of this process (the worker's RAM cap), or None if unlimited."""
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            with open(path) as fh:
                raw = fh.read().strip()
        except OSError:
            continue
        if raw.isdigit() and int(raw) < 1 << 60:
            return int(raw) // (1024 * 1024)
        return None
    return None


def deviations(result: dict) -> list[str]:
    """Every way this run falls short of PER-5 or differs from the OE-6 worker."""
    found = [f"{name} skipped: {why}" for name, why in result["skipped"].items()]
    found += [f"{name} failed: {why}" for name, why in result["failures"].items()]
    if result["files"] != 300:
        found.append(f"{result['files']} files instead of 300")
    if result["total_seconds"] > LIMIT_SECONDS:
        found.append(f"took {result['total_seconds']} s, over {LIMIT_SECONDS} s")
    machine = result["machine"]
    if machine["cpus_available"] != OE6_CPUS:
        found.append(f"{machine['cpus_available']} CPUs instead of {OE6_CPUS}")
    if machine.get("memory_limit_mb") != OE6_MEMORY_MB:
        found.append(f"memory limit {machine.get('memory_limit_mb')} MB, not {OE6_MEMORY_MB} MB")
    if not machine["python"].startswith("3.12"):
        found.append(f"Python {machine['python']}, not 3.12")
    return found


if __name__ == "__main__":
    main()
