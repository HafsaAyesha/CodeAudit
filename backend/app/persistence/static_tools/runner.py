"""Running third-party analysis tools on a snapshot safely.

Tools run as separate processes with a minimal environment (no database URL, keys or other
secrets), a time limit, and explicit empty configuration files so that configuration shipped
inside the analysed repository can never load plugins or run code.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL_TIMEOUT_SECONDS = 15 * 60


class ToolError(RuntimeError):
    pass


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
) -> str:
    """Run `python -I -m module args` in cwd and return stdout."""
    with tempfile.TemporaryDirectory(prefix="codeaudit-tool-") as home:
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-m", module, *args],
                cwd=cwd,
                env=_env(home),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ToolError(f"{module} timed out") from exc
    if proc.returncode not in ok_codes:
        detail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["no output"]
        raise ToolError(f"{module} exited with code {proc.returncode}: {detail[0][:200]}")
    return proc.stdout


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
