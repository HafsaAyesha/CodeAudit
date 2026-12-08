"""Reading an exported model's ``manifest.json`` from disk (FR14.1).

Only the file is read here; what the manifest must contain is checked by the business layer
(``app.business.services.analysis.ml_model``)."""

import json
from pathlib import Path

MANIFEST_NAME = "manifest.json"


class ModelMissing(FileNotFoundError):
    """No manifest at the configured model directory."""


class ModelUnreadable(ValueError):
    """The manifest exists but is not readable JSON."""


def read_manifest(model_dir: str | Path) -> dict:
    path = Path(model_dir) / MANIFEST_NAME
    if not path.is_file():
        raise ModelMissing(str(path))
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ModelUnreadable(str(e)) from e
