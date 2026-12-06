from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app import pipeline as pipeline_module
from backend.app.config import normalize_database_url
from backend.app.decisions import run_decision
from backend.app.forecasting import create_forecast_run, ensure_utc, floor_to_step
from backend.app.lstm_runtime import (
    ENGINE_NAME as LSTM_ENGINE_NAME,
    inspect_lstm_artifact,
    load_lstm_model,
)
from backend.app.main import _replace_route_waypoints
from backend.app.models import (
    Base,
    DecisionOption,
    ForecastValue,
    ModelVersion,
    Observation,
    ProviderConfig,
    Route,
    Station,
    Vessel,
    utc_now,
)
from backend.app.providers import (
    _insert_observation_if_new,
    _insert_observations_if_new,
    fetch_provider,
)
from backend.app.schemas import DecisionRequest, RouteWaypointInput
from backend.app.seed import seed_reference_data
from backend.app.supplemental import _merge_matrix


@pytest.fixture()
def session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        seed_reference_data(db)
        db.commit()
    try:
        yield factory
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.mark.parametrize("station_ids, expected", [
    ({"cd", "ct"}, {"cd", "ct", None}),
    (None, {"tc", "cd", "vn", "mt", "ct", None}),
])
def test_two_station_ingestion_skips_unneeded_fixed_station_providers(session_factory, monkeypatch, station_ids, expected):
    from types import SimpleNamespace
    from backend.app.models import PipelineRun
    from backend.app.providers import ingest_enabled_providers

    called = set()

    def fetch(provider, _stations, **_kwargs):
        called.add(provider.fixed_station_id)
        if station_ids is not None and provider.fixed_station_id == "vn":
            raise ValueError("Vam Nao is stale and must not be requested by the two-station pipeline")
        return SimpleNamespace(received=0, latest_observed_at=utc_now(), valid=[], rejected=[])

    monkeypatch.setattr("backend.app.providers.fetch_provider", fetch)
    with session_factory() as db:
        for provider in db.scalars(select(ProviderConfig)):
            provider.enabled = True
        db.add(ProviderConfig(id="generic-test", name="Generic connector", url="https://example.org/water", enabled=True))
        run = PipelineRun(id="two-station-ingest", trigger="pytest", started_at=utc_now(), status="running")
        db.add(run)
        db.commit()
        received, inserted, rejected, errors = ingest_enabled_providers(db, run, station_ids=station_ids)
        assert (received, inserted, rejected, errors) == (0, 0, 0, [])
        assert called == expected


def test_pipeline_forecast_and_shared_assumed_route_decision(session_factory, monkeypatch):
    from pathlib import Path
    monkeypatch.setattr("backend.app.survey_route.SURVEY_CONFIG", Path("__unconfigured_test_survey__.json"))
    monkeypatch.setattr(pipeline_module, "SessionLocal", session_factory)
    now = floor_to_step(utc_now())
    with session_factory() as db:
        vessel = db.get(Vessel, "v1")
        vessel.length_m, vessel.width_m = 60, 10
        station_ids = list(db.scalars(select(Station.id)))
        for station_index, station_id in enumerate(station_ids):
            for step in range(8):
                db.add(
                    Observation(
                        station_id=station_id,
                        observed_at=now - timedelta(minutes=(7 - step) * 15),
                        water_level_m=4.5 + station_index * 0.03 + step * 0.01,
                        quality_status="valid",
                        source="pytest",
                    )
                )
        db.commit()

    pipeline_run = pipeline_module.run_pipeline("pytest")
    assert pipeline_run.status == "completed"
    assert pipeline_run.forecasts_created == 1

    with session_factory() as db:
        assert db.scalar(select(ForecastValue).limit(1)) is not None
        start = now + timedelta(minutes=30)
        request = DecisionRequest(
            route_id="r1",
            vessel_id="v1",
            search_start_at=start,
            search_end_at=start + timedelta(minutes=1),
            step_minutes=240,
        )
        evaluated = run_decision(db, request)
        assert evaluated.status == "completed"
        assert evaluated.selected_departure_at is not None
        assert "sàng lọc nghiên cứu" in evaluated.explanation_json
        option = db.scalar(
            select(DecisionOption).where(DecisionOption.decision_run_id == evaluated.id)
        )
        assert option is not None
        checks = json.loads(option.checks_json)
        assert len(checks) == 12
        assert all(item["constraint_basis"] == "assumed_route" for item in checks)


def test_reference_inputs_are_complete_and_sourced(session_factory):
    expected_alerts = {
        "tc": (3.5, 4.0, 4.5),
        "cd": (3.0, 3.5, 4.0),
        "vn": (2.5, 2.9, 3.3),
        "mt": (1.6, 1.7, 1.8),
        "ct": (1.8, 1.9, 2.0),
    }
    with session_factory() as db:
        for station_id, levels in expected_alerts.items():
            station = db.get(Station, station_id)
            assert station is not None
            assert (
                station.warning_level_1_m,
                station.warning_level_2_m,
                station.warning_level_3_m,
            ) == levels
            assert "05-2020" in (station.warning_source_url or "")

        vessels = list(db.scalars(select(Vessel).where(Vessel.active.is_(True))))
        assert len(vessels) == 4
        assert all(item.configuration_basis == "published_reference" for item in vessels)
        assert all(item.minimum_under_keel_clearance_m == 0.3 for item in vessels)
        assert all(item.source_url for item in vessels)

        routes = list(db.scalars(select(Route).where(Route.active.is_(True))))
        assert len(routes) == 1
        assert routes[0].id == "r1"
        assert routes[0].origin == "Châu Đốc"
        assert routes[0].destination == "Cần Thơ"
        waypoints = [waypoint for route in routes for waypoint in route.waypoints]
        assert [(item.name, item.station_id) for item in waypoints] == [
            ("Châu Đốc", "cd"),
            ("Cần Thơ", "ct"),
        ]
        assert all(item.minimum_water_level_m is not None for item in waypoints)
        assert all(item.constraint_basis == "research_proxy" for item in waypoints)
        assert all(item.constraint_source for item in waypoints)
        assert all(item.bottom_elevation_m is None for item in waypoints)


def test_configurable_provider_normalizes_codes_units_and_time(session_factory, monkeypatch):
    class Response:
        def json(self):
            return {
                "payload": {
                    "rows": [
                        {
                            "site": {"code": "UPSTREAM_TC"},
                            "measured_at": "2026-08-24T12:00:00+07:00",
                            "level_cm": "245,0",
                        }
                    ]
                }
            }

    monkeypatch.setattr(
        "backend.app.providers._request",
        lambda _provider, **_kwargs: Response(),
    )
    provider = ProviderConfig(
        id="pytest-provider",
        name="Pytest provider",
        url="https://example.invalid/water-level",
        response_format="json",
        records_path="payload.rows",
        station_code_field="site.code",
        timestamp_field="measured_at",
        water_level_field="level_cm",
        water_level_unit="cm",
        station_mapping_json=json.dumps({"UPSTREAM_TC": "tc"}),
    )
    with session_factory() as db:
        stations = list(db.scalars(select(Station)))
        result = fetch_provider(provider, stations)

    assert result.received == 1
    assert result.valid[0].station_id == "tc"
    assert result.valid[0].water_level_m == pytest.approx(2.45)
    assert result.valid[0].observed_at.utcoffset() == timedelta(0)


def test_highcharts_provider_uses_fixed_station_and_epoch_milliseconds(
    session_factory, monkeypatch
):
    class Response:
        def json(self):
            return {
                "series": [
                    {
                        "unit": "m",
                        "data": [
                            [1_787_580_000_000, 2.40],
                            [1_787_580_900_000, 2.45],
                        ],
                    }
                ]
            }

    monkeypatch.setattr(
        "backend.app.providers._request",
        lambda _provider, **_kwargs: Response(),
    )
    provider = ProviderConfig(
        id="pytest-highcharts",
        name="Pytest Highcharts",
        url="https://example.invalid/highcharts",
        response_format="json",
        records_path="series.0.data",
        fixed_station_id="tc",
        timestamp_field="0",
        water_level_field="1",
        water_level_unit="m",
        source_timezone="UTC",
    )
    with session_factory() as db:
        stations = list(db.scalars(select(Station)))
        cutoff = datetime.fromtimestamp(1_787_580_000, tz=timezone.utc)
        result = fetch_provider(provider, stations, {"tc": cutoff})

    assert result.received == 2
    assert len(result.valid) == 1
    assert result.valid[0].station_id == "tc"
    assert result.valid[0].water_level_m == pytest.approx(2.45)
    assert result.valid[0].observed_at.isoformat() == "2026-08-24T14:15:00+00:00"


def test_route_waypoints_can_be_reconfigured_without_unique_conflict(session_factory):
    with session_factory() as db:
        route = db.get(Route, "r1")
        assert route is not None
        payload = [
            RouteWaypointInput(
                sequence=item.sequence,
                name=item.name,
                latitude=item.latitude,
                longitude=item.longitude,
                cumulative_distance_km=item.cumulative_distance_km,
                station_id=item.station_id,
                bottom_elevation_m=item.bottom_elevation_m,
                minimum_water_level_m=1.5,
                minimum_clearance_m=0.3,
            )
            for item in route.waypoints
        ]
        _replace_route_waypoints(db, route, payload)
        db.commit()
        assert len(route.waypoints) == len(payload)
        assert all(item.minimum_water_level_m == 1.5 for item in route.waypoints)
        assert all(item.constraint_basis == "operator_input" for item in route.waypoints)


def test_neon_database_urls_use_psycopg3_dialect():
    assert normalize_database_url("postgres://user:secret@host/db") == (
        "postgresql+psycopg://user:secret@host/db"
    )
    assert normalize_database_url("postgresql://user:secret@host/db") == (
        "postgresql+psycopg://user:secret@host/db"
    )


def test_observation_ingest_is_idempotent(session_factory):
    observed_at = floor_to_step(utc_now())
    values = {
        "station_id": "tc",
        "observed_at": observed_at,
        "water_level_m": 2.45,
        "quality_status": "valid",
        "source": "pytest-provider",
    }
    with session_factory() as db:
        assert _insert_observation_if_new(db, values) is True
        assert _insert_observation_if_new(db, values) is False
        db.commit()
        observations = list(
            db.scalars(
                select(Observation).where(
                    Observation.station_id == "tc",
                    Observation.observed_at == observed_at,
                )
            )
        )
        assert len(observations) == 1


def test_observation_batch_insert_ignores_duplicate_points(session_factory):
    observed_at = floor_to_step(utc_now())
    rows = [
        {
            "station_id": "tc",
            "observed_at": observed_at + timedelta(minutes=index * 15),
            "water_level_m": 2.4 + index * 0.01,
            "quality_status": "valid",
            "source": "pytest-batch",
        }
        for index in range(3)
    ]
    rows.append(dict(rows[1]))
    with session_factory() as db:
        assert _insert_observations_if_new(db, rows, batch_size=2) == 3
        assert _insert_observations_if_new(db, rows, batch_size=2) == 0
        db.commit()
        assert len(list(db.scalars(select(Observation)))) == 3


def test_supplemental_overlay_keeps_valid_history_when_nrt_value_is_missing():
    timestamps, values = _merge_matrix(
        np.asarray([100, 200], dtype=np.int64),
        np.asarray([[1.0, 2.0], [3.0, 4.0]], dtype=np.float32),
        np.asarray([200, 300], dtype=np.int64),
        np.asarray([[np.nan, 4.5], [5.0, np.nan]], dtype=np.float32),
    )

    assert timestamps.tolist() == [100, 200, 300]
    assert values[1].tolist() == pytest.approx([3.0, 4.5])
    assert values[2, 0] == pytest.approx(5.0)
    assert np.isnan(values[2, 1])


def _lstm_artifact_path() -> Path:
    return Path(__file__).resolve().parents[2] / "lstm_5stations_artifacts.zip"


def test_lstm_artifact_matches_supported_runtime_contract():
    artifact = _lstm_artifact_path()
    manifest = inspect_lstm_artifact(artifact)
    assert manifest["engine"] == LSTM_ENGINE_NAME
    assert manifest["input_window_steps"] == 288
    assert manifest["forecast_horizon_steps"] == 96
    assert manifest["station_order"] == [
        "TAN_CHAU",
        "CHAU_DOC",
        "VAM_NAO",
        "MY_THUAN",
        "CAN_THO",
    ]
    assert manifest["benchmark_test"]["overall"]["rmse_m"] == pytest.approx(
        0.12014636397
    )
    runtime = load_lstm_model(artifact)
    forecast = runtime.predict(np.tile(runtime.means, (288, 1)))
    assert forecast.shape == (96, 5)
    assert np.isfinite(forecast).all()


def test_lstm_artifact_accepts_sequential_serialization_of_supported_contract():
    """Sequential is accepted only when the fixed five-layer contract matches."""

    with zipfile.ZipFile(_lstm_artifact_path()) as outer:
        members = {item.filename: outer.read(item) for item in outer.infolist()}
    with zipfile.ZipFile(io.BytesIO(members["best_lstm_5stations.keras"])) as keras:
        keras_members = {item.filename: keras.read(item) for item in keras.infolist()}

    config = json.loads(keras_members["config.json"])
    config["class_name"] = "Sequential"
    keras_members["config.json"] = json.dumps(config).encode("utf-8")
    keras_buffer = io.BytesIO()
    with zipfile.ZipFile(keras_buffer, "w", zipfile.ZIP_DEFLATED) as keras:
        for name, payload in keras_members.items():
            keras.writestr(name, payload)
    members["best_lstm_5stations.keras"] = keras_buffer.getvalue()

    artifact_buffer = io.BytesIO()
    with zipfile.ZipFile(artifact_buffer, "w", zipfile.ZIP_DEFLATED) as artifact:
        for name, payload in members.items():
            artifact.writestr(name, payload)

    manifest = inspect_lstm_artifact(artifact_buffer.getvalue())
    assert manifest["architecture"]["model_class"] == "Sequential"


@pytest.mark.parametrize("legacy_windows_path", [False, True])
def test_lstm_model_runs_synchronized_five_station_forecast(session_factory, legacy_windows_path):
    now = floor_to_step(utc_now())
    with session_factory() as db:
        baseline = db.get(ModelVersion, "baseline_temporal_v1")
        assert baseline is not None
        baseline.active = False
        db.add(
            ModelVersion(
                id="pytest-lstm-v1",
                name="Pytest five-station LSTM",
                kind="TEMPORAL",
                version="1.0.0",
                engine=LSTM_ENGINE_NAME,
                status="operational",
                active=True,
                artifact_path=(
                    r"Z:\old-app\backend\data\models\pytest-lstm-v1.zip"
                    if legacy_windows_path else str(_lstm_artifact_path())
                ),
                manifest_json=json.dumps(inspect_lstm_artifact(_lstm_artifact_path())),
                dataset_version="1.0.0",
                input_window_steps=288,
                forecast_horizon_steps=96,
                time_step_minutes=15,
            )
        )
        for station_index, station_id in enumerate(("tc", "cd", "vn", "mt", "ct")):
            for step in range(288):
                db.add(
                    Observation(
                        station_id=station_id,
                        observed_at=now - timedelta(minutes=(287 - step) * 15),
                        water_level_m=1.0 + station_index * 0.1 + step * 0.0005,
                        quality_status="valid",
                        source="pytest-lstm",
                    )
                )
        db.commit()

        run = create_forecast_run(db, generated_at=now)
        values = list(
            db.scalars(
                select(ForecastValue).where(ForecastValue.forecast_run_id == run.id)
            )
        )

    assert run.status == "completed"
    assert run.model_id == "pytest-lstm-v1"
    assert run.input_observation_count == 288 * 5
    assert run.data_cutoff_at is not None
    assert ensure_utc(run.data_cutoff_at) == now
    assert len(values) == 96 * 5
    assert ensure_utc(min(value.target_at for value in values)) == now + timedelta(minutes=15)
    assert all(value.lower_bound_m < value.upper_bound_m for value in values)
