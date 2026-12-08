"""Offline AI-Defect Dataset and Evaluation Pipeline (Module 10, FR19).

Run from ``backend/`` with the ML extra installed (``uv sync --extra ml``):

    uv run python -m pipeline.dataset --input samples.jsonl --out data/
    uv run python -m pipeline.train --data data/ --out export/
    uv run python -m pipeline.evaluate --model export/ --test data/test.jsonl

The pipeline imports ``app.business.services.analysis.ml_preprocess`` so training and the
runtime classifier prepare inputs the same way (CON-5). See docs/ml-classifier.md.
"""
