from __future__ import annotations

import csv
import hashlib
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

from backend.app.gnn_artifact import (
    ARTIFACT_FORMAT,
    ENGINE_NAME,
    GnnArtifactError,
    MODEL_KIND,
    inspect_gnn_artifact,
)
from backend.scripts import train_gnn_lstm as training_module


STATION_CODES = [
    "TAN_CHAU",
    "CHAU_DOC",
    "VAM_NAO",
    "MY_THUAN",
    "CAN_THO",
]


def _minimal_parameter_shapes(
    dynamic_feature_count: int = 35,
) -> dict[str, tuple[int, ...]]:
    return {
        "temporal_encoder.weight_ih_l0": (4, dynamic_feature_count),
        "temporal_encoder.weight_hh_l0": (4, 1),
        "temporal_encoder.bias_ih_l0": (4,),
        "temporal_encoder.bias_hh_l0": (4,),
        "static_encoder.0.weight": (1, 21),
        "static_encoder.0.bias": (1,),
        "static_encoder.2.weight": (1,),
        "static_encoder.2.bias": (1,),
        "fusion.0.weight": (1, 3),
        "fusion.0.bias": (1,),
        "fusion.2.weight": (1,),
        "fusion.2.bias": (1,),
        "graph_blocks.0.message_linear.weight": (1, 1),
        "graph_blocks.0.edge_gate.0.weight": (1, 9),
        "graph_blocks.0.edge_gate.0.bias": (1,),
        "graph_blocks.0.edge_bias.weight": (1, 9),
        "graph_blocks.0.self_linear.weight": (1, 1),
        "graph_blocks.0.self_linear.bias": (1,),
        "graph_blocks.0.norm.weight": (1,),
        "graph_blocks.0.norm.bias": (1,),
        "forecast_head.0.weight": (1, 1),
        "forecast_head.0.bias": (1,),
        "forecast_head.3.weight": (96, 1),
        "forecast_head.3.bias": (96,),
    }


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _build_contract_fixture(
    tmp_path: Path,
    *,
    semantic_topology_error: bool = False,
    tamper_after_checksum: bool = False,
    dataset_dir_name: str = "processed_gnn",
) -> Path:
    """Build a tiny structural fixture; it is never presented as a trained model."""

    project_root = Path(__file__).resolve().parents[2]
    dataset_root = project_root / "backend" / "data" / dataset_dir_name
    package = tmp_path / "package"
    (package / "graph").mkdir(parents=True)
    (package / "scalers").mkdir()

    metadata = json.loads(
        (dataset_root / "metadata.json").read_text(encoding="utf-8")
    )
    target = metadata["features"]["target"]
    dynamic_feature_count = len(metadata["features"]["dynamic"])
    target_features = [target] if isinstance(target, str) else list(target)
    feature_schema = {
        "dynamic": metadata["features"]["dynamic"],
        "static": metadata["features"]["static"],
        "edge": metadata["features"]["edge"],
        "target": target_features,
    }
    manifest = {
        "engine": ENGINE_NAME,
        "kind": MODEL_KIND,
        "version": "1.2.0",
        "artifact_format": ARTIFACT_FORMAT,
        "dataset_version": metadata["schema_version"],
        "input_window_steps": 288,
        "forecast_horizon_steps": 96,
        "time_step_minutes": 15,
        "num_nodes": 5,
        "num_edges": 8,
        "dynamic_feature_count": dynamic_feature_count,
        "static_feature_count": 21,
        "edge_feature_count": 9,
        "station_order": STATION_CODES,
    }
    parameter_shapes = _minimal_parameter_shapes(dynamic_feature_count)
    weights = {
        name: np.zeros(shape, dtype=np.float32)
        for name, shape in parameter_shapes.items()
    }
    architecture = {
        "engine": ENGINE_NAME,
        "model_class": "SharedTemporalGNN",
        "input_window_steps": 288,
        "forecast_horizon_steps": 96,
        "num_nodes": 5,
        "dynamic_feature_count": dynamic_feature_count,
        "static_feature_count": 21,
        "edge_feature_count": 9,
        "temporal_hidden_dim": 1,
        "temporal_layers": 1,
        "static_hidden_dim": 1,
        "graph_hidden_dim": 1,
        "graph_layers": 1,
        "forecast_hidden_dim": 1,
        "dropout": 0.0,
        "water_level_feature_index": 0,
        "water_level_observed_mask_index": metadata["features"]["dynamic"].index(
            "water_level_observed_mask"
        ),
        "residual_last_water_level": True,
        "parameter_shapes": {
            name: list(shape) for name, shape in parameter_shapes.items()
        },
        "parameter_count": int(
            sum(int(np.prod(shape)) for shape in parameter_shapes.values())
        ),
    }
    station_mapping = {code: index for index, code in enumerate(STATION_CODES)}

    for filename, value in (
        ("manifest.json", manifest),
        ("architecture.json", architecture),
        ("feature_schema.json", feature_schema),
        ("station_mapping.json", station_mapping),
        ("dataset_metadata.json", metadata),
    ):
        (package / filename).write_text(
            json.dumps(value, ensure_ascii=False), encoding="utf-8"
        )
    np.savez_compressed(package / "model_weights.npz", **weights)

    edge_index = np.load(
        dataset_root / "graph" / "edge_index.npy", allow_pickle=False
    ).copy()
    if semantic_topology_error:
        edge_index[:, 0] = (0, 1)
    np.save(package / "graph" / "edge_index.npy", edge_index, allow_pickle=False)
    for filename in ("edge_attr.npy", "node_features.npy"):
        value = np.load(dataset_root / "graph" / filename, allow_pickle=False)
        np.save(package / "graph" / filename, value, allow_pickle=False)

    for scaler_name in ("target_scaler.json", "dynamic_scaler.json"):
        (package / "scalers" / scaler_name).write_bytes(
            (dataset_root / "scalers" / scaler_name).read_bytes()
        )
    test_rows = []
    for station in ["ALL", *STATION_CODES]:
        test_rows.append(
            {
                "method": "gnn_lstm",
                "split": "test",
                "station": station,
                "MAE_m": 0.10,
                "RMSE_m": 0.15,
                "R2": 0.90,
                "NSE": 0.90,
                "KGE": 0.88,
                "n_values": 100,
            }
        )
    _write_csv(package / "test_metrics.csv", test_rows)
    horizon_rows = []
    for hour in (1, 6, 12, 24):
        for station in STATION_CODES:
            horizon_rows.append(
                {
                    "method": "gnn_lstm",
                    "horizon_hours": hour,
                    "station": station,
                    "RMSE_m": 0.10 + hour / 1000,
                }
            )
    _write_csv(package / "horizon_metrics.csv", horizon_rows)

    protected = sorted(path for path in package.rglob("*") if path.is_file())
    checksum_lines = [
        f"{hashlib.sha256(path.read_bytes()).hexdigest()}  "
        f"{path.relative_to(package).as_posix()}"
        for path in protected
    ]
    (package / "checksums.sha256").write_text(
        "\n".join(checksum_lines) + "\n", encoding="utf-8"
    )
    if tamper_after_checksum:
        with (package / "graph" / "edge_attr.npy").open("ab") as handle:
            handle.write(b"tamper")

    output = tmp_path / "gnn-contract-fixture.zip"
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(item for item in package.rglob("*") if item.is_file()):
            archive.write(path, path.relative_to(package).as_posix())
    return output


def test_gnn_artifact_contract_accepts_real_dataset_schema(tmp_path: Path) -> None:
    artifact = _build_contract_fixture(tmp_path)
    manifest = inspect_gnn_artifact(artifact)

    assert manifest["engine"] == ENGINE_NAME
    assert manifest["integrity"]["status"] == "validated"
    assert manifest["node_count"] == 5
    assert manifest["edge_count"] == 8
    assert manifest["feature_names"]["target"] == ["water_level_m"]
    assert manifest["benchmark_test"]["overall"]["rmse_m"] == pytest.approx(0.15)


def test_gnn_artifact_contract_accepts_v1_1_meteorology_schema(
    tmp_path: Path,
) -> None:
    artifact = _build_contract_fixture(
        tmp_path, dataset_dir_name="processed_gnn_v1_1"
    )
    manifest = inspect_gnn_artifact(artifact)

    assert manifest["graph"]["dynamic_feature_count"] == 49
    assert "power_air_temperature_lag1h_c" in manifest["feature_names"]["dynamic"]
    assert "power_surface_pressure_change_3h_kpa_valid_mask" in manifest[
        "feature_names"
    ]["dynamic"]


def test_gnn_artifact_rejects_checksum_tampering(tmp_path: Path) -> None:
    artifact = _build_contract_fixture(tmp_path, tamper_after_checksum=True)

    with pytest.raises(GnnArtifactError, match="SHA-256 mismatch"):
        inspect_gnn_artifact(artifact)


def test_gnn_artifact_rejects_wrong_river_topology(tmp_path: Path) -> None:
    artifact = _build_contract_fixture(tmp_path, semantic_topology_error=True)

    with pytest.raises(GnnArtifactError, match="topology"):
        inspect_gnn_artifact(artifact)


def test_training_exporter_matches_backend_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise the real exporter without pretending the fixture is trained."""

    dataset_root = Path(__file__).resolve().parents[2] / "backend" / "data" / "processed_gnn"
    metadata = training_module.validate_dataset_contract(dataset_root)
    metadata["_dataset_dir"] = str(dataset_root)
    config = training_module.TrainingConfig(
        dataset_dir=str(dataset_root),
        output_dir=str(tmp_path / "export"),
        epochs=1,
        patience=1,
        temporal_hidden_dim=1,
        temporal_layers=1,
        static_hidden_dim=1,
        graph_hidden_dim=1,
        graph_layers=1,
        forecast_hidden_dim=1,
        dropout=0.0,
        run_loso=False,
    )
    architecture = training_module._architecture_from_metadata(metadata, config)

    class FakeTensor:
        def __init__(self, value: np.ndarray) -> None:
            self.value = value

        def detach(self):
            return self

        def cpu(self):
            return self

        def numpy(self) -> np.ndarray:
            return self.value

    class StructuralModelFixture:
        def state_dict(self):
            return {
                name: FakeTensor(np.zeros(shape, dtype=np.float32))
                for name, shape in _minimal_parameter_shapes().items()
            }

    # export_model_package only uses this guard to assert that real training
    # normally has PyTorch; the structural fixture has no executable model.
    monkeypatch.setattr(training_module, "_require_torch", lambda: object())
    metric_rows = []
    for station in ["ALL", *STATION_CODES]:
        metric_rows.append(
            {
                "method": "gnn_lstm",
                "split": "test",
                "fold": "all_stations",
                "station": station,
                "MAE_m": 0.1,
                "RMSE_m": 0.15,
                "R2": 0.9,
                "NSE": 0.9,
                "KGE": 0.88,
                "bias_m": 0.0,
                "n_values": 100,
            }
        )
    horizon_rows = [
        {
            "method": "gnn_lstm",
            "fold": "all_stations",
            "horizon_hours": hour,
            "horizon_step": int(hour * 4),
            "station": station,
            "MAE_m": 0.1,
            "RMSE_m": 0.15,
            "R2": 0.9,
            "NSE": 0.9,
            "KGE": 0.88,
            "bias_m": 0.0,
            "n_values": 20,
        }
        for hour in (1, 6, 12, 24)
        for station in ["ALL", *STATION_CODES]
    ]
    shape = (1, 96, 5)
    predictions = {
        "prediction_m": np.zeros(shape, dtype=np.float32),
        "target_m": np.zeros(shape, dtype=np.float32),
        "mask": np.ones(shape, dtype=bool),
        "persistence_prediction_m": np.zeros(shape, dtype=np.float32),
        "persistence_mask": np.ones(shape, dtype=bool),
        "target_timestamps_utc_ns": np.zeros((1, 96), dtype=np.int64),
        "sample_index": np.zeros((1,), dtype=np.int64),
    }

    artifact = training_module.export_model_package(
        model=StructuralModelFixture(),
        metadata=metadata,
        config=config,
        architecture=architecture,
        training_history=[
            {
                "fold": "all_stations",
                "epoch": 1,
                "train_loss": 0.2,
                "validation_loss": 0.1,
            }
        ],
        test_metric_rows=metric_rows,
        horizon_metric_rows=horizon_rows,
        test_predictions=predictions,
        best_epoch=1,
        best_validation_loss=0.1,
    )

    inspected = inspect_gnn_artifact(artifact)
    assert inspected["integrity"]["status"] == "validated"
    assert inspected["architecture"]["model_class"] == "SharedTemporalGNN"

    # Exercise the same async route used by the React import modal without
    # starting the scheduler or touching the developer database/model folder.
    import asyncio

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from starlette.requests import Request

    from backend.app import main as main_module
    from backend.app.models import Base

    body = artifact.read_bytes()
    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.request", "body": b"", "more_body": False}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/models/import",
            "headers": [
                (b"content-length", str(len(body)).encode("ascii")),
                (b"content-type", b"application/zip"),
            ],
        },
        receive=receive,
    )
    model_dir = tmp_path / "registry-models"
    model_dir.mkdir()
    monkeypatch.setattr(main_module, "MODEL_DIR", model_dir)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            registered = asyncio.run(
                main_module.import_model(
                    request,
                    name="Contract fixture",
                    kind="GNN_LSTM",
                    version="1.0.0",
                    db=db,
                )
            )
        assert registered.kind == MODEL_KIND
        assert registered.engine == ENGINE_NAME
        assert registered.version == "1.2.0"
        assert registered.artifact_validated is True
        assert registered.benchmark_metric["rmse_m"] == pytest.approx(0.15)
        assert (model_dir / f"{registered.id}.zip").is_file()
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _request_with_zip_body(body: bytes):
    """Build the Starlette request consumed by the real import route."""

    from starlette.requests import Request

    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            return {"type": "http.request", "body": b"", "more_body": False}
        delivered = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/models/import",
            "headers": [
                (b"content-length", str(len(body)).encode("ascii")),
                (b"content-type", b"application/zip"),
            ],
        },
        receive=receive,
    )


def _invoke_import_route(
    artifact: Path,
    request_kind: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    """Call the decorated route with an isolated registry database."""

    import asyncio

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from backend.app import main as main_module
    from backend.app.models import Base

    registry_dir = tmp_path / "registry-models"
    registry_dir.mkdir(exist_ok=True)
    monkeypatch.setattr(main_module, "MODEL_DIR", registry_dir)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            return asyncio.run(
                main_module.import_model(
                    _request_with_zip_body(artifact.read_bytes()),
                    name="Joint GNN-LSTM fixture",
                    kind=request_kind,
                    version="1.0.0",
                    db=db,
                )
            )
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_model_import_openapi_declares_joint_kind_aliases() -> None:
    import re

    from backend.app.main import app

    operation = app.openapi()["paths"]["/api/models/import"]["post"]
    kind_parameter = next(
        parameter
        for parameter in operation["parameters"]
        if parameter["name"] == "kind"
    )
    pattern = kind_parameter["schema"]["pattern"]
    for accepted in ("GNN_LSTM", "SPATIOTEMPORAL", "GNN", "SPATIAL"):
        assert re.fullmatch(pattern, accepted), accepted
    assert not re.fullmatch(pattern, "GNN-LSTM")


@pytest.mark.parametrize(
    "request_kind",
    ["GNN_LSTM", "SPATIOTEMPORAL", "GNN", "SPATIAL"],
)
def test_model_import_route_normalizes_joint_artifact_kind(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request_kind: str,
) -> None:
    artifact = _build_contract_fixture(tmp_path)
    registered = _invoke_import_route(
        artifact, request_kind, tmp_path, monkeypatch
    )

    assert registered.kind == MODEL_KIND
    assert registered.engine == ENGINE_NAME
    assert registered.version == "1.2.0"
    assert registered.artifact_validated is True


@pytest.mark.parametrize("request_kind", ["TEMPORAL", "LSTM"])
def test_model_import_route_rejects_joint_artifact_as_temporal_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request_kind: str,
) -> None:
    from fastapi import HTTPException

    artifact = _build_contract_fixture(tmp_path)
    with pytest.raises(HTTPException) as error:
        _invoke_import_route(artifact, request_kind, tmp_path, monkeypatch)

    assert error.value.status_code == 400
    assert "GNN_LSTM/SPATIOTEMPORAL" in str(error.value.detail)


@pytest.mark.parametrize("request_kind", ["GNN_LSTM", "SPATIOTEMPORAL"])
def test_joint_registry_kind_rejects_unvalidated_external_engine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request_kind: str,
) -> None:
    from fastapi import HTTPException

    artifact = tmp_path / "generic-external.zip"
    with zipfile.ZipFile(artifact, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "manifest.json",
            json.dumps(
                {
                    "engine": "some_external_engine",
                    "kind": MODEL_KIND,
                    "input_window_steps": 288,
                    "forecast_horizon_steps": 96,
                    "time_step_minutes": 15,
                }
            ),
        )

    with pytest.raises(HTTPException) as error:
        _invoke_import_route(artifact, request_kind, tmp_path, monkeypatch)

    assert error.value.status_code == 400
    assert "reserved" in str(error.value.detail)
    assert ENGINE_NAME in str(error.value.detail)


def test_joint_artifact_can_be_activated_with_runtime_adapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from backend.app import main as main_module
    from backend.app.models import Base

    artifact = _build_contract_fixture(tmp_path)
    registry_dir = tmp_path / "registry-models"
    registry_dir.mkdir()
    monkeypatch.setattr(main_module, "MODEL_DIR", registry_dir)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            imported = asyncio.run(
                main_module.import_model(
                    _request_with_zip_body(artifact.read_bytes()),
                    name="Joint GNN-LSTM fixture",
                    kind="GNN_LSTM",
                    version="1.0.0",
                    db=db,
                )
            )
            activated = main_module.activate_model(imported.id, db=db)

        assert activated.id == imported.id
        assert activated.kind == MODEL_KIND
        assert activated.engine == ENGINE_NAME
        assert activated.status == "operational"
        assert activated.active is True
        assert activated.artifact_validated is True
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
