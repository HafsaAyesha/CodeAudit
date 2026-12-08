"""ML Defect Classifier (FR14) and the offline pipeline's dataset and metric steps (FR19).

The classifier tests use a fake predictor, so they need neither PyTorch nor a model. The last
test runs the real GraphCodeBERT forward pass on a tiny random model when PyTorch is installed
(``uv sync --extra ml``) and is skipped otherwise.
"""

import json
import shutil
from pathlib import Path

import pytest

from app.business.entities.evaluation import NO_DEFECT, Sample
from app.business.rules.registry import availability, get_analyser
from app.business.services.analysis.aggregator import normalise
from app.business.services.analysis.analysers import ml as ml_analyser
from app.business.services.analysis.ml_model import ManifestError, parse_manifest
from app.business.services.analysis.ml_preprocess import (
    PREPROCESSING_VERSION,
    encode,
    extract_functions,
    prepare,
)
from app.business.services.evaluation.dataset import build, cohen_kappa, deduplicate, split_by_task
from app.business.services.evaluation.metrics import calibrate_threshold, decide, report
from app.core.config import get_settings
from app.persistence.filesystem.datasets import read_labels
from tests.unit.test_analysers import context

LABELS = read_labels()
KEYS = [item["rule_id"] or NO_DEFECT for item in LABELS]

CODE = '''def total(items, limit=10):
    """Sum the items up to a limit."""
    s = 0  # running sum
    for i in range(len(items)):
        if i > limit:
            break
        s += items[i]
    return s
'''


def manifest_data(**overrides) -> dict:
    return {
        "format_version": 1,
        "model_version": "test-1",
        "preprocessing_version": PREPROCESSING_VERSION,
        "threshold": 0.6,
        "labels": LABELS,
        "max_length": 128,
        "max_dataflow": 32,
        **overrides,
    }


class FakeTokenizer:
    cls_token_id, pad_token_id, sep_token_id, unk_token_id = 0, 1, 2, 3

    def tokenize(self, text: str) -> list[str]:
        # Like RoBERTa's BPE: "@ word" gives ["@", ...subwords]; long words split in two.
        out = []
        for w in text.split():
            out.extend([w[:4], w[4:]] if len(w) > 4 else [w])
        return out

    def convert_tokens_to_ids(self, tokens: list[str]) -> list[int]:
        return [4 + sum(map(ord, t)) % 90 for t in tokens]


# ----------------------------------------------------------------------------- preprocessing


def test_prepare_drops_comments_and_docstring_and_builds_data_flow():
    p = prepare(CODE, "Sum the items up to a limit.")
    assert p.doc_tokens == ["Sum", "the", "items", "up", "to", "a", "limit."]
    assert "# running sum" not in p.code_tokens
    assert not any("Sum the items" in t for t in p.code_tokens)
    edges = {(e.name, p.code_tokens[e.token], e.relation, e.token): e.sources for e in p.dataflow}
    tok = p.code_tokens.index
    # Arguments are definitions; `i` is computed from the loop's iterable; uses come from defs.
    assert ("items", "items", "", tok("items")) in edges
    i_def = tok("i")
    assert edges[("i", "i", "computedFrom", i_def)]
    s_ret = len(p.code_tokens) - 1
    assert p.code_tokens[s_ret] == "s"
    sources = edges[("s", "s", "comesFrom", s_ret)]
    # `return s` can see both `s = 0` (loop not run) and `s += ...`.
    assert len(sources) == 2


def test_extract_functions_names_methods_and_skips_huge_functions():
    source = (
        "class A:\n    @staticmethod\n    def f():\n        '''Doc.'''\n        return 1\n"
        "async def g():\n    def inner():\n        pass\n"
        "def big():\n" + "    x = 1\n" * 500
    )
    found = {f.qualname: f for f in extract_functions(source, "m.py")}
    assert set(found) == {"A.f", "g"}  # nested `inner` stays part of g; big is skipped
    assert found["A.f"].docstring == "Doc."
    assert found["A.f"].code.startswith("@staticmethod")
    assert extract_functions("def broken(:\n", "x.py") == []


def test_encode_layout_positions_and_graph_attention():
    p = prepare(CODE, "Sum the items.")
    e = encode(p, FakeTokenizer(), max_length=96, max_dataflow=16, max_doc=4)
    assert len(e.input_ids) == len(e.position_ids) == len(e.attention) == 96
    assert e.input_ids[0] == 0
    nodes = [i for i, pos in enumerate(e.position_ids) if pos == 0]
    pads = [i for i, pos in enumerate(e.position_ids) if pos == 1]
    assert nodes and all(e.input_ids[i] == 3 for i in nodes)
    assert all(e.input_ids[i] == 1 for i in pads)
    assert not any(e.attention[pads[0]])  # padding attends nothing
    node = nodes[0]
    attended_text = [j for j in range(nodes[0]) if e.attention[node][j]]
    assert 0 in attended_text and len(attended_text) >= 2  # [CLS] and its code token(s)


def test_encode_shortens_long_inputs_to_max_length():
    long_code = "def f(a):\n" + "".join(f"    v{i} = a + {i}\n" for i in range(200))
    e = encode(prepare(long_code), FakeTokenizer(), max_length=64, max_dataflow=8)
    assert len(e.input_ids) == 64
    assert 1 not in e.position_ids or e.position_ids.count(0) <= 8
    assert sum(pos == 0 for pos in e.position_ids) <= 8


# ----------------------------------------------------------------------------- manifest


def test_manifest_is_validated():
    m = parse_manifest(manifest_data())
    assert m.threshold == 0.6 and m.labels[0].is_defect is False
    assert m.labels[1].rule_id == "CA-ML-001" and m.labels[1].severity == "HIGH"
    bad = [
        (manifest_data(preprocessing_version="old-0"), "preprocessing"),
        (manifest_data(threshold=1.5), "threshold"),
        (manifest_data(labels=[*LABELS, {"rule_id": "CA-SEC-001"}]), "unknown ML rule"),
        (manifest_data(labels=[*LABELS, {"rule_id": None}]), "exactly one no-defect"),
        (manifest_data(format_version=9), "unsupported format"),
        (manifest_data(max_length=1024), "512"),
    ]
    for data, message in bad:
        with pytest.raises(ManifestError, match=message):
            parse_manifest(data)


# ----------------------------------------------------------------------------- analyser


@pytest.fixture
def model_dir(tmp_path, monkeypatch):
    d = tmp_path / "export"
    d.mkdir()
    (d / "manifest.json").write_text(json.dumps(manifest_data()))
    monkeypatch.setattr(get_settings(), "ml_model_dir", str(d))
    monkeypatch.setattr(ml_analyser, "runtime_installed", lambda: True)
    return d


def test_classifier_is_off_without_a_model(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "ml_model_dir", "")
    assert availability()["ML"] == (False, ml_analyser.NOT_INSTALLED)
    monkeypatch.setattr(get_settings(), "ml_model_dir", str(tmp_path))
    assert availability()["ML"] == (False, ml_analyser.NOT_INSTALLED)
    assert ml_analyser.current_threshold() == 0.72


def test_classifier_refuses_mismatched_export_or_missing_runtime(model_dir, monkeypatch):
    (model_dir / "manifest.json").write_text(json.dumps(manifest_data(preprocessing_version="x")))
    ok, reason = availability()["ML"]
    assert not ok and "preprocessing" in reason
    (model_dir / "manifest.json").write_text(json.dumps(manifest_data()))
    monkeypatch.setattr(ml_analyser, "runtime_installed", lambda: False)
    assert availability()["ML"] == (False, ml_analyser.NO_RUNTIME)
    monkeypatch.setattr(ml_analyser, "runtime_installed", lambda: True)
    assert availability()["ML"] == (True, None)
    assert ml_analyser.current_threshold() == 0.6


class FakePredictor:
    """Scores functions by name: bad_* is a boundary error (0.9), weak_* a low-confidence
    condition error (0.5), state_* an incorrect state update (0.8), the rest no defect."""

    def __init__(self, manifest):
        self.manifest = manifest
        self.seen = []

    def predict(self, samples):
        out = []
        for s in samples:
            name = s.code_tokens[1]
            self.seen.append(name)
            probs = [0.0] * len(KEYS)
            if name.startswith("bad_"):
                probs[KEYS.index("CA-ML-002")] = 0.9
            elif name.startswith("weak_"):
                probs[KEYS.index("CA-ML-001")] = 0.5
            elif name.startswith("state_"):
                probs[KEYS.index("CA-ML-006")] = 0.8
            else:
                probs[0] = 0.95
            rest = (1 - sum(probs)) / len(KEYS)
            out.append([p + rest for p in probs])
        return out


@pytest.fixture
def repo(tmp_path) -> Path:
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "code.py").write_text(
        "def bad_last(items):\n    return items[len(items)]\n\n"
        "def weak_check(a):\n    return a > 1\n\n"
        "def fine(a, b):\n    return a + b\n\n"
        "class Counter:\n    def state_bump(self):\n        self.n = 0\n"
    )
    return root


def test_classifier_reports_only_confident_defects(model_dir, repo, monkeypatch):
    manifest = parse_manifest(manifest_data())
    predictor = FakePredictor(manifest)
    monkeypatch.setattr(ml_analyser, "get_predictor", lambda: predictor)
    result = get_analyser("ML").run(context(repo))
    assert set(predictor.seen) == {"bad_last", "weak_check", "fine", "state_bump"}
    assert set(result.covered_files) == {"pkg/__init__.py", "pkg/code.py"}
    by_rule = {f.rule_id: f for f in result.findings}
    assert set(by_rule) == {"CA-ML-002", "CA-ML-006"}  # weak (0.5 < 0.6) and fine dropped
    f = by_rule["CA-ML-002"]
    assert (f.file_path, f.line_start, f.line_end) == ("pkg/code.py", 1, 2)
    assert f.message.startswith("Boundary error predicted in bad_last (")
    assert f.confidence == pytest.approx(0.9, abs=0.02)
    assert (
        f.evidence["function"] == "bad_last"
        and "items[len(items)]" in f.evidence["snippet"]["code"]
    )
    assert f.evidence["top_predictions"][0]["category"] == "Boundary error"
    assert by_rule["CA-ML-006"].evidence["function"] == "Counter.state_bump"

    # The label map's severity is the default; a project override still wins (FR14.4).
    rows = {n.rule_id: n for n in normalise({"ML": result.findings}, {})}
    assert rows["CA-ML-002"].severity == "HIGH" and rows["CA-ML-006"].severity == "MEDIUM"
    overridden = normalise({"ML": result.findings}, {"CA-ML-006": {"severity_override": "LOW"}})
    assert {n.rule_id: n.severity for n in overridden}["CA-ML-006"] == "LOW"

    # A disabled category is not reported.
    ctx = context(repo, rule_settings={"CA-ML-002": {"enabled": False}})
    assert {f.rule_id for f in get_analyser("ML").run(ctx).findings} == {"CA-ML-006"}


def test_rule_catalogue_shows_the_models_threshold(user_client, model_dir):
    assert user_client.get("/api/analysis/rules").json()["ml_confidence_threshold"] == 0.6


# ----------------------------------------------------------------------------- pipeline


def sample(i, task, code, label=NO_DEFECT, **kw) -> Sample:
    return Sample(id=f"s{i}", task_id=task, code=code, label=label, **kw)


def test_dataset_removes_duplicates_and_splits_by_task():
    base = "def add(a, b):\n    total = a + b\n    result = total * 2\n    return result\n"
    samples = [
        sample(1, "t1", base),
        sample(2, "t2", base.replace("    ", "  ") + "# comment\n"),  # same tokens
        sample(3, "t3", base.replace("* 2", "* 3")),  # near duplicate? one token differs
        sample(4, "t4", "def other(x):\n    return [y for y in x if y]\n", "CA-ML-003"),
        sample(5, "t5", "def z():\n    pass\n", "CA-SEC-001"),  # not in the label map
    ]
    kept, stats = deduplicate(samples[:4], threshold=0.5)
    assert [s.id for s in kept] == ["s1", "s4"]
    assert stats == {"exact_duplicates": 1, "near_duplicates": 1}

    many = [sample(i, f"task{i // 3}", f"def f{i}():\n    return {i}\n") for i in range(300)]
    splits = split_by_task(many)
    tasks = {name: {s.task_id for s in items} for name, items in splits.items()}
    assert not tasks["train"] & tasks["validation"]
    assert not tasks["train"] & tasks["test"]
    assert not tasks["validation"] & tasks["test"]
    assert len(splits["train"]) > len(splits["test"]) > 0

    _, rep = build(samples, LABELS)
    assert rep["outside_label_map"] == 1


def test_annotator_agreement_and_unconfirmed_labels():
    assert cohen_kappa(["a", "b", "a"], ["a", "b", "a"]) == 1.0
    assert cohen_kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == 0.0
    s = [
        sample(1, "t1", "def a():\n    return 1\n", "CA-ML-001",
               annotations={"x": "CA-ML-001", "y": "CA-ML-001"}),
        sample(2, "t2", "def b():\n    return [2, 3]\n", "CA-ML-002",
               annotations={"x": NO_DEFECT, "y": NO_DEFECT}),
    ]  # fmt: skip
    _, rep = build(s, LABELS)
    assert rep["label_not_confirmed_by_annotators"] == 1
    assert rep["agreement"]["annotator_pairs"] == 1


def test_metrics_and_threshold_calibration():
    keys = [NO_DEFECT, "A", "B"]
    gold = ["A", "A", "B", NO_DEFECT, NO_DEFECT]
    pred = ["A", NO_DEFECT, "B", "A", NO_DEFECT]
    r = report(gold, pred, keys)
    assert r["per_category"]["A"] == {
        "support": 2, "precision": 0.5, "recall": 0.5, "f1": 0.5,
        "false_positives": 1, "false_positive_rate": 0.3333,
    }  # fmt: skip
    assert r["per_category"]["B"]["f1"] == 1.0
    assert r["macro_f1"] == 0.75

    assert decide([0.2, 0.7, 0.1], keys, 0.6) == "A"
    assert decide([0.2, 0.5, 0.3], keys, 0.6) == NO_DEFECT
    probs = [[0.1, 0.9, 0.0], [0.3, 0.7, 0.0], [0.0, 0.1, 0.9], [0.35, 0.65, 0.0], [0.9, 0.1, 0]]
    threshold, best = calibrate_threshold(probs, gold, keys)
    # 0.65 would let the no-defect sample through as A; the best threshold sits above it.
    assert 0.65 < threshold <= 0.70
    assert best["macro_f1"] == 1.0 and best["macro_false_positive_rate"] == 0.0


# ----------------------------------------------------------------------------- real model


def test_graphcodebert_forward_pass_on_a_tiny_model(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    from app.business.services.analysis.ml_model import open_predictor
    from app.persistence.ml.model import forward

    pytest.importorskip("tokenizers")
    from tokenizers import ByteLevelBPETokenizer

    out = tmp_path / "export"
    out.mkdir()
    bpe = ByteLevelBPETokenizer()
    bpe.train_from_iterator(
        [CODE] * 20, vocab_size=300, special_tokens=["<s>", "<pad>", "</s>", "<unk>", "<mask>"]
    )
    bpe.save_model(str(out))
    tok = transformers.RobertaTokenizerFast(
        vocab_file=str(out / "vocab.json"), merges_file=str(out / "merges.txt")
    )
    tok.save_pretrained(out)
    cfg = transformers.RobertaConfig(
        vocab_size=len(tok), hidden_size=32, num_hidden_layers=2, num_attention_heads=2,
        intermediate_size=64, max_position_embeddings=514, pad_token_id=1, num_labels=len(KEYS),
    )  # fmt: skip
    model = transformers.RobertaForSequenceClassification(cfg)
    model.save_pretrained(out)
    (out / "manifest.json").write_text(json.dumps(manifest_data()))

    predictor = open_predictor(str(out))
    sample_ = prepare(CODE, "Sum.")
    [probs] = predictor.predict([sample_])
    assert len(probs) == len(KEYS) and sum(probs) == pytest.approx(1.0, abs=1e-4)

    # Padding must not change the result, and the graph mask must be used.
    enc = predictor.encode(sample_)
    hidden = {}
    hook = predictor.classifier.model.classifier.register_forward_hook(
        lambda m, i, o: hidden.__setitem__("x", i[0][:, 0].clone())
    )
    with torch.inference_mode():
        forward(predictor.classifier.model, [enc])
        a = hidden["x"]
        enc.input_ids[-1] = enc.input_ids[1]  # a real token where padding was
        forward(predictor.classifier.model, [enc])
        b = hidden["x"]
        enc.attention = [[True] * len(enc.attention)] * len(enc.attention)
        forward(predictor.classifier.model, [enc])
        c = hidden["x"]
    hook.remove()
    assert torch.allclose(a, b, atol=1e-5)
    assert not torch.allclose(a, c, atol=1e-5)
    shutil.rmtree(out)
