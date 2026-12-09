"""Offline AI-Defect Dataset and Evaluation Pipeline (Module 10, FR19).

Run from ``backend/`` with the ML extra installed (``uv sync --extra ml``):

    uv run python -m pipeline.dataset --input samples.jsonl --out data/
    uv run python -m pipeline.train --data data/ --out export/
    uv run python -m pipeline.evaluate --model export/ --test data/test.jsonl

These scripts are command-line entry points only. The dataset, training and evaluation
workflows live in ``app.business.services.evaluation`` and use the same preprocessing as the
runtime classifier (CON-5); file access and PyTorch run in ``app.persistence``. See
docs/ml-classifier.md and docs/architecture/LAYERED_ARCHITECTURE.md.
"""
