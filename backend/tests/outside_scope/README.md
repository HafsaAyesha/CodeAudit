# Tests outside the 30% integration scope

These tests cover modules that are not part of the current four-module integration (M1, M5, M6,
M8): M2 Project Configuration, M3 Dashboard, M4 LLM-assisted fixes, M7 Scan Orchestrator, M9 ML
classifier, M11 Architecture, M12 SE Standards, M13 Results and Reports, plus platform checks
(health, settings, committed credentials). They were moved here unchanged, keep their original
unit/integration split, and still run with `uv run pytest` and in CI. Several in-scope tests
import fixtures from `integration/test_scans.py`, `integration/test_diff_scans.py`,
`integration/test_ai_fixes.py` and `integration/test_validation.py`, so do not remove them.

See `docs/testing/README.md` for the full map.
