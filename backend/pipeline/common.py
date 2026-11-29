"""Shared helpers: sample files and the label map."""

import json
from dataclasses import dataclass, field
from pathlib import Path

NO_DEFECT = "NO_DEFECT"
DEFAULT_LABELS = Path(__file__).with_name("labels.json")


@dataclass
class Sample:
    id: str
    task_id: str
    code: str
    label: str  # an ML rule id, or NO_DEFECT
    source: str = ""  # benchmark | llm | mutation
    annotations: dict[str, str] = field(default_factory=dict)  # annotator -> label

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "code": self.code,
            "label": self.label,
            "source": self.source,
            "annotations": self.annotations,
        }


def read_samples(path: str | Path) -> list[Sample]:
    out = []
    with open(path) as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            d = json.loads(line)
            try:
                out.append(
                    Sample(
                        id=str(d["id"]),
                        task_id=str(d["task_id"]),
                        code=d["code"],
                        label=d.get("label") or NO_DEFECT,
                        source=d.get("source", ""),
                        annotations=d.get("annotations") or {},
                    )
                )
            except KeyError as e:
                raise ValueError(f"{path}:{n}: missing field {e}") from e
    return out


def write_samples(path: str | Path, samples: list[Sample]) -> None:
    with open(path, "w") as f:
        for s in samples:
            f.write(json.dumps(s.as_dict()) + "\n")


def read_labels(path: str | Path = DEFAULT_LABELS) -> list[dict]:
    return json.loads(Path(path).read_text())


def label_names(labels: list[dict]) -> list[str]:
    """Class keys in label-map order: the rule id, or NO_DEFECT for the no-defect class."""
    return [item["rule_id"] or NO_DEFECT for item in labels]
