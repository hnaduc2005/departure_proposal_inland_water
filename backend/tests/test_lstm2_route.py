from datetime import datetime, timedelta, timezone
from dataclasses import replace
import asyncio
import io
import json
from pathlib import Path
import zipfile

import numpy as np
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.app import main
from backend.app.config import config
from backend.app.data_policy import enforce_core_model_policy
from backend.app.forecasting import create_forecast_run
from backend.app.journey_context import ForecastSnapshot, simulation_route
from backend.app.lstm2_route_runtime import ENGINE_NAME, RouteTidalField, inspect_hybrid_artifact, load_hybrid_model
from backend.app.models import Base, ModelVersion, Observation, ForecastValue, SpatialForecast
from backend.app.seed import seed_reference_data
from backend.tests.test_gnn_artifact import _request_with_zip_body

ROOT = Path(__file__).resolve().parents[2]
ARTIFACT = ROOT / "outputs/lstm2_tidal_route_v1.zip"


@pytest.fixture(scope="module")
def runtime():
    if not ARTIFACT.exists():
        pytest.skip("Build the hybrid artifact from the supplied trained model first")
    return load_hybrid_model(ARTIFACT)


def test_phase_interpolation_preserves_anchors_and_is_not_distance_only():
    payload = {"schema_version": "route_tidal_v1", "route_id": "r1",
        "geometry_latlon": [[10.7, 105.1], [10.1, 105.8]], "epoch_utc": "2020-01-01T00:00:00+00:00",
        "fit_end_utc": "2024-01-01T00:00:00+00:00", "omega_rad_hour": [2*np.pi/12],
        "amplitude_m": [[1.], [1.]], "phase_rad": [[0.], [np.pi/2]]}
    field = RouteTidalField(payload)
    at = datetime(2026, 11, 20, tzinfo=timezone.utc)
    left, right = (2., 1.8, 2.2), (1., .7, 1.3)
    assert field.reading(0, at, left, right)["predicted"] == pytest.approx(left[0])
    assert field.reading(field.length_km, at, left, right)["predicted"] == pytest.approx(right[0])
    middle = field.reading(field.length_km/2, at, left, right)
    assert abs(middle["predicted"] - 1.5) > .1
    assert middle["lower"] <= 1.25 <= middle["upper"]
    assert middle["lower"] < middle["predicted"] < middle["upper"]
    with pytest.raises(ValueError, match="outside"):
        field.reading(-1, at, left, right)
    assert field.project(0., 0.) is None


def test_real_trained_network_matches_saved_keras_output(runtime):
    with zipfile.ZipFile(ROOT/"preprocessed_2stations.zip") as z:
        data = np.load(io.BytesIO(z.read("lstm2_preprocessed.npz")), allow_pickle=False)
        with zipfile.ZipFile(ROOT/"outputs/lstm_2stations_model.zip") as trained:
            saved = np.load(io.BytesIO(trained.read("test_predictions.npz")), allow_pickle=False)
            for index in [0, len(saved["prediction_m"])-1]:
                end = int(np.searchsorted(data["timestamps_utc_ns"], saved["forecast_origin_utc_ns"][index]))
                prediction = runtime.predict(data["levels_m"][end-287:end+1])
                np.testing.assert_allclose(prediction, saved["prediction_m"][index], atol=2e-5, rtol=0)
    with pytest.raises(ValueError, match="finite"):
        runtime.predict(np.full((288, 2), np.nan))


def test_tampered_package_is_rejected(runtime):
    buffer = io.BytesIO()
    with zipfile.ZipFile(ARTIFACT) as original, zipfile.ZipFile(buffer, "w") as changed:
        for name in original.namelist():
            changed.writestr(name, original.read(name) + (b" " if name == "route_field.json" else b""))
    with pytest.raises(ValueError, match="Checksum"):
        inspect_hybrid_artifact(buffer.getvalue())
    manifest = runtime.manifest
    assert datetime.fromisoformat(runtime.field.payload["fit_end_utc"]) < datetime.fromisoformat(manifest["calibration_start_utc"])
    assert manifest["temporal_weights_retrained"] is False


def test_import_switch_forecast_and_snapshot_keep_both_runtimes(runtime, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "MODEL_DIR", tmp_path)
    monkeypatch.setattr("backend.app.model_artifacts.MODEL_DIR", tmp_path)
    # No workstation survey is required for forecasting contract tests.
    monkeypatch.setattr("backend.app.survey_route.SURVEY_CONFIG", tmp_path/"absent.json")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        seed_reference_data(db)
        imported = asyncio.run(main.import_model(_request_with_zip_body(ARTIFACT.read_bytes()),
            name="LSTM2 + nội suy", kind="HYBRID", version="1.0.0", db=db))
        now = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)
        original = db.get(ModelVersion, "baseline_temporal_v1")
        main.activate_model(imported.id, db)
        assert original.active  # Monitoring and route runtimes stay selected independently.
        for station_id in ("tc", "cd", "vn", "mt", "ct"):
            for step in range(288):
                db.add(Observation(station_id=station_id, observed_at=now-timedelta(minutes=15*(287-step)),
                    water_level_m=1.+.2*np.sin(step/8), quality_status="valid", source="test"))
        db.commit()
        monitoring = create_forecast_run(db, now, 24)
        monitoring_values = list(db.scalars(select(ForecastValue).where(ForecastValue.forecast_run_id == monitoring.id)))
        assert {v.station_id for v in monitoring_values} == {"tc", "cd", "vn", "mt", "ct"}
        monitoring_snapshot = ForecastSnapshot(db, monitoring, now=now)
        assert monitoring_snapshot.issue is None
        assert len(monitoring_snapshot.metadata['sourceStations']) == 5
        forecast = create_forecast_run(db, now, 24, model=db.get(ModelVersion, imported.id))
        assert forecast.status == "completed", forecast.error_message
        values = list(db.scalars(select(ForecastValue).where(ForecastValue.forecast_run_id == forecast.id)))
        assert len(values) == 192 and {v.station_id for v in values} == {"cd", "ct"}
        snapshot = ForecastSnapshot(db, forecast, now=now)
        assert snapshot.issue is None
        assert snapshot.metadata["sourceStations"] == ["Châu Đốc", "Cần Thơ"]
        assert ForecastSnapshot(db, monitoring, now=now).issue is None
        at = now+timedelta(hours=1)
        position = len(runtime.field.xy)//2
        node = {"latitude": runtime.field.payload["geometry_latlon"][position][0],
                "longitude": runtime.field.payload["geometry_latlon"][position][1]}
        reading = snapshot.reading(node, at)
        assert reading["lower"] < reading["predicted"] < reading["upper"]
        # A snapshot freezes interpolation coefficients rather than reloading a
        # newly selected artifact or depending on a mutable interpolation cache.
        expected = dict(reading)
        main.activate_model(original.id, db)
        main.activate_model(imported.id, db)
        enforce_core_model_policy(db)
        assert original.active and db.get(ModelVersion, imported.id).active
        assert snapshot.reading(node, at) == expected
        assert ForecastSnapshot(db, forecast, now=now).reading(node, at) == expected
        assert (tmp_path/f"{imported.id}.zip").exists()
        assert db.get(ModelVersion, original.id) is not None
        # Test the retained joint runtime's activation path as well.
        db.add(ModelVersion(id="legacy-joint", name="Retained GNN", kind="SPATIOTEMPORAL", version="1",
            engine="torch_gnn_lstm_v1", active=False, status="operational", artifact_path="legacy.zip"))
        (tmp_path/"legacy-joint.zip").write_bytes(b"preserved")
        monkeypatch.setattr(main, "core_model_allowed", lambda engine: True)
        monkeypatch.setattr(main, "load_gnn_lstm_model", lambda path: object())
        main.activate_model("legacy-joint", db)
        assert db.get(ModelVersion, "legacy-joint").active and db.get(ModelVersion, imported.id).active
        main.activate_model(imported.id, db)
        assert db.get(ModelVersion, "legacy-joint").active
        assert (tmp_path/"legacy-joint.zip").read_bytes() == b"preserved"
    engine.dispose()


def test_core_policy_does_not_reactivate_inactive_temporal(monkeypatch):
    monkeypatch.setattr("backend.app.data_policy.config", replace(config, core_data_only=True))
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        seed_reference_data(db)
        db.get(ModelVersion, "baseline_temporal_v1").active = False
        db.add(ModelVersion(id="hybrid", name="Hybrid", engine=ENGINE_NAME, kind="SPATIOTEMPORAL",
                            version="1", status="operational", active=True))
        enforce_core_model_policy(db)
        assert not db.get(ModelVersion, "baseline_temporal_v1").active
        assert db.get(ModelVersion, "hybrid").active
    engine.dispose()
