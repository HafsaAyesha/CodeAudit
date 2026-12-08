"""Fine-tuning GraphCodeBERT with PyTorch (Module 10, FR19.5). Offline only: never imported by
the API or the worker. The business layer decides what to train on, how to encode inputs and
how to score each epoch; this module runs the network."""

import random
from collections.abc import Callable, Sequence
from pathlib import Path

from app.persistence.ml.model import EncodedInput, forward

Encoder = Callable[[object, object], EncodedInput]  # (prepared sample, tokenizer) -> input


class FineTuned:
    def __init__(self, model, tokenizer):
        self.model = model
        self.tokenizer = tokenizer

    def save(self, out: str | Path) -> None:
        self.model.save_pretrained(out)
        self.tokenizer.save_pretrained(out)


def predict_probabilities(
    model, tokenizer, inputs: Sequence[object], encode: Encoder, batch_size: int = 16
) -> list[list[float]]:
    import torch

    model.eval()
    out: list[list[float]] = []
    with torch.inference_mode():
        for i in range(0, len(inputs), batch_size):
            batch = [encode(p, tokenizer) for p in inputs[i : i + batch_size]]
            out.extend(torch.softmax(forward(model, batch), dim=-1).tolist())
    return out


def fine_tune(
    base_model: str,
    num_labels: int,
    train_inputs: Sequence[object],
    train_labels: Sequence[int],
    encode: Encoder,
    *,
    epochs: int,
    batch_size: int,
    lr: float,
    seed: int,
    score_epoch: Callable[[int, float, Callable[[Sequence[object]], list[list[float]]]], float],
) -> FineTuned:
    """Train for ``epochs`` and keep the weights of the epoch ``score_epoch`` scored highest.

    ``score_epoch(epoch, mean_loss, predict)`` gets a ``predict`` function for class
    probabilities and returns the epoch's score."""
    import torch
    from transformers import AutoTokenizer, RobertaForSequenceClassification

    random.seed(seed)
    torch.manual_seed(seed)
    tokenizer = AutoTokenizer.from_pretrained(base_model)
    model = RobertaForSequenceClassification.from_pretrained(
        base_model, num_labels=num_labels, ignore_mismatched_sizes=True
    )
    optimiser = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)
    steps = epochs * ((len(train_inputs) + batch_size - 1) // batch_size)
    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimiser, lambda step: max(0.0, 1 - step / max(1, steps))
    )
    loss_fn = torch.nn.CrossEntropyLoss()

    def predict(inputs: Sequence[object]) -> list[list[float]]:
        return predict_probabilities(model, tokenizer, inputs, encode)

    best_score, best_state = -1.0, None
    for epoch in range(1, epochs + 1):
        model.train()
        order = list(range(len(train_inputs)))
        random.shuffle(order)
        total = 0.0
        for i in range(0, len(order), batch_size):
            idx = order[i : i + batch_size]
            batch = [encode(train_inputs[j], tokenizer) for j in idx]
            logits = forward(model, batch)
            loss = loss_fn(logits, torch.tensor([train_labels[j] for j in idx]))
            optimiser.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimiser.step()
            scheduler.step()
            total += loss.item() * len(idx)
        score = score_epoch(epoch, total / max(1, len(train_inputs)), predict)
        if score > best_score:
            best_score = score
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
    model.load_state_dict(best_state)
    return FineTuned(model, tokenizer)
