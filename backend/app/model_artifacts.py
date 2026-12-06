"""Resolve registered artifacts on the current host, including cloud deploys."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from .config import MODEL_DIR, PROJECT_DIR
from .lstm2_route_runtime import ENGINE_NAME as TWO_STATION_ENGINE_NAME
from .lstm_runtime import ENGINE_NAME as LSTM_ENGINE_NAME

if TYPE_CHECKING:
    from .models import ModelVersion


def _archive_checksum(model: ModelVersion) -> str | None:
    try:
        manifest = json.loads(model.manifest_json or "{}")
    except (TypeError, ValueError):
        return None
    integrity = manifest.get("integrity") if isinstance(manifest, dict) else None
    value = integrity.get("archive_sha256") if isinstance(integrity, dict) else None
    if isinstance(value, str) and len(value) == 64:
        return value.lower()
    return None


def _checksum(path: Path) -> str:
    with path.open("rb") as artifact:
        return hashlib.file_digest(artifact, "sha256").hexdigest()


def resolve_model_artifact(model: ModelVersion, *, model_dir: Path | None = None) -> Path:
    """Keep shared registry records usable across Windows and Linux hosts.

    New uploads use the model's filename in MODEL_DIR. Legacy absolute paths
    remain supported. Packaged models can restore a missing cloud artifact
    only when its bytes match the checksum recorded at model registration.
    """
    expected = _archive_checksum(model)
    candidates = [(model_dir if model_dir is not None else MODEL_DIR) / f"{model.id}.zip"]
    if model.artifact_path:
        candidates.append(Path(model.artifact_path))
    for candidate in candidates:
        if candidate.is_file():
            if expected and _checksum(candidate) != expected:
                raise ValueError("Model artifact checksum does not match the registered version")
            return candidate.resolve()

    packaged_name = {
        LSTM_ENGINE_NAME: "lstm_5stations_artifacts.zip",
        TWO_STATION_ENGINE_NAME: "lstm2_tidal_route_v1.zip",
    }.get(model.engine)
    if packaged_name and expected:
        packaged_model = PROJECT_DIR / packaged_name
        if packaged_model.is_file() and _checksum(packaged_model) == expected:
            return packaged_model.resolve()
    raise ValueError(
        "Model artifact is unavailable on this server. "
        "Re-import the model ZIP or restore persistent model storage."
    )
