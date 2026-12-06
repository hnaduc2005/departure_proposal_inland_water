import hashlib
import json
from types import SimpleNamespace

import pytest

from backend.app import model_artifacts
from backend.app.lstm2_route_runtime import ENGINE_NAME as TWO_STATION_ENGINE_NAME
from backend.app.lstm_runtime import ENGINE_NAME as LSTM_ENGINE_NAME


@pytest.fixture()
def storage(tmp_path, monkeypatch):
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setattr(model_artifacts, "MODEL_DIR", models)
    monkeypatch.setattr(model_artifacts, "PROJECT_DIR", tmp_path)
    return tmp_path, models


def registered_model(payload=b"registered model", **overrides):
    values = dict(
        id="model-test",
        artifact_path=r"Z:\old-app\backend\data\models\model-test.zip",
        engine=LSTM_ENGINE_NAME,
        manifest_json=json.dumps({
            "integrity": {"archive_sha256": hashlib.sha256(payload).hexdigest()},
        }),
    )
    return SimpleNamespace(**(values | overrides))


@pytest.mark.parametrize("stored_path", ["model-test.zip", r"Z:\old-app\models\model-test.zip"])
def test_uploaded_model_resolves_in_current_host_storage(storage, stored_path):
    _, models = storage
    local = models / "model-test.zip"
    local.write_bytes(b"registered model")
    assert model_artifacts.resolve_model_artifact(
        registered_model(artifact_path=stored_path),
    ) == local.resolve()


def test_legacy_existing_absolute_path_is_supported(storage):
    project, _ = storage
    artifact = project / "original.zip"
    artifact.write_bytes(b"registered model")
    assert model_artifacts.resolve_model_artifact(
        registered_model(artifact_path=str(artifact)),
    ) == artifact.resolve()


@pytest.mark.parametrize("engine, filename", [
    (LSTM_ENGINE_NAME, "lstm_5stations_artifacts.zip"),
    (TWO_STATION_ENGINE_NAME, "lstm2_tidal_route_v1.zip"),
])
def test_packaged_lstm_restores_same_registered_artifact(storage, engine, filename):
    project, _ = storage
    artifact = project / filename
    artifact.write_bytes(b"registered model")
    assert model_artifacts.resolve_model_artifact(registered_model(engine=engine)) == artifact.resolve()


@pytest.mark.parametrize("overrides", [
    {"manifest_json": "{}"},
    {"manifest_json": "invalid JSON"},
    {"engine": "torch_gnn_lstm_v1"},
])
def test_packaged_lstm_cannot_replace_unverified_or_different_engine(storage, overrides):
    project, _ = storage
    (project / "lstm_5stations_artifacts.zip").write_bytes(b"registered model")
    with pytest.raises(ValueError, match="unavailable on this server"):
        model_artifacts.resolve_model_artifact(registered_model(**overrides))


@pytest.mark.parametrize("engine, filename", [
    (LSTM_ENGINE_NAME, "lstm_5stations_artifacts.zip"),
    (TWO_STATION_ENGINE_NAME, "lstm2_tidal_route_v1.zip"),
])
def test_packaged_lstm_must_match_registered_checksum(storage, engine, filename):
    project, _ = storage
    (project / filename).write_bytes(b"different model")
    with pytest.raises(ValueError, match="unavailable on this server"):
        model_artifacts.resolve_model_artifact(registered_model(engine=engine))


def test_corrupted_upload_is_rejected(storage):
    _, models = storage
    (models / "model-test.zip").write_bytes(b"corrupted model")
    with pytest.raises(ValueError, match="checksum does not match"):
        model_artifacts.resolve_model_artifact(registered_model())
