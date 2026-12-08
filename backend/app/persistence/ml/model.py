"""GraphCodeBERT sequence classifier on CPU (FR14.3, OE-5, SI-5).

torch and transformers are optional dependencies (``uv sync --extra ml``) and are imported
only here, when a model is actually loaded, so the API and a worker without a model never
pay for them.
"""

import importlib.util
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.business.services.analysis.ml_preprocess import Encoded, Prepared, encode
from app.persistence.ml.manifest import Manifest, load_manifest


class Predictor(Protocol):
    manifest: Manifest

    def predict(self, samples: Sequence[Prepared]) -> list[list[float]]:
        """Class probabilities per sample, in label-map order."""
        ...


def runtime_installed() -> bool:
    return all(importlib.util.find_spec(m) is not None for m in ("torch", "transformers"))


class GraphCodeBERTPredictor:
    batch_size = 8

    def __init__(self, model_dir: str | Path, threads: int = 0):
        import torch
        from transformers import AutoTokenizer, RobertaForSequenceClassification

        self.manifest = load_manifest(model_dir)
        if threads:
            torch.set_num_threads(threads)
        self.tokenizer = AutoTokenizer.from_pretrained(str(model_dir))
        self.model = RobertaForSequenceClassification.from_pretrained(str(model_dir))
        if self.model.config.num_labels != len(self.manifest.labels):
            raise ValueError("The model's output size does not match its label map.")
        self.model.eval()

    def encode(self, sample: Prepared) -> Encoded:
        m = self.manifest
        return encode(sample, self.tokenizer, m.max_length, m.max_dataflow, m.max_doc)

    def predict(self, samples: Sequence[Prepared]) -> list[list[float]]:
        import torch

        out: list[list[float]] = []
        with torch.inference_mode():
            for i in range(0, len(samples), self.batch_size):
                batch = [self.encode(s) for s in samples[i : i + self.batch_size]]
                logits = forward(self.model, batch)
                out.extend(torch.softmax(logits, dim=-1).tolist())
        return out


def forward(model, batch: Sequence[Encoded]):
    """GraphCodeBERT forward pass: a data-flow node's embedding is the mean of the embeddings
    of the code tokens it stands for, and attention follows the graph-guided mask. Shared
    with the training pipeline so both compute logits the same way."""
    import torch

    input_ids = torch.tensor([e.input_ids for e in batch])
    position_ids = torch.tensor([e.position_ids for e in batch])
    attention = torch.tensor([e.attention for e in batch], dtype=torch.bool)

    embeddings = model.roberta.embeddings.word_embeddings(input_ids)
    nodes = position_ids.eq(0)
    tokens = position_ids.ge(2)
    node_to_token = nodes[:, :, None] & tokens[:, None, :] & attention
    weights = node_to_token.float()
    weights = weights / (weights.sum(-1, keepdim=True) + 1e-10)
    averaged = torch.einsum("bnt,btd->bnd", weights, embeddings)
    embeddings = embeddings * (~nodes)[:, :, None] + averaged * nodes[:, :, None]

    # A 3-D mask [batch, query, key]; the model broadcasts it over heads.
    mask = attention[:, None, :, :].to(embeddings.dtype)
    mask = (1.0 - mask) * torch.finfo(embeddings.dtype).min
    return model(inputs_embeds=embeddings, attention_mask=mask, position_ids=position_ids).logits


@lru_cache(maxsize=1)
def load_predictor(model_dir: str, threads: int = 0) -> Predictor:
    """The worker loads the model once and keeps it for later scans."""
    return GraphCodeBERTPredictor(model_dir, threads)
