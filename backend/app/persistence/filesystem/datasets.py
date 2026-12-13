"""Dataset, label-map and report files of the offline pipeline (Module 10, FR19)."""

import json
from pathlib import Path

from app.business.entities.evaluation import NO_DEFECT, Sample

# The label map ships with the pipeline: backend/pipeline/labels.json.
DEFAULT_LABELS = Path(__file__).resolve().parents[3] / "pipeline" / "labels.json"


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


def read_jsonl(path: str | Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def write_json(path: str | Path, data: object) -> None:
    Path(path).write_text(json.dumps(data, indent=2))


def make_dir(path: str | Path) -> Path:
    out = Path(path)
    out.mkdir(parents=True, exist_ok=True)
    return out


def read_json(path: str | Path) -> dict:
    return json.loads(Path(path).read_text())


def exists(path: str | Path) -> bool:
    return Path(path).exists()
