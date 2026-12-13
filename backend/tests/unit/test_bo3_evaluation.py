"""Phase 12: the BO-3 evaluation, its datasets and the frozen final run."""

import json
from pathlib import Path

import pytest

from app.business.services.evaluation import static_eval as ev
from pipeline import eval_static

DATA = Path(eval_static.__file__).parent / "data" / "static_eval"
PROV = {"author": "test", "written": "2026-12-13"}


def case(code, expect=(), lookalike_for=None, **extra):
    out = {"code": code, "expect": list(expect), "provenance": PROV, **extra}
    if lookalike_for is not None:
        out["lookalike_for"] = list(lookalike_for)
    return out


# Scoring ------------------------------------------------------------------------------------


def test_lookalikes_come_from_the_case_or_the_older_file_names():
    assert ev.lookalike_rules("x_n01.py", case("x = 1\n", lookalike_for=["CA-SEC-001"])) == {
        "CA-SEC-001"
    }
    assert ev.lookalike_rules("sec001_good_const.py", case("x = 1\n")) == {"CA-SEC-001"}
    assert ev.lookalike_rules("support.py", case("x = 1\n", lookalike_for=[])) == set()
    assert ev.lookalike_rules("sec001_good.py", case("x = 1\n", ["CA-SEC-001"])) == set()


def test_every_count_and_rate_per_rule_and_overall():
    cases = {
        "p1.py": case("def f(x):\n    return eval(x)\n", ["CA-SEC-001"]),
        "p2.py": case("def f(x):\n    exec(x)\n", ["CA-SEC-001"]),
        "n1.py": case("def f():\n    return eval('1')\n", lookalike_for=["CA-SEC-001"]),
        "n2.py": case("import ast\n\n\ndef f(x):\n    return ast.literal_eval(x)\n", [], []),
    }
    result = ev.evaluate(cases)
    sec = result["per_rule"]["CA-SEC-001"]
    assert (sec["tp"], sec["fn"], sec["fp"], sec["tn"]) == (2, 0, 0, 2)
    assert (sec["positives"], sec["negatives"], sec["lookalike_n"]) == (2, 2, 1)
    assert sec["recall"] == 1.0 and sec["fp_rate"] == 0.0 and sec["lookalike_fp_rate"] == 0.0
    other = result["per_rule"]["CA-SEC-002"]
    assert other["positives"] == 0 and other["recall"] is None and other["negatives"] == 4
    assert result["overall"]["positives"] == 2 and result["overall"]["defective_files"] == 2


def test_out_of_scope_positives_count_overall_but_not_in_scope():
    found = "def f(x):\n    return eval(x)\n"
    missed = "def f(x):\n    return x\n"  # labelled positive but nothing to find: an FN
    cases = {
        "in.py": case(found, ["CA-SEC-001"]),
        "limit.py": case(missed, ["CA-SEC-001"], out_of_scope={"CA-SEC-001": "documented limit"}),
    }
    sec = ev.evaluate(cases)["per_rule"]["CA-SEC-001"]
    assert (sec["tp"], sec["fn"], sec["recall"]) == (1, 1, 0.5)  # the miss stays in overall
    assert (sec["in_scope_tp"], sec["in_scope_fn"], sec["in_scope_recall"]) == (1, 0, 1.0)
    assert sec["out_of_scope_positives"] == [
        {"file": "limit.py", "limit": "documented limit", "found": False}
    ]


# BO-3 decision -------------------------------------------------------------------------------


def scored(per_rule):
    keys = ("tp", "fn", "fp", "tn", "lookalike_fp", "lookalike_n", "in_scope_tp", "in_scope_fn")
    for c in per_rule.values():
        c.setdefault("lookalike_fp", 0)
        c.setdefault("lookalike_n", 10)
        c.setdefault("in_scope_tp", c["tp"])
        c.setdefault("in_scope_fn", c["fn"])
        c["positives"], c["negatives"] = c["tp"] + c["fn"], c["fp"] + c["tn"]
        c["recall"] = ev._rate(c["tp"], c["positives"])
        c["fp_rate"] = ev._rate(c["fp"], c["negatives"])
        c["lookalike_fp_rate"] = ev._rate(c["lookalike_fp"], c["lookalike_n"])
    o = {k: sum(c[k] for c in per_rule.values()) for k in keys}
    o["positives"], o["negatives"] = o["tp"] + o["fn"], o["fp"] + o["tn"]
    o["recall"] = ev._rate(o["tp"], o["positives"])
    o["fp_rate"] = ev._rate(o["fp"], o["negatives"])
    return {"overall": o, "per_rule": per_rule}


def test_bo3_is_met_only_with_every_rule_on_target():
    good = scored({"A": {"tp": 9, "fn": 1, "fp": 1, "tn": 99}})
    decision = ev.bo3_decision(good)
    assert decision["status"] == "Met" and decision["failures"] == []
    assert decision["overall_recall"] == "9/10 = 90.00%"


def test_a_weak_rule_fails_bo3_even_with_a_good_average():
    result = scored(
        {
            "A": {"tp": 50, "fn": 0, "fp": 0, "tn": 100},
            "B": {"tp": 7, "fn": 3, "fp": 0, "tn": 100},
        }
    )
    decision = ev.bo3_decision(result)
    assert result["overall"]["recall"] > 0.9
    assert decision["status"] == "Not Met"
    assert decision["failures"] == [
        {"scope": "B", "metric": "recall", "calculation": "7/10 = 70.00%"}
    ]


def test_false_positive_rates_above_target_are_listed():
    result = scored(
        {"A": {"tp": 10, "fn": 0, "fp": 12, "tn": 88, "lookalike_fp": 3, "lookalike_n": 10}}
    )
    decision = ev.bo3_decision(result)
    assert {"scope": "overall", "metric": "fp_rate", "calculation": "12/100 = 12.00%"} in (
        decision["failures"]
    )
    assert {"scope": "A", "metric": "fp_rate", "calculation": "12/100 = 12.00%"} in (
        decision["failures"]
    )
    assert decision["lookalike_fp_rate_above_target"] == {"A": "3/10 = 30.00%"}


# Datasets ------------------------------------------------------------------------------------


def test_dataset_check_finds_every_kind_of_problem(monkeypatch):
    monkeypatch.setattr(ev, "STATIC_RULES", ["CA-SEC-001"])
    cases = {"a.py": case("def f(x):\n    return eval(x)\n", ["CA-SEC-001"])}
    cases["b.py"] = {"code": "x = (\n", "expect": ["CA-NOPE-1"]}
    cases["c.py"] = case("y = 2\n", lookalike_for=["CA-SEC-001"])
    others = {"development": {"z.py": case("y = 2\n")}}
    assert ev.dataset_check(cases, others, minimum=2) == [
        "b.py: unknown rules ['CA-NOPE-1']",
        "b.py: no provenance",
        "b.py: does not parse",
        "c.py: same code as a case in development",
        "CA-SEC-001: 1 positives, fewer than 2",
        "CA-SEC-001: 1 look-alike negatives, fewer than 2",
    ]


def test_heldout_v2_meets_the_dataset_requirements():
    """Counts, provenance, parsing and no shared code, checked without running STATIC."""
    splits = {name: ev.load_cases(DATA / file) for name, file in eval_static.SPLITS.items()}
    heldout = splits.pop("heldout_v2")
    assert ev.dataset_check(heldout, splits) == []
    counts = ev.dataset_counts(heldout)["per_rule"]
    assert len(counts) == 24
    assert all(c["positives"] >= 10 and c["lookalike_negatives"] >= 10 for c in counts.values())


def test_heldout_v2_matches_its_frozen_hash():
    lock = json.loads((DATA / "heldout_v2.lock.json").read_text())
    assert ev.dataset_hash(ev.load_cases(DATA / "heldout_v2.json")) == lock["sha256"]


def test_out_of_scope_marks_only_the_owner_accepted_limits():
    cases = ev.load_cases(DATA / "heldout_v2.json")
    marked = {rule for c in cases.values() for rule in c.get("out_of_scope", {})}
    assert marked == {"CA-BUG-004", "CA-BUG-008"}


# The final run -------------------------------------------------------------------------------


def test_the_final_run_refuses_a_wrong_python_a_changed_split_and_a_second_run(
    monkeypatch, tmp_path
):
    cases = ev.load_cases(DATA / "heldout_v2.json")
    monkeypatch.setattr(eval_static.platform, "python_version", lambda: "3.13.1")
    out = tmp_path / "result.json"
    out.write_text("{}")
    changed = dict(cases)
    changed["extra.py"] = case("x = 1\n")
    assert eval_static.final_problems(changed, str(out)) == [
        "Python 3.13.1, the final run needs 3.12",
        "the split's SHA-256 differs from the frozen hash",
        f"{out} exists: the final run is made once and never overwritten",
    ]
    monkeypatch.setattr(eval_static.platform, "python_version", lambda: "3.12.3")
    assert eval_static.final_problems(cases, str(tmp_path / "new.json")) == []
    assert eval_static.final_problems(cases, None) == ["--out is required"]


def test_final_is_only_for_the_fresh_split():
    with pytest.raises(SystemExit):
        eval_static.main(["--split", "development", "--final"])


def test_check_mode_never_runs_static(monkeypatch, capsys):
    monkeypatch.setattr(eval_static, "evaluate", lambda cases: pytest.fail("STATIC ran"))
    assert eval_static.main(["--split", "heldout_v2", "--check"]) == 0
    assert "no problems" in capsys.readouterr().out
