"""Shared helpers for the analyser tests: run analysers on a small repository.

Moved unchanged from tests/unit/test_analysers.py so test modules no longer import helpers
from another test module. ``sample`` and ``static`` are fixtures: import them into a test
module to use them. The repository is tests/fixtures/sample_repo.
"""

import shutil
from pathlib import Path

import pytest

from app.business.rules.catalogue import DEFAULT_THRESHOLDS
from app.business.rules.registry import get_analyser
from app.business.services.analysis.base import AnalysisContext
from app.business.services.analysis.index import build_index

SAMPLE = Path(__file__).parents[1] / "fixtures" / "sample_repo"
LAYERS = {
    "layers": [{"name": "API", "paths": ["app/api"]}, {"name": "DB", "paths": ["app/db"]}],
    "allowed": [["API", "DB"]],
}


def context(root: Path, rule_settings=None, thresholds=None, architecture=None, targets=None):
    files = sorted(str(p.relative_to(root)) for p in root.rglob("*.py"))
    index = build_index(root, files)
    return AnalysisContext(
        root=root,
        index=index,
        target_files=tuple(targets or files),
        rule_settings=rule_settings or {},
        thresholds={**DEFAULT_THRESHOLDS, **(thresholds or {})},
        architecture=architecture if architecture is not None else LAYERS,
    )


def found(analyser: str, ctx: AnalysisContext) -> dict[tuple[str, str, int | None], object]:
    result = get_analyser(analyser).run(ctx)
    assert set(result.covered_files) == set(ctx.target_files)
    return {(f.rule_id, f.file_path, f.line_start): f for f in result.findings}


@pytest.fixture(scope="module")
def sample(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("repo")
    shutil.copytree(SAMPLE, root, dirs_exist_ok=True)
    return root


@pytest.fixture(scope="module")
def static(sample):
    return found("STATIC", context(sample))


# What each tool prints when it finds nothing, for tests that replace the tools. Bandit,
# detect-secrets and Pylint always print a JSON document; mypy prints nothing.
CLEAN_TOOL_OUTPUT = {
    "bandit": '{"errors": [], "results": []}',
    "detect_secrets": '{"results": {}}',
    "pylint": "[]",
    "mypy": "",
}


def write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root
