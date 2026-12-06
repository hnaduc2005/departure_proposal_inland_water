from datetime import timedelta
import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app import pipeline
from backend.app.forecast_scopes import monitoring_model, simulation_model
from backend.app.journey_context import latest_shared_forecast, latest_simulation_forecast
from backend.app.models import Base, ModelVersion, ForecastRun, utc_now
from backend.app.seed import seed_reference_data


@pytest.fixture
def factory():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        seed_reference_data(db)
        db.add(ModelVersion(id='route-two', name='Route two gauges', kind='SPATIOTEMPORAL',
            engine='lstm2_tidal_route_v1', version='1', active=True, status='operational'))
        db.commit()
    yield factory
    engine.dispose()


def test_latest_runs_and_model_selection_are_independent(factory):
    with factory() as db:
        now = utc_now()
        db.add_all([
            ForecastRun(id='five', model_id='baseline_temporal_v1', generated_at=now, status='completed', horizon_hours=24),
            ForecastRun(id='two', model_id='route-two', generated_at=now+timedelta(seconds=1), status='completed', horizon_hours=24),
        ])
        db.commit()
        assert monitoring_model(db).id == 'baseline_temporal_v1'
        assert simulation_model(db).id == 'route-two'
        assert latest_shared_forecast(db).id == 'five'
        assert latest_simulation_forecast(db).id == 'two'
        db.get(ModelVersion, 'route-two').active = False
        db.commit()
        assert simulation_model(db) is None  # Never substitute the five-station model.
        assert latest_shared_forecast(db).id == 'five'


@pytest.mark.parametrize('monitoring_status', ['completed', 'skipped', 'exception'])
def test_pipeline_always_ingests_all_stations_and_runs_both_scopes(factory, monkeypatch, monitoring_status):
    monkeypatch.setattr(pipeline, 'SessionLocal', factory)
    monkeypatch.setattr(pipeline, '_acquire_database_lease', lambda owner: True)
    monkeypatch.setattr(pipeline, '_release_database_lease', lambda owner: None)
    monkeypatch.setattr(pipeline, 'evaluate_due_forecasts', lambda db: 7)
    calls = []

    def ingest(db, run, **kwargs):
        assert not kwargs.get('station_ids'), 'Pipeline must not restrict ingestion to simulation gauges.'
        return 500, 5, 0, []

    def forecast(db, generated_at=None, model=None):
        calls.append((model.id, generated_at))
        if model.id == 'baseline_temporal_v1' and monitoring_status == 'exception':
            raise ValueError('Missing fresh Vam Nao observations')
        status = monitoring_status if model.id == 'baseline_temporal_v1' else 'completed'
        run = ForecastRun(id=model.id+'-run', model_id=model.id, generated_at=generated_at,
            status=status, horizon_hours=24, diagnostics_json=json.dumps({'model_id': model.id}),
            error_message='Missing fresh Vam Nao observations' if status == 'skipped' else None)
        db.add(run)
        db.commit()
        return run

    monkeypatch.setattr(pipeline, 'ingest_enabled_providers', ingest)
    monkeypatch.setattr(pipeline, 'create_forecast_run', forecast)
    run = pipeline.run_pipeline('pytest')
    assert [model for model, _ in calls] == ['baseline_temporal_v1', 'route-two']
    assert calls[0][1] == calls[1][1]
    assert (run.observations_received, run.observations_inserted, run.forecasts_evaluated) == (500, 5, 7)
    assert run.status == ('completed' if monitoring_status == 'completed' else 'partial')
    assert run.forecasts_created == (2 if monitoring_status == 'completed' else 1)
    if monitoring_status != 'exception':
        assert run.forecast_run_id == 'baseline_temporal_v1-run'
    with factory() as db:
        assert latest_simulation_forecast(db).id == 'route-two-run'
