# ML Defect Classifier

CodeAudit's fourth analyser (Module 9, FR14) classifies Python functions into semantic defect
categories with a fine-tuned GraphCodeBERT model. It runs on CPU in the worker (OE-5).

**Status: built, switched off.** No trained model exists yet, so the classifier reports itself
unavailable and the Start Scan dialog shows it disabled with the reason. Everything else in
CodeAudit works without it. To switch it on, train and export a model with the offline
pipeline below, then install it.

## Categories

The label map is `backend/pipeline/labels.json`. Each defect class maps to a catalogue rule,
so findings can be filtered, ignored, fixed and re-checked like any other.

| Rule | Category | Default severity |
| --- | --- | --- |
| (none) | No defect | - |
| CA-ML-001 | Incorrect condition | HIGH |
| CA-ML-002 | Boundary error | HIGH |
| CA-ML-003 | Missing edge-case handling | MEDIUM |
| CA-ML-004 | Incorrect return value | HIGH |
| CA-ML-005 | API misuse | MEDIUM |
| CA-ML-006 | Incorrect state update | MEDIUM |

Projects can disable these rules or override their severity in Project Settings (FR17.1).

## How a scan uses it

1. Every function and method in the target files becomes one sample: its docstring and its code
   with comments and the docstring removed (`app/business/services/analysis/ml_preprocess.py`). Functions over 400 lines
   are skipped. Nested functions stay part of the function that contains them.
2. The code's data flow is computed as in GraphCodeBERT: each variable use "comes from" the
   definitions that can reach it, and each assignment target is "computed from" the variables
   on its right-hand side. Python's own `ast` and `tokenize` modules are used instead of
   tree-sitter; the graph is the same for Python and needs no native library.
3. The input is `[CLS] docstring [SEP] code [SEP] data-flow nodes`, at most 512 positions. Long
   inputs are shortened as in training: the docstring to 64 subwords, the code so that up to
   128 data-flow nodes still fit, then the nodes to what is left (FR14.2).
4. The model's attention follows the data-flow graph and a node's embedding is the mean of its
   code tokens (`app/persistence/ml/model.py`).
5. The most likely class is reported only if it is a defect and its confidence is at or above
   the threshold (FR14.4, FR14.5). The finding covers the whole function and its evidence holds
   the function name, the top three model scores, the threshold and the model version.

Repository code is only parsed, never run.

## Installing a model

1. Build the worker image with the ML runtime: `docker build --build-arg WITH_ML=1 backend`.
   Locally, `cd backend && uv sync --extra ml`.
2. Copy an export (see below) to the worker, for example a Railway volume at `/models/v1`.
3. Set `ML_MODEL_DIR=/models/v1` on both the API and the worker. The API only reads
   `manifest.json` (to show the threshold and whether the classifier is available); the worker
   loads the weights once and keeps them for later scans. `ML_THREADS` limits PyTorch's CPU
   threads (0 lets PyTorch decide).

The worker needs about 2 GB of memory for the model (OE-6 sizes the worker at 2 vCPU, 4 GB).

An export is refused, with the reason shown in the Start Scan dialog, when:

- `manifest.json` is missing or unreadable;
- its `preprocessing_version` differs from the server's (`codeaudit-gcb-dfg-1`), since the model
  would then see inputs prepared differently from training (CON-5, FR14.1);
- its label map names a rule that is not an ML catalogue rule, or does not have exactly one
  no-defect class;
- its threshold is not between 0 and 1, or its input length is over 512;
- PyTorch or Transformers is not installed.

Any change to what `app/business/services/analysis/ml_preprocess.py` produces must bump `PREPROCESSING_VERSION`, and models
must then be re-exported.

## Export format

A directory with the Hugging Face model and tokenizer files (`config.json`,
`model.safetensors`, `tokenizer.json`, ...) and `manifest.json`:

```json
{
  "format_version": 1,
  "model_version": "20261201-0930",
  "base_model": "microsoft/graphcodebert-base",
  "preprocessing_version": "codeaudit-gcb-dfg-1",
  "threshold": 0.72,
  "labels": [{"index": 0, "rule_id": null, "name": "No defect"},
             {"index": 1, "rule_id": "CA-ML-001", "name": "Incorrect condition", "severity": "HIGH"}],
  "max_length": 512, "max_dataflow": 128, "max_doc": 64,
  "metrics": {"validation": {"macro_f1": 0.64, "macro_false_positive_rate": 0.07}},
  "training": {"epochs": 5, "learning_rate": 2e-05, "history": []}
}
```

The threshold comes from calibration and is not user-editable (FR5.10). Until a model is
installed the rule catalogue shows 0.72.

## Offline pipeline (Module 10)

`backend/pipeline` holds the command-line entry points that build the dataset, fine-tune and
calibrate the model, and evaluate it. The workflows themselves are in
`app/business/services/evaluation/`; dataset files and the PyTorch training loop are in
`app/persistence/filesystem/datasets.py` and `app/persistence/ml/training.py`.
It imports the runtime's preprocessing, so training and scanning prepare inputs the same way.
Run it from `backend/` after `uv sync --extra ml`; a GPU speeds up training but is optional.

### 1. Collect samples (FR19.1, FR19.2)

Write candidate samples to a JSONL file, one function per line:

```json
{"id": "he-12-gpt-3", "task_id": "humaneval-12", "code": "def longest(xs):\n    ...",
 "label": "CA-ML-003", "source": "llm", "annotations": {"ann1": "CA-ML-003", "ann2": "CA-ML-003"}}
```

`label` is a rule id from the label map or `NO_DEFECT`. Sources are benchmark solutions, LLM
solutions to benchmark tasks and controlled mutations of correct solutions. Candidate labels
come from provenance: a mutation's category, or the benchmark test that a solution fails.
Running benchmark tests is the only step that executes sample code; do it in a container with
no network, for example `docker run --rm --network none -v $PWD/work:/work python:3.12 ...`,
never on a developer machine or a CodeAudit server.

### 2. Build the dataset (FR19.3, FR19.4)

```
uv run python -m pipeline.dataset --input samples.jsonl --out data/
```

This keeps only label-map categories, drops samples whose annotators did not confirm the label,
reports Cohen's kappa for each annotator pair, removes exact duplicates (same tokens) and near
duplicates (token 3-gram Jaccard 0.9 or more), and splits by task 70 / 15 / 15 so no task is in
two sets. It writes `train.jsonl`, `validation.jsonl`, `test.jsonl` and `dataset_report.json`.

### 3. Fine-tune, calibrate and export (FR19.5, FR19.6)

```
uv run python -m pipeline.train --data data/ --out export/ --epochs 5
```

Each epoch is scored on the validation set; the best epoch is kept. The threshold is the one
with the best validation macro F1 among those whose macro false-positive rate is 10% or less
(BO-1); the test set is never used for this. The export is checked against the runtime's
manifest rules before it is written.

### 4. Evaluate (FR19.7, BO-1)

```
uv run python -m pipeline.evaluate --model export/ --test data/test.jsonl \
    --baseline rules=rules_preds.jsonl --baseline llm=llm_preds.jsonl --out report.json
```

This reports per-category precision, recall, F1, false positives and false-positive rate on the
held-out test set, the macro averages, whether BO-1 is met (macro F1 0.60 or more, macro FPR
10% or less) and the time per sample. Baselines are compared from their own prediction files
(`{"id", "label", "seconds", "cost_usd"}` per line), so a rule-based tool or a general-purpose
LLM can be scored on the same test set with its inference time and cost.

### Not included

FR19.8 (token usage of bounded versus whole-file fix context) and FR19.9 (recall and
false-positive rate of the other analysers on labelled cases) are evaluation studies over the
running system rather than model training, and are not scripted here.
