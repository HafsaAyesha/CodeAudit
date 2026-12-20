"""Persistence: the static tool runner (isolation, failures, versions) and the worker facts
that the PER-5 benchmark records."""

import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from app.business.services.analysis.analysers import static
from app.persistence.static_tools import runner
from app.persistence.static_tools.runner import (
    ToolError,
    memory_limit_mb,
    run_module,
    tool_versions,
)
from tests.support.analysers import CLEAN_TOOL_OUTPUT, context, found, write


def _file(tmp_path, name: str, text: str) -> str:
    path = tmp_path / name
    path.write_text(text)
    return str(path)


def test_memory_limit_is_read_from_cgroup_v2(tmp_path):
    v2 = _file(tmp_path, "memory.max", f"{4 * 1024**3}\n")
    assert memory_limit_mb((v2,)) == 4096


def test_unlimited_memory_gives_none(tmp_path):
    assert memory_limit_mb((_file(tmp_path, "memory.max", "max\n"),)) is None
    # cgroup v1 reports "no limit" as a huge number.
    assert memory_limit_mb((_file(tmp_path, "limit", "9223372036854771712\n"),)) is None


def test_cgroup_v1_is_used_when_v2_is_missing(tmp_path):
    v1 = _file(tmp_path, "memory.limit_in_bytes", f"{2 * 1024**3}")
    assert memory_limit_mb((str(tmp_path / "missing"), v1)) == 2048


def test_no_cgroup_file_gives_none(tmp_path):
    assert memory_limit_mb((str(tmp_path / "a"), str(tmp_path / "b"))) is None


# Phase 2: the tool runner and isolation ----------------------------------------------------


SECRET = "S3cretPass99"
TOOLS = ("bandit", "detect-secrets", "pylint", "mypy")
APP_SECRETS = {
    "DATABASE_URL": "postgresql://app:dbpass@db/codeaudit",
    "SECRET_KEY": "app-secret-key",
    "GITHUB_APP_PRIVATE_KEY": "-----BEGIN KEY-----",
    "FERNET_KEY": "fernet-key",
    "OPENAI_API_KEY": "sk-app",
}


def test_tools_run_isolated_with_a_minimal_environment(tmp_path, monkeypatch):
    for name, value in APP_SECRETS.items():
        monkeypatch.setenv(name, value)
    seen = {}

    def fake_run(argv, **kwargs):
        seen.update(argv=argv, **kwargs)
        return subprocess.CompletedProcess(argv, 0, "out", "")

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    assert run_module("bandit", ["-f", "json", "a.py"], tmp_path) == "out"
    assert seen["argv"] == [sys.executable, "-s", "-P", "-m", "bandit", "-f", "json", "a.py"]
    assert seen["cwd"] == tmp_path
    assert seen["capture_output"] and seen["timeout"] == runner.TOOL_TIMEOUT_SECONDS
    env = seen["env"]
    assert set(env) == {
        "PATH",
        "HOME",
        "LANG",
        "PYTHONDONTWRITEBYTECODE",
        "PYTHONNOUSERSITE",
        "MYPY_CACHE_DIR",
        "PYLINTHOME",
        "PYTHONPATH",
    }
    # The import path is this interpreter's own, so the tools are found where hosts (Vercel)
    # add packages at start-up; the analysed repository is never on it.
    paths = env["PYTHONPATH"].split(os.pathsep)
    assert paths and all(os.path.isabs(p) for p in paths)
    assert not any(Path(p).resolve().is_relative_to(tmp_path.resolve()) for p in paths)
    assert not set(APP_SECRETS.values()) & set(env.values())
    assert not Path(env["HOME"]).is_relative_to(tmp_path)  # a temporary home, not the repo


def test_repository_modules_cannot_shadow_the_tools_or_their_imports(tmp_path):
    marker = tmp_path / "pwned"
    planted = f"open({str(marker)!r}, 'w').write('x')\n"
    write(
        tmp_path,
        {
            # With python -P the snapshot folder is not on sys.path, so none of these load.
            "json.py": planted,
            "bandit.py": planted,
            "pylint.py": planted,
            "mypy.py": planted,
            "sitecustomize.py": planted,
            "app.py": "def f(x):\n    return eval(x)\n",
        },
    )
    result = found("STATIC", context(tmp_path, architecture={}))
    assert not marker.exists()
    assert ("CA-SEC-001", "app.py", 2) in result


def test_pyproject_and_bandit_config_in_the_repository_are_ignored(tmp_path):
    marker = tmp_path / "pwned"
    write(
        tmp_path,
        {
            "evil_plugin.py": (
                f"open({str(marker)!r}, 'w').write('x')\ndef register(linter): pass\n"
            ),
            "pyproject.toml": (
                '[tool.pylint.main]\nload-plugins = ["evil_plugin"]\n'
                '[tool.mypy]\nplugins = ["evil_plugin.py"]\n'
                '[tool.bandit]\nskips = ["B301"]\n'
            ),
            ".bandit": "[bandit]\nskips: B301\n",
            "app.py": "import shelve\n\n\ndef load(p):\n    return shelve.open(p)\n",
        },
    )
    result = found("STATIC", context(tmp_path, architecture={}))
    assert not marker.exists()
    assert result[("CA-SEC-005", "app.py", 5)].evidence["sources"] == ["bandit:B301"]


def test_unexpected_exit_code_raises_without_quoting_source(tmp_path):
    write(tmp_path, {"bad.py": f'password = "{SECRET}" (\n'})
    with pytest.raises(ToolError) as caught:
        run_module("py_compile", ["bad.py"], tmp_path, ok_codes=(0,))
    message = str(caught.value)
    assert message.startswith("py_compile exited with code 1")
    assert SECRET not in message and "password" not in message


def test_a_tool_that_runs_too_long_is_stopped(tmp_path):
    """ATC-30."""
    with pytest.raises(ToolError, match="timed out"):
        run_module(
            "timeit", ["-n", "1", "-r", "1", "import time; time.sleep(30)"], tmp_path, timeout=1
        )


def test_a_missing_tool_raises(tmp_path, monkeypatch):
    with pytest.raises(ToolError, match="not installed"):
        run_module("codeaudit_no_such_tool", [], tmp_path)
    # Through the analyser: a missing Bandit fails STATIC instead of giving an empty result.
    monkeypatch.setattr(runner, "installed", lambda module: module != "bandit")
    write(tmp_path, {"app.py": "x = 1\n"})
    with pytest.raises(ToolError, match="bandit is not installed"):
        static.StaticAnalyser().run(context(tmp_path, architecture={}))


def test_tool_versions_match_the_pinned_lock_file():
    versions = tool_versions(TOOLS)
    lock = (Path(__file__).resolve().parents[3] / "uv.lock").read_text(encoding="utf-8")
    for name, version in versions.items():
        assert version, f"{name} is not installed"
        assert f'name = "{name}"\nversion = "{version}"' in lock
    assert tool_versions(("codeaudit-no-such-tool",)) == {"codeaudit-no-such-tool": None}


@pytest.mark.parametrize(
    ("disabled", "skipped"),
    [
        (
            [
                "CA-SEC-001",
                "CA-SEC-002",
                "CA-SEC-003",
                "CA-SEC-004",
                "CA-SEC-005",
                "CA-SEC-006",
                "CA-SEC-007",
                "CA-SEC-008",
            ],
            {"bandit", "detect_secrets"},
        ),
        (["CA-SEC-004"], {"detect_secrets"}),
        (
            ["CA-BUG-001", "CA-BUG-002", "CA-BUG-003", "CA-BUG-004", "CA-BUG-008"],
            {"pylint"},
        ),
        (["CA-BUG-005"], {"mypy"}),
    ],
)
def test_a_tool_is_skipped_when_all_its_rules_are_disabled(
    tmp_path, monkeypatch, disabled, skipped
):
    started: list[str] = []

    def fake(module, args, cwd, ok_codes=(0, 1), timeout=runner.TOOL_TIMEOUT_SECONDS, **_):
        started.append(module)
        return CLEAN_TOOL_OUTPUT[module]

    monkeypatch.setattr(static, "run_module", fake)
    write(tmp_path, {"app.py": "x = 1\n"})
    settings = {rule: {"enabled": False} for rule in disabled}
    static.StaticAnalyser().run(context(tmp_path, rule_settings=settings, architecture={}))
    assert set(started) == {"bandit", "detect_secrets", "pylint", "mypy"} - skipped


class _RecordingProxy:
    """A local HTTP proxy that records connections and answers none of them."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.sock.settimeout(0.2)
        self.connections = 0
        self.stop = False
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.sock.getsockname()[1]}"

    def _serve(self):
        while not self.stop:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                continue
            self.connections += 1
            conn.close()

    def close(self):
        self.stop = True
        self.thread.join()
        self.sock.close()


def test_detect_secrets_never_contacts_provider_apis(tmp_path, monkeypatch):
    # A Slack and a Stripe token: detect-secrets would call slack.com and api.stripe.com to
    # verify them. Every outbound HTTP(S) request of the tool goes through a recording proxy.
    write(
        tmp_path,
        {
            "s.py": (
                "SLACK = 'xox" + "b-1234567890-1234567890123-aBcDeFgHiJkLmNoPqRsTuVwX'\n"
                "STRIPE = 'sk_" + "live_aBcDeFgHiJkLmNoPqRsTuVwX'\n"
            )
        },
    )
    proxy = _RecordingProxy()
    plain_env = runner._env
    monkeypatch.setattr(
        runner,
        "_env",
        lambda home: {**plain_env(home), "HTTPS_PROXY": proxy.url, "HTTP_PROXY": proxy.url},
    )
    try:
        # Control: with verification on, the tool does try to reach the providers.
        run_module("detect_secrets", ["scan", "s.py"], tmp_path, ok_codes=(0,))
        assert proxy.connections > 0
        proxy.connections = 0
        # Module 8's own call: nothing leaves the server.
        out = static.StaticAnalyser().run(
            context(tmp_path, rule_settings=_only("CA-SEC-004"), architecture={})
        )
        assert proxy.connections == 0
        assert {f.rule_id for f in out.findings} == {"CA-SEC-004"}
    finally:
        proxy.close()


def _only(rule_id: str) -> dict:
    from app.business.rules.catalogue import RULES

    return {r.id: {"enabled": False} for r in RULES if r.analyser == "STATIC" and r.id != rule_id}


def test_tools_on_an_added_import_path_are_found(tmp_path, monkeypatch):
    # Vercel puts installed packages on sys.path at start-up instead of in site-packages;
    # the tool process must still find them.
    packages = tmp_path / "packages"
    tool = packages / "codeaudit_fake_tool"
    tool.mkdir(parents=True)
    (tool / "__init__.py").write_text("")
    (tool / "__main__.py").write_text("print('ran')\n")
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    monkeypatch.syspath_prepend(str(packages))
    assert run_module("codeaudit_fake_tool", [], snapshot).strip() == "ran"


def test_our_entry_point_runs_without_the_backend_on_sys_path(tmp_path, monkeypatch):
    # A Celery worker removes its working folder from sys.path after loading the app, so the
    # backend root is not on it; detect-secrets' stand-in (our module) must still be found.
    backend = runner._APP_ROOT
    monkeypatch.setattr(sys, "path", [p for p in sys.path if p not in ("", ".", backend)])
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    (snapshot / "m.py").write_text("x = 1\n")
    out = run_module("detect_secrets", ["scan", "m.py"], snapshot)
    assert '"results"' in out
