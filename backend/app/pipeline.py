from __future__ import annotations

import threading
import traceback
import uuid
from datetime import datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .database import SessionLocal
from .forecasting import create_forecast_run, ensure_utc, evaluate_due_forecasts
from .gnn_artifact import ENGINE_NAME as GNN_ENGINE_NAME, MODEL_KIND as GNN_MODEL_KIND
from .forecast_scopes import monitoring_model, simulation_model
from .models import ModelVersion, PipelineLease, PipelineRun, utc_now
from .providers import ingest_enabled_providers
from .supplemental import maybe_refresh_supplemental


_pipeline_lock = threading.Lock()
_LEASE_NAME = "water-level-forecast-pipeline"
_LEASE_DURATION = timedelta(hours=2)


def _acquire_database_lease(owner_id: str) -> bool:
    with SessionLocal() as db:
        dialect = db.get_bind().dialect.name
        values = {"name": _LEASE_NAME}
        if dialect == "postgresql":
            db.execute(
                postgresql_insert(PipelineLease)
                .values(**values)
                .on_conflict_do_nothing(index_elements=["name"])
            )
        elif dialect == "sqlite":
            db.execute(
                sqlite_insert(PipelineLease)
                .values(**values)
                .on_conflict_do_nothing(index_elements=["name"])
            )
        elif not db.get(PipelineLease, _LEASE_NAME):
            db.add(PipelineLease(**values))
        db.commit()

        now = utc_now()
        acquired = db.scalar(
            update(PipelineLease)
            .where(
                PipelineLease.name == _LEASE_NAME,
                or_(
                    PipelineLease.expires_at.is_(None),
                    PipelineLease.expires_at < now,
                    PipelineLease.owner_id == owner_id,
                ),
            )
            .values(
                owner_id=owner_id,
                acquired_at=now,
                expires_at=now + _LEASE_DURATION,
            )
            .returning(PipelineLease.name)
        )
        db.commit()
        return acquired is not None


def _release_database_lease(owner_id: str) -> None:
    with SessionLocal() as db:
        db.execute(
            update(PipelineLease)
            .where(
                PipelineLease.name == _LEASE_NAME,
                PipelineLease.owner_id == owner_id,
            )
            .values(owner_id=None, expires_at=utc_now())
        )
        db.commit()


def run_pipeline(
    trigger: str = "manual", scheduled_for: datetime | None = None
) -> PipelineRun:
    if not _pipeline_lock.acquire(blocking=False):
        raise RuntimeError("A pipeline run is already in progress")

    lease_owner = uuid.uuid4().hex
    try:
        if not _acquire_database_lease(lease_owner):
            raise RuntimeError(
                "A pipeline run is already in progress on another application instance"
            )
    except Exception:
        _pipeline_lock.release()
        raise

    db: Session = SessionLocal()
    run = PipelineRun(
        id=uuid.uuid4().hex,
        trigger=trigger,
        scheduled_for=ensure_utc(scheduled_for) if scheduled_for else None,
        started_at=utc_now(),
        status="running",
    )
    try:
        db.add(run)
        db.commit()
        # Monitoring always ingests every enabled gauge, independently of the route model.
        received, inserted, rejected, provider_errors = ingest_enabled_providers(db, run)
        run.observations_received = received
        run.observations_inserted = inserted
        run.observations_rejected = rejected

        # Rain/tide are refreshed on their own slower cadence only while the
        # GNN-LSTM runtime is active. A source outage is recorded by the
        # supplemental service; inference then uses the trained missing masks.
        joint_model_active = db.scalar(
            select(ModelVersion.id).where(
                ModelVersion.kind == GNN_MODEL_KIND,
                ModelVersion.engine == GNN_ENGINE_NAME,
                ModelVersion.active.is_(True),
                ModelVersion.status == "operational",
            )
        )
        if joint_model_active:
            maybe_refresh_supplemental()

        evaluated_count = evaluate_due_forecasts(db)
        messages = [*provider_errors]
        forecasts = []
        seen_models = set()
        monitoring_run_id = None
        origin = utc_now()
        for scope, model in (("monitoring", monitoring_model(db)), ("simulation", simulation_model(db))):
            if model is None:
                messages.append(f"{scope}: no operational model selected")
                continue
            if model.id in seen_models:
                continue
            seen_models.add(model.id)
            try:
                forecast = create_forecast_run(db, generated_at=origin, model=model)
                forecasts.append(forecast)
                if scope == "monitoring":
                    monitoring_run_id = forecast.id
                if forecast.error_message:
                    messages.append(f"{scope}: {forecast.error_message}")
            except Exception as exc:
                db.rollback()
                messages.append(f"{scope}: {exc}")
        run.forecast_run_id = monitoring_run_id
        run.observations_received, run.observations_inserted, run.observations_rejected = received, inserted, rejected
        run.forecasts_evaluated = evaluated_count
        run.forecasts_created = sum(f.status in {"completed", "partial"} for f in forecasts)
        run.status = ("completed" if forecasts and all(f.status == "completed" for f in forecasts) and not messages
                      else "partial" if run.forecasts_created else "skipped")
        run.error_message = "; ".join(messages) or None
        run.finished_at = utc_now()
        db.commit()
        db.refresh(run)
        return run
    except Exception as exc:
        db.rollback()
        persisted_run = db.get(PipelineRun, run.id)
        if persisted_run:
            persisted_run.status = "failed"
            persisted_run.error_message = f"{exc}\n{traceback.format_exc(limit=8)}"
            persisted_run.finished_at = utc_now()
            db.commit()
            db.refresh(persisted_run)
        raise
    finally:
        db.close()
        try:
            _release_database_lease(lease_owner)
        except Exception:
            # The lease has a finite expiry, so a transient release failure
            # cannot block the pipeline permanently.
            pass
        _pipeline_lock.release()
