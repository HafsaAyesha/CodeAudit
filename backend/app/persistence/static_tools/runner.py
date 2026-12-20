"""Running third-party analysis tools on a snapshot safely.

Tools run as separate processes with a minimal environment (no database URL, keys or other
secrets), a time limit, and explicit empty configuration files so that configuration shipped
inside the analysed repository can never load plugins or run code.
"""

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL_TIMEOUT_SECONDS = 15 * 60

# Tools started through a module of ours instead of their own entry point. detect-secrets
# scans several files through a multiprocessing Pool, which fails where there is no /dev/shm
# (Vercel); its stand-in scans the files one after another (detect_secrets_serial.py).
ENTRY_POINTS = {"detect_secrets": "app.persistence.static_tools.detect_secrets_serial"}

# The folder that holds the `app` package, so the tool process can import ENTRY_POINTS. A
# Celery worker started from that folder doesn't keep it on sys.path once the app is loaded.
_APP_ROOT = str(Path(__file__).resolve().parents[3])


class ToolError(RuntimeError):
    def __init__(self, message: str, returncode: int | None = None):
        super().__init__(message)
        self.returncode = returncode  # the tool's exit code, when it ran and exited


def _import_path(cwd: Path) -> str:
    """This interpreter's import path, for the tool process.

    Hosts such as Vercel put installed packages on sys.path at start-up rather than in the
    interpreter's own site-packages, so a child started with `python -I` would not find the
    tools. Passing the path on keeps the tools findable; the snapshot folder is never on it."""
    root = cwd.resolve()
    keep = []
    for entry in [_APP_ROOT, *sys.path]:
        if not entry or not os.path.isabs(entry) or not os.path.exists(entry):
            continue
        if Path(entry).resolve().is_relative_to(root):
            continue
        keep.append(entry)
    return os.pathsep.join(dict.fromkeys(keep))


def _env(home: str) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": home,
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "MYPY_CACHE_DIR": os.path.join(home, ".mypy_cache"),
        "PYLINTHOME": os.path.join(home, ".pylint"),
    }


def write_config(directory: Path, name: str, text: str) -> Path:
    path = directory / name
    path.write_text(text)
    return path


def empty_config(directory: Path, name: str) -> Path:
    return write_config(directory, name, "")


def run_module(
    module: str,
    args: list[str],
    cwd: Path,
    ok_codes: tuple[int, ...] = (0, 1),
    timeout: int = TOOL_TIMEOUT_SECONDS,
    output_required_on: tuple[int, ...] = (),
) -> str:
    """Run `python -s -P -m module args` in cwd and return stdout.

    -s and -P (with the minimal environment) isolate the tool as -I would: no user site
    packages, and the working directory (the snapshot) is not put on sys.path, so files in
    the analysed repository cannot shadow the tools or their imports. Unlike -I they let
    PYTHONPATH carry this interpreter's own import path (see _import_path).

    Raises ToolError if the tool is not installed, times out or exits with a code outside
    ok_codes, or exits with a code in output_required_on but prints nothing on stdout (a
    Python crash also exits 1, so for a tool whose exit code 1 means "issues printed",
    empty output with that code is a crash, not a clean result).

    The error never quotes the tool's output, which can contain analysed source code or
    secrets; it names only the tool, the exit code and, if the tool crashed, the exception
    type."""
    if not installed(module):
        raise ToolError(f"{module} is not installed on this server")
    with tempfile.TemporaryDirectory(prefix="codeaudit-tool-") as home:
        try:
            proc = subprocess.run(
                [sys.executable, "-s", "-P", "-m", ENTRY_POINTS.get(module, module), *args],
                cwd=cwd,
                env={**_env(home), "PYTHONPATH": _import_path(cwd)},
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ToolError(f"{module} timed out") from exc
    if proc.returncode not in ok_codes:
        crashes = _ERROR_TYPE.findall(proc.stderr or "")
        kind = f" ({crashes[-1]})" if crashes else ""
        raise ToolError(f"{module} exited with code {proc.returncode}{kind}", proc.returncode)
    if proc.returncode in output_required_on and not proc.stdout.strip():
        crashes = _ERROR_TYPE.findall(proc.stderr or "")
        kind = f" ({crashes[-1]})" if crashes else ""
        raise ToolError(
            f"{module} exited with code {proc.returncode}{kind} and printed nothing",
            proc.returncode,
        )
    return proc.stdout


# The exception type on the last "SomeError:" line of a traceback, without its message.
_ERROR_TYPE = re.compile(r"^(\w*(?:Error|Exception))\b", re.MULTILINE)


def installed(module: str) -> bool:
    """Whether the tool's module can be found by this interpreter (nothing is imported)."""
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def chunks(items: list[str], size: int = 200) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def tool_versions(names: tuple[str, ...]) -> dict[str, str | None]:
    """Installed versions of the analysis tools, recorded with evaluation results."""
    from importlib import metadata

    out: dict[str, str | None] = {}
    for name in names:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = None
    return out


CGROUP_MEMORY_FILES = (
    "/sys/fs/cgroup/memory.max",  # cgroup v2
    "/sys/fs/cgroup/memory/memory.limit_in_bytes",  # cgroup v1
)


def physical_memory_mb(path: str = "/proc/meminfo") -> int | None:
    """Total RAM of the machine in MB (MemTotal), or None where it cannot be read."""
    try:
        with open(path) as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def cpu_counts() -> tuple[int, int | None]:
    """CPUs this process may run on (its affinity) and CPUs the machine has."""
    return len(os.sched_getaffinity(0)), os.cpu_count()


def cpu_quota(path: str = "/sys/fs/cgroup/cpu.max") -> float | None:
    """The cgroup v2 CPU quota of this process in CPUs ("200000 100000" is 2.0), or None when
    there is no quota or it cannot be read. A quota caps CPU time even when more CPUs are
    visible to the process."""
    try:
        with open(path) as fh:
            quota, period = fh.read().split()[:2]
    except (OSError, ValueError):
        return None
    if quota == "max" or not quota.isdigit() or not period.isdigit() or int(period) == 0:
        return None
    return round(int(quota) / int(period), 2)


def memory_limit_mb(paths: tuple[str, ...] = CGROUP_MEMORY_FILES) -> int | None:
    """The cgroup memory limit of this process (the worker's RAM cap), or None if unlimited.

    The first file that exists decides; "max" or a huge number means no limit.
    """
    for path in paths:
        try:
            with open(path) as fh:
                raw = fh.read().strip()
        except OSError:
            continue
        if raw.isdigit() and int(raw) < 1 << 60:
            return int(raw) // (1024 * 1024)
        return None
    return None
