from __future__ import annotations

import asyncio
import json
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session, selectinload

from .config import MODEL_DIR, config
from .bathymetry_api import router as bathymetry_router
from .model_artifacts import resolve_model_artifact
from .database import SessionLocal, create_schema, engine, get_db, require_schema
from .decisions import evaluate_departures, run_decision
from .forecasting import ensure_utc
from .gnn_artifact import (
    ENGINE_NAME as GNN_ENGINE_NAME,
    MODEL_KIND as GNN_MODEL_KIND,
    GnnArtifactError,
    inspect_gnn_artifact,
)
from .route_gnn_artifact import (
    ENGINE_NAME as ROUTE_GNN_ENGINE_NAME,
    RouteGnnArtifactError,
    inspect_route_gnn_artifact,
)
from .route_gnn_runtime import RouteGnnRuntimeError, load_route_gnn_model
from .gnn_runtime import GnnRuntimeError, load_gnn_lstm_model
from .lstm_runtime import (
    ENGINE_NAME as LSTM_ENGINE_NAME,
    LstmArtifactError,
    inspect_lstm_artifact,
    load_lstm_model,
)
from .lstm2_route_runtime import (
    ENGINE_NAME as HYBRID_ENGINE_NAME, inspect_hybrid_artifact, load_hybrid_model,
    required_station_ids,
)
from .models import (
    DecisionOption,
    DecisionRun,
    ForecastRun,
    ForecastValue,
    ModelMetric,
    ModelVersion,
    Observation,
    PipelineRun,
    ProviderConfig,
    RiverEdge,
    RiverNode,
    Route,
    RouteWaypoint,
    SpatialForecast,
    Station,
    SystemSetting,
    Vessel,
    utc_now,
)
from .pipeline import run_pipeline
from .providers import (
    insert_manual_observation,
    slugify,
    test_provider,
)
from .schemas import (
    DashboardOut,
    DecisionOptionOut,
    DecisionRequest,
    SimulationDecisionRequest,
    DecisionRunOut,
    ForecastRunOut,
    ForecastValueOut,
    MetricOut,
    ModelOut,
    ObservationCreate,
    ObservationOut,
    PipelineRunOut,
    PipelineStatusOut,
    ProviderConfigCreate,
    ProviderConfigOut,
    ProviderConfigUpdate,
    ProviderTestResult,
    RouteCreate,
    RouteOut,
    RouteUpdate,
    StationOut,
    SystemSettingsOut,
    SystemSettingsUpdate,
    VesselCreate,
    VesselOut,
    VesselUpdate,
)
from .scheduler import scheduler
from .journey_simulation_api import forecast_router as journey_forecast_router
from .journey_simulation_api import route_router as journey_route_router
from .journey_simulation_api import router as journey_simulation_router
from .seed import (
    OPERATIONAL_CORRIDOR_ROUTE_ID,
    seed_reference_data,
    seed_river_network,
)
from .supplemental import supplemental_status
from .data_policy import CORE_ENGINES, POLICY_REASON, core_model_allowed, enforce_core_model_policy, policy_summary
from .journey_context import ForecastSnapshot, JourneyContext, latest_shared_forecast, latest_simulation_forecast, active_forecast_model


@asynccontextmanager
async def lifespan(_app: FastAPI):
    create_schema()
    require_schema()
    with SessionLocal() as db:
        try:
            if db.bind and db.bind.dialect.name == "postgresql":
                db.execute(
                    text("SELECT pg_advisory_xact_lock(:lock_id)"),
                    {"lock_id": 202608240001},
                )
            seed_reference_data(db)
            enforce_core_model_policy(db)
            if config.bootstrap_network:
                seed_river_network(db)
            db.commit()
        except Exception:
            db.rollback()
            raise
    await scheduler.start()
    try:
        yield
    finally:
        await scheduler.stop()


app = FastAPI(
    title=config.app_name,
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(config.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(journey_simulation_router)
app.include_router(journey_route_router)
app.include_router(journey_forecast_router)
app.include_router(bathymetry_router)


def _provider_out(provider: ProviderConfig) -> ProviderConfigOut:
    return ProviderConfigOut(
        id=provider.id,
        name=provider.name,
        enabled=provider.enabled,
        url=provider.url,
        method=provider.method,
        response_format=provider.response_format,
        records_path=provider.records_path,
        station_code_field=provider.station_code_field,
        timestamp_field=provider.timestamp_field,
        water_level_field=provider.water_level_field,
        timestamp_format=provider.timestamp_format,
        source_timezone=provider.source_timezone,
        water_level_unit=provider.water_level_unit,
        query_params=json.loads(provider.query_params_json or "{}"),
        headers=json.loads(provider.headers_json or "{}"),
        station_mapping=json.loads(provider.station_mapping_json or "{}"),
        fixed_station_id=provider.fixed_station_id,
        auth_header_name=provider.auth_header_name,
        auth_env_var=provider.auth_env_var,
        timeout_seconds=provider.timeout_seconds,
        verify_tls=provider.verify_tls,
        last_test_at=provider.last_test_at,
        last_test_status=provider.last_test_status,
        last_error=provider.last_error,
        secret_configured=bool(
            provider.auth_env_var and __import__("os").getenv(provider.auth_env_var)
        ),
    )


def _apply_provider_payload(provider: ProviderConfig, payload: ProviderConfigUpdate | ProviderConfigCreate) -> None:
    values = payload.model_dump(exclude={"id", "query_params", "headers", "station_mapping"})
    for key, value in values.items():
        setattr(provider, key, value)
    provider.query_params_json = json.dumps(payload.query_params, ensure_ascii=False)
    provider.headers_json = json.dumps(payload.headers, ensure_ascii=False)
    provider.station_mapping_json = json.dumps(payload.station_mapping, ensure_ascii=False)


def _station_out(db: Session, station: Station) -> StationOut:
    recent = list(
        db.scalars(
            select(Observation)
            .where(
                Observation.station_id == station.id,
                Observation.quality_status == "valid",
            )
            .order_by(Observation.observed_at.desc())
            .limit(2)
        )
    )
    current = recent[0].water_level_m if recent else None
    previous = recent[1].water_level_m if len(recent) > 1 else None
    trend = "unknown"
    if current is not None and previous is not None:
        delta = current - previous
        trend = "rising" if delta > 0.01 else "falling" if delta < -0.01 else "stable"
    station_status = "unknown"
    if current is not None:
        if station.warning_level_3_m is not None and current >= station.warning_level_3_m:
            station_status = "high_risk"
        elif station.warning_level_1_m is not None and current >= station.warning_level_1_m:
            station_status = "warning"
        else:
            station_status = "normal"
    return StationOut(
        **{
            key: getattr(station, key)
            for key in (
                "id", "code", "name", "river", "latitude", "longitude",
                "warning_level_1_m", "warning_level_2_m", "warning_level_3_m",
                "warning_source_url", "warning_source_note", "active",
            )
        },
        current_level_m=current,
        previous_level_m=previous,
        observed_at=recent[0].observed_at if recent else None,
        trend=trend,
        status=station_status,
    )


def _forecast_out(db: Session, run: ForecastRun, include_values: bool = True) -> ForecastRunOut:
    snapshot = ForecastSnapshot(db, run)
    values: list[ForecastValueOut] = []
    if include_values:
        records = list(
            db.scalars(
                select(ForecastValue)
                .where(ForecastValue.forecast_run_id == run.id)
                .order_by(ForecastValue.target_at, ForecastValue.station_id)
            )
        )
        values = [ForecastValueOut.model_validate(item) for item in records]
        for value in values:
            value.target_at = ensure_utc(value.target_at)
    return ForecastRunOut(
        id=run.id,
        model_id=run.model_id,
        generated_at=ensure_utc(run.generated_at),
        data_cutoff_at=ensure_utc(run.data_cutoff_at) if run.data_cutoff_at else None,
        horizon_hours=run.horizon_hours,
        input_observation_count=run.input_observation_count,
        status=run.status,
        error_message=run.error_message,
        diagnostics=json.loads(run.diagnostics_json or "{}"),
        values=values,
        model_name=snapshot.metadata["modelName"], model_version=snapshot.metadata["modelVersion"],
        engine=snapshot.metadata["engine"], forecast_start_at=snapshot.start, forecast_end_at=snapshot.end,
        available=snapshot.issue is None, unavailable_reason=snapshot.issue,
        mode=snapshot.metadata["mode"], computed_at=snapshot.metadata["computedAt"],
    )


def _decision_out(db: Session, run: DecisionRun, options: list[DecisionOption] | None = None,
                  comparison: datetime | None = None) -> DecisionRunOut:
    forecast = db.get(ForecastRun, run.forecast_run_id) if run.forecast_run_id else None
    if options is None:
        options = list(db.scalars(
            select(DecisionOption)
            .where(DecisionOption.decision_run_id == run.id)
            .order_by(DecisionOption.rank.is_(None), DecisionOption.rank, DecisionOption.departure_at)
        ))
    else:
        options = sorted(options, key=lambda row: (row.rank is None, row.rank or 0, row.departure_at))
    return DecisionRunOut(
        id=run.id,
        route_id=run.route_id,
        vessel_id=run.vessel_id,
        forecast_run_id=run.forecast_run_id,
        requested_at=ensure_utc(run.requested_at),
        status=run.status,
        selected_departure_at=ensure_utc(run.selected_departure_at) if run.selected_departure_at else None,
        selected_eta_at=ensure_utc(run.selected_eta_at) if run.selected_eta_at else None,
        comparison_departure_at=comparison,
        explanations=json.loads(run.explanation_json or "[]"),
        options=[
            DecisionOptionOut(
                rank=item.rank,
                departure_at=ensure_utc(item.departure_at),
                eta_at=ensure_utc(item.eta_at),
                duration_minutes=item.duration_minutes,
                feasible=item.feasible,
                status=item.status,
                score=item.score,
                minimum_safety_margin_m=item.minimum_safety_margin_m,
                bottleneck_name=item.bottleneck_name,
                rejection_reason=item.rejection_reason,
                checks=json.loads(item.checks_json or "[]"),
            )
            for item in options
        ],
        error_message=run.error_message,
        forecast=_forecast_out(db, forecast, include_values=False) if forecast else None,
    )


@app.get(f"{config.api_prefix}/health")
def health(db: Session = Depends(get_db)) -> dict[str, Any]:
    database_ready = db.scalar(select(1)) == 1
    return {
        "status": "ok",
        "time": utc_now(),
        "database": "ok" if database_ready else "unavailable",
        "database_backend": engine.dialect.name,
        "scheduler_running": scheduler.running,
    }


@app.get(f"{config.api_prefix}/readiness")
def readiness(response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Report whether the complete ingest-to-forecast path is operational."""

    now = utc_now()
    reasons: list[str] = []
    selected_model = active_forecast_model(db)
    required_stations = set(required_station_ids(selected_model))
    station_rows = list(
        db.execute(
            select(Station.id, Station.name, func.max(Observation.observed_at))
            .outerjoin(
                Observation,
                (Observation.station_id == Station.id)
                & (Observation.quality_status == "valid"),
            )
            .where(Station.active.is_(True), Station.id.in_(required_stations))
            .group_by(Station.id, Station.name)
            .order_by(Station.id)
        )
    )
    station_freshness: dict[str, Any] = {}
    for station_id, station_name, latest in station_rows:
        age_minutes = None
        if latest is not None:
            age_minutes = max(0.0, (now - ensure_utc(latest)).total_seconds() / 60)
        fresh = age_minutes is not None and age_minutes <= config.station_stale_after_minutes
        station_freshness[station_id] = {
            "name": station_name,
            "latest_observation_utc": latest,
            "age_minutes": round(age_minutes, 1) if age_minutes is not None else None,
            "fresh": fresh,
        }
        if not fresh:
            reasons.append(f"station {station_id} has stale or missing observations")

    enabled_providers = list(
        db.scalars(select(ProviderConfig).where(ProviderConfig.enabled.is_(True),
            (ProviderConfig.fixed_station_id.in_(required_stations)) | (ProviderConfig.fixed_station_id.is_(None))))
    )
    provider_checks = {
        item.id: {
            "last_test_at": item.last_test_at,
            "last_test_status": item.last_test_status,
            "secret_configured": _provider_out(item).secret_configured,
            "healthy": (
                item.last_test_status == "success"
                and not item.last_error
                and (
                    not item.auth_env_var
                    or _provider_out(item).secret_configured
                )
            ),
        }
        for item in enabled_providers
    }
    if len(enabled_providers) < len(station_rows):
        reasons.append("not every required station has an enabled provider")
    if any(not value["healthy"] for value in provider_checks.values()):
        reasons.append(
            "one or more enabled providers are stale, unavailable, or failed their latest test"
        )

    active_model = selected_model
    model_check: dict[str, Any] = {"ready": False}
    if not active_model:
        reasons.append("no operational forecasting model is active")
    else:
        try:
            if active_model.engine == GNN_ENGINE_NAME:
                if not active_model.artifact_path:
                    raise GnnRuntimeError("artifact path is missing")
                load_gnn_lstm_model(resolve_model_artifact(active_model, model_dir=MODEL_DIR))
            elif active_model.engine == HYBRID_ENGINE_NAME:
                load_hybrid_model(resolve_model_artifact(active_model, model_dir=MODEL_DIR))
            elif active_model.engine == LSTM_ENGINE_NAME:
                if not active_model.artifact_path:
                    raise LstmArtifactError("artifact path is missing")
                load_lstm_model(resolve_model_artifact(active_model, model_dir=MODEL_DIR))
            elif active_model.engine != "builtin_seasonal_trend":
                raise RuntimeError(f"unsupported engine {active_model.engine!r}")
            model_check = {
                "ready": True,
                "id": active_model.id,
                "kind": active_model.kind,
                "engine": active_model.engine,
            }
        except (GnnRuntimeError, LstmArtifactError, OSError, ValueError, RuntimeError) as exc:
            model_check = {
                "ready": False,
                "id": active_model.id,
                "engine": active_model.engine,
                "error": str(exc),
            }
            reasons.append("active model runtime validation failed")

    last_pipeline = db.scalar(
        select(PipelineRun).order_by(PipelineRun.started_at.desc()).limit(1)
    )
    pipeline_age = None
    pipeline_ready = False
    if last_pipeline:
        pipeline_time = last_pipeline.finished_at or last_pipeline.started_at
        pipeline_age = max(0.0, (now - ensure_utc(pipeline_time)).total_seconds() / 60)
        pipeline_ready = (
            last_pipeline.status in {"completed", "partial"}
            and pipeline_age <= config.pipeline_stale_after_minutes
        )
    if not scheduler.running:
        reasons.append("pipeline scheduler is not running")
    if not pipeline_ready:
        reasons.append("latest pipeline run is stale or unsuccessful")

    active_vessels = list(
        db.scalars(select(Vessel).where(Vessel.active.is_(True)).order_by(Vessel.id))
    )
    incomplete_vessels = [
        item.id
        for item in active_vessels
        if item.capacity_ton <= 0
        or item.draft_m <= 0
        or item.speed_kmh <= 0
        or item.minimum_under_keel_clearance_m is None
        or item.width_m is None or item.width_m <= 0
    ]
    active_routes = list(
        db.scalars(
            select(Route)
            .where(
                Route.id == OPERATIONAL_CORRIDOR_ROUTE_ID,
                Route.active.is_(True),
            )
            .options(selectinload(Route.waypoints))
            .order_by(Route.id)
        )
    )
    missing_waypoint_constraints = [
        f"{route.id}:{waypoint.sequence}"
        for route in active_routes
        for waypoint in route.waypoints
        if waypoint.bottom_elevation_m is None
        and waypoint.minimum_water_level_m is None
    ]
    proxy_waypoints = [
        f"{route.id}:{waypoint.sequence}"
        for route in active_routes
        for waypoint in route.waypoints
        if waypoint.constraint_basis == "research_proxy"
    ]
    if incomplete_vessels:
        reasons.append("one or more active vessels lack draft, width, speed, capacity, or UKC")
    if missing_waypoint_constraints:
        reasons.append("one or more active route waypoints lack a navigation constraint")

    input_configuration = {
        "ready": not incomplete_vessels and not missing_waypoint_constraints,
        "active_vessels": len(active_vessels),
        "active_routes": len(active_routes),
        "incomplete_vessel_ids": incomplete_vessels,
        "missing_waypoint_constraints": missing_waypoint_constraints,
        "research_proxy_waypoints": proxy_waypoints,
        "advisory_only": True,
        "catalog": "backend/data/reference_inputs.json",
    }

    ready = not reasons
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ready" if ready else "degraded",
        "checked_at": now,
        "database": {"ready": True, "backend": engine.dialect.name},
        "scheduler": {
            "ready": scheduler.running,
            "next_run_at": scheduler.next_run_at,
        },
        "pipeline": {
            "ready": pipeline_ready,
            "last_run_id": last_pipeline.id if last_pipeline else None,
            "last_status": last_pipeline.status if last_pipeline else None,
            "age_minutes": round(pipeline_age, 1) if pipeline_age is not None else None,
        },
        "model": model_check,
        "stations": station_freshness,
        "providers": provider_checks,
        "input_configuration": input_configuration,
        "supplemental": supplemental_status(),
        "reasons": reasons,
    }


@app.get(f"{config.api_prefix}/stations", response_model=list[StationOut])
def list_stations(db: Session = Depends(get_db)) -> list[StationOut]:
    stations = list(db.scalars(select(Station).order_by(Station.name)))
    return [_station_out(db, item) for item in stations]


@app.get(f"{config.api_prefix}/observations", response_model=list[ObservationOut])
def list_observations(
    station_id: str | None = None,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    limit: int = Query(default=1000, ge=1, le=20000),
    db: Session = Depends(get_db),
) -> list[Observation]:
    query = select(Observation).order_by(Observation.observed_at.desc()).limit(limit)
    if station_id:
        query = query.where(Observation.station_id == station_id)
    if start_at:
        query = query.where(Observation.observed_at >= ensure_utc(start_at))
    if end_at:
        query = query.where(Observation.observed_at <= ensure_utc(end_at))
    return list(db.scalars(query))


@app.post(f"{config.api_prefix}/observations", response_model=ObservationOut, status_code=201)
def create_observation(payload: ObservationCreate, db: Session = Depends(get_db)) -> Observation:
    try:
        return insert_manual_observation(
            db, payload.station_id, payload.observed_at, payload.water_level_m, payload.source
        )
    except ValueError as exc:
        code = 404 if str(exc) == "Unknown station_id" else 422
        raise HTTPException(status_code=code, detail=str(exc)) from exc


@app.get(f"{config.api_prefix}/config/providers", response_model=list[ProviderConfigOut])
def list_providers(db: Session = Depends(get_db)) -> list[ProviderConfigOut]:
    providers = list(db.scalars(select(ProviderConfig).order_by(ProviderConfig.name)))
    return [_provider_out(item) for item in providers]


@app.post(f"{config.api_prefix}/config/providers", response_model=ProviderConfigOut, status_code=201)
def create_provider(payload: ProviderConfigCreate, db: Session = Depends(get_db)) -> ProviderConfigOut:
    provider_id = payload.id or slugify(payload.name)
    if db.get(ProviderConfig, provider_id):
        raise HTTPException(status_code=409, detail="Provider id already exists")
    provider = ProviderConfig(id=provider_id, name=payload.name, url=payload.url)
    _apply_provider_payload(provider, payload)
    db.add(provider)
    db.commit()
    db.refresh(provider)
    return _provider_out(provider)


@app.put(f"{config.api_prefix}/config/providers/{{provider_id}}", response_model=ProviderConfigOut)
def update_provider(
    provider_id: str, payload: ProviderConfigUpdate, db: Session = Depends(get_db)
) -> ProviderConfigOut:
    provider = db.get(ProviderConfig, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    _apply_provider_payload(provider, payload)
    db.commit()
    db.refresh(provider)
    return _provider_out(provider)


@app.delete(f"{config.api_prefix}/config/providers/{{provider_id}}", status_code=204)
def delete_provider(provider_id: str, db: Session = Depends(get_db)) -> Response:
    provider = db.get(ProviderConfig, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    # Preserve observation provenance and quality-event audit trails. The
    # DELETE action deactivates the connector instead of removing its row.
    provider.enabled = False
    provider.last_test_status = "disabled"
    db.commit()
    return Response(status_code=204)


@app.post(f"{config.api_prefix}/config/providers/{{provider_id}}/test", response_model=ProviderTestResult)
def test_provider_endpoint(provider_id: str, db: Session = Depends(get_db)) -> ProviderTestResult:
    provider = db.get(ProviderConfig, provider_id)
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    try:
        result = test_provider(db, provider)
        return ProviderTestResult(
            success=True,
            received_records=result.received,
            valid_records=len(result.valid),
            latest_observed_at=result.latest_observed_at,
            source_fresh=(
                result.latest_observed_at is not None
                and result.latest_observed_at
                >= utc_now() - timedelta(minutes=config.station_stale_after_minutes)
            ),
            sample=[
                {
                    "station_id": item.station_id,
                    "station_code": item.station_code,
                    "observed_at": item.observed_at,
                    "water_level_m": item.water_level_m,
                }
                for item in result.valid[:5]
            ],
        )
    except Exception as exc:
        return ProviderTestResult(
            success=False,
            received_records=0,
            valid_records=0,
            error=str(exc),
        )


@app.get(f"{config.api_prefix}/config/system", response_model=SystemSettingsOut)
def get_settings(db: Session = Depends(get_db)) -> SystemSetting:
    settings = db.get(SystemSetting, 1)
    if not settings:
        raise HTTPException(status_code=404, detail="System settings not found")
    return settings


@app.put(f"{config.api_prefix}/config/system", response_model=SystemSettingsOut)
def update_settings(payload: SystemSettingsUpdate, db: Session = Depends(get_db)) -> SystemSetting:
    settings = db.get(SystemSetting, 1)
    if not settings:
        settings = SystemSetting(id=1)
        db.add(settings)
    for key, value in payload.model_dump().items():
        setattr(settings, key, value)
    db.commit()
    db.refresh(settings)
    return settings


@app.get(f"{config.api_prefix}/vessels", response_model=list[VesselOut])
def list_vessels(db: Session = Depends(get_db)) -> list[Vessel]:
    return list(db.scalars(select(Vessel).order_by(Vessel.id)))


@app.post(f"{config.api_prefix}/vessels", response_model=VesselOut, status_code=201)
def create_vessel(payload: VesselCreate, db: Session = Depends(get_db)) -> Vessel:
    vessel_id = payload.id or f"vessel-{uuid.uuid4().hex[:10]}"
    if db.get(Vessel, vessel_id):
        raise HTTPException(status_code=409, detail="Vessel id already exists")
    vessel = Vessel(id=vessel_id, **payload.model_dump(exclude={"id"}))
    db.add(vessel)
    db.commit()
    db.refresh(vessel)
    return vessel


@app.put(f"{config.api_prefix}/vessels/{{vessel_id}}", response_model=VesselOut)
def update_vessel(vessel_id: str, payload: VesselUpdate, db: Session = Depends(get_db)) -> Vessel:
    vessel = db.get(Vessel, vessel_id)
    if not vessel:
        raise HTTPException(status_code=404, detail="Vessel not found")
    for key, value in payload.model_dump().items():
        setattr(vessel, key, value)
    db.commit()
    db.refresh(vessel)
    return vessel


@app.delete(f"{config.api_prefix}/vessels/{{vessel_id}}", status_code=204)
def delete_vessel(vessel_id: str, db: Session = Depends(get_db)) -> Response:
    vessel = db.get(Vessel, vessel_id)
    if not vessel:
        raise HTTPException(status_code=404, detail="Vessel not found")
    vessel.active = False
    db.commit()
    return Response(status_code=204)


@app.get(f"{config.api_prefix}/routes", response_model=list[RouteOut])
def list_routes(db: Session = Depends(get_db)) -> list[Route]:
    return list(
        db.scalars(
            select(Route)
            .where(Route.id == OPERATIONAL_CORRIDOR_ROUTE_ID)
            .options(selectinload(Route.waypoints))
        )
    )


def _replace_route_waypoints(db: Session, route: Route, waypoints: list) -> None:
    # Explicit delete + flush avoids a transient duplicate (route_id,
    # sequence) when SQLAlchemy otherwise orders new INSERTs before orphan
    # DELETEs in the same unit of work.
    db.execute(delete(RouteWaypoint).where(RouteWaypoint.route_id == route.id))
    db.flush()
    db.add_all(
        RouteWaypoint(route_id=route.id, **item.model_dump())
        for item in sorted(waypoints, key=lambda item: item.sequence)
    )
    db.flush()
    db.expire(route, ["waypoints"])


@app.post(f"{config.api_prefix}/routes", response_model=RouteOut, status_code=201)
def create_route(payload: RouteCreate, db: Session = Depends(get_db)) -> Route:
    route_id = payload.id or f"route-{uuid.uuid4().hex[:10]}"
    if db.get(Route, route_id):
        raise HTTPException(status_code=409, detail="Route id already exists")
    values = payload.model_dump(exclude={"id", "waypoints"})
    route = Route(id=route_id, **values)
    db.add(route)
    db.flush()
    _replace_route_waypoints(db, route, payload.waypoints)
    db.commit()
    db.refresh(route)
    return route


@app.put(f"{config.api_prefix}/routes/{{route_id}}", response_model=RouteOut)
def update_route(route_id: str, payload: RouteUpdate, db: Session = Depends(get_db)) -> Route:
    route = db.get(Route, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")
    for key, value in payload.model_dump(exclude={"id", "waypoints"}).items():
        setattr(route, key, value)
    _replace_route_waypoints(db, route, payload.waypoints)
    db.commit()
    db.refresh(route)
    return route


@app.get(f"{config.api_prefix}/network/stats")
def network_stats(db: Session = Depends(get_db)) -> dict[str, int]:
    return {
        "nodes": int(db.scalar(select(func.count()).select_from(RiverNode)) or 0),
        "edges": int(db.scalar(select(func.count()).select_from(RiverEdge)) or 0),
        "stations": int(db.scalar(select(func.count()).select_from(Station)) or 0),
    }


@app.get(f"{config.api_prefix}/models", response_model=list[ModelOut])
def list_models(db: Session = Depends(get_db)) -> list[ModelOut]:
    result: list[ModelOut] = []
    for model in db.scalars(select(ModelVersion).order_by(ModelVersion.kind, ModelVersion.created_at)):
        try:
            manifest = json.loads(model.manifest_json or "{}")
        except json.JSONDecodeError:
            manifest = {}
        benchmark = manifest.get("benchmark_test", {}) if isinstance(manifest, dict) else {}
        integrity = manifest.get("integrity", {}) if isinstance(manifest, dict) else {}
        benchmark_metric = benchmark.get("overall") if isinstance(benchmark, dict) else None
        artifact_validated = bool(
            isinstance(integrity, dict) and integrity.get("status") == "validated"
        )
        metric = db.scalar(
            select(ModelMetric)
            .where(ModelMetric.model_id == model.id)
            .order_by(ModelMetric.calculated_at.desc())
            .limit(1)
        )
        result.append(
            ModelOut(
                **{
                    key: getattr(model, key)
                    for key in (
                        "id", "name", "kind", "version", "engine", "status", "active",
                        "dataset_version", "input_window_steps", "forecast_horizon_steps",
                        "time_step_minutes", "created_at",
                    )
                },
                latest_metric=(
                    {
                        "sample_count": metric.sample_count,
                        "mae_m": metric.mae_m,
                        "rmse_m": metric.rmse_m,
                        "r2": metric.r2,
                        "calculated_at": metric.calculated_at,
                    }
                    if metric
                    else None
                ),
                benchmark_metric=benchmark_metric,
                artifact_validated=artifact_validated,
                forecast_scope="simulation" if model.engine == HYBRID_ENGINE_NAME else "monitoring",
                activation_allowed=core_model_allowed(model.engine),
                activation_blocked_reason=(None if core_model_allowed(model.engine) else
                    "Model dùng dữ liệu giả lập và không thuộc luồng vận hành hiện tại."
                    if manifest.get("simulation_only") else POLICY_REASON),
                simulation_compatible=(
                    model.engine in {GNN_ENGINE_NAME, ROUTE_GNN_ENGINE_NAME, HYBRID_ENGINE_NAME}
                    and bool(model.artifact_path)
                ),
            )
        )
    return result


@app.post(f"{config.api_prefix}/models/import", response_model=ModelOut, status_code=201)
async def import_model(
    request: Request,
    name: str = Query(min_length=1, max_length=180),
    kind: str = Query(
        pattern="^(TEMPORAL|SPATIAL|SPATIOTEMPORAL|LSTM|GNN|GNN_LSTM|HYBRID)$"
    ),
    version: str = Query(min_length=1, max_length=64),
    db: Session = Depends(get_db),
) -> ModelOut:
    maximum_size = 100 * 1024 * 1024
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            declared_size = int(content_length)
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="Invalid Content-Length header"
            ) from exc
        if declared_size > maximum_size:
            raise HTTPException(status_code=413, detail="Model ZIP exceeds 100 MB")
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="ZIP request body is empty")
    if len(body) > maximum_size:
        raise HTTPException(status_code=413, detail="Model ZIP exceeds 100 MB")
    try:
        with zipfile.ZipFile(BytesIO(body)) as archive:
            member_names = set(archive.namelist())
            is_five_station_lstm = "best_lstm_5stations.keras" in member_names
            if is_five_station_lstm:
                if kind not in {"LSTM", "TEMPORAL"}:
                    raise ValueError(
                        "The five-station LSTM artifact must be imported as LSTM/TEMPORAL"
                    )
                manifest = inspect_lstm_artifact(body)
            elif "manifest.json" in member_names:
                if archive.getinfo("manifest.json").file_size > 1024 * 1024:
                    raise ValueError("manifest.json exceeds 1 MB")
                manifest = json.loads(archive.read("manifest.json"))
                if not isinstance(manifest, dict):
                    raise ValueError("manifest.json must contain a JSON object")
                if str(manifest.get("engine")) == HYBRID_ENGINE_NAME:
                    if kind not in {"HYBRID", "SPATIOTEMPORAL"}:
                        raise ValueError("LSTM2–TidalRoute must be imported as HYBRID/SPATIOTEMPORAL")
                    manifest = inspect_hybrid_artifact(body)[0]
                elif str(manifest.get("engine")) == GNN_ENGINE_NAME:
                    if kind not in {
                        "GNN_LSTM",
                        "SPATIOTEMPORAL",
                        # Backwards-compatible UI/API aliases.  The registry
                        # still stores the joint artifact as SPATIOTEMPORAL.
                        "GNN",
                        "SPATIAL",
                    }:
                        raise ValueError(
                            "The five-station GNN-LSTM artifact must be imported "
                            "as GNN_LSTM/SPATIOTEMPORAL (legacy GNN/SPATIAL "
                            "aliases are also accepted)"
                        )
                    # A GNN manifest is not trusted on its own.  Validate every
                    # tensor, metric and checksum before registering the model.
                    manifest = inspect_gnn_artifact(body)
                elif str(manifest.get("engine")) == ROUTE_GNN_ENGINE_NAME:
                    if kind not in {"GNN_LSTM", "SPATIOTEMPORAL", "GNN", "SPATIAL"}:
                        raise ValueError(
                            "route_gnn_v2 must be imported as GNN/SPATIAL"
                        )
                    manifest = inspect_route_gnn_artifact(body)
                else:
                    if kind in {"GNN_LSTM", "SPATIOTEMPORAL", "HYBRID"}:
                        raise ValueError(
                            "GNN_LSTM/SPATIOTEMPORAL is reserved for the "
                            f"validated {GNN_ENGINE_NAME!r} joint artifact engine"
                        )
                    # Generic external packages may be registered for future
                    # adapters, but they cannot self-assert backend validation.
                    manifest = dict(manifest)
                    manifest["integrity"] = {
                        "status": "unvalidated",
                        "reason": "No strict backend artifact adapter is installed",
                    }
            else:
                raise ValueError(
                    "Model package must contain manifest.json or the supported "
                    "five-station LSTM artifact structure"
                )
        if str(manifest.get("engine")) == LSTM_ENGINE_NAME and not is_five_station_lstm:
            raise ValueError(
                f"Engine {LSTM_ENGINE_NAME!r} requires the validated five-station LSTM bundle"
            )
    except (
        zipfile.BadZipFile,
        ValueError,
        json.JSONDecodeError,
        LstmArtifactError,
        GnnArtifactError,
        RouteGnnArtifactError,
    ) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    engine_name = str(manifest.get("engine") or "external")
    if len(engine_name) > 64:
        raise HTTPException(status_code=422, detail="manifest.engine exceeds 64 characters")
    resolved_version = version
    if engine_name in {GNN_ENGINE_NAME, ROUTE_GNN_ENGINE_NAME, HYBRID_ENGINE_NAME} and manifest.get("version") is not None:
        # Strict artifact validation has already checked this value. The
        # package version must win over the import form's generic default so
        # registry and runtime diagnostics identify the actual trained model.
        resolved_version = str(manifest["version"])
    dataset_version = manifest.get("dataset_version")
    if dataset_version is not None and len(str(dataset_version)) > 160:
        raise HTTPException(
            status_code=422,
            detail="manifest.dataset_version exceeds 160 characters",
        )
    try:
        input_window_steps = (
            int(manifest["input_window_steps"])
            if manifest.get("input_window_steps") is not None
            else None
        )
        forecast_horizon_steps = (
            int(manifest["forecast_horizon_steps"])
            if manifest.get("forecast_horizon_steps") is not None
            else None
        )
        time_step_minutes = int(manifest.get("time_step_minutes", 15))
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail="Model step metadata must contain integers",
        ) from exc
    if input_window_steps is not None and input_window_steps <= 0:
        raise HTTPException(status_code=422, detail="input_window_steps must be positive")
    if forecast_horizon_steps is not None and forecast_horizon_steps <= 0:
        raise HTTPException(status_code=422, detail="forecast_horizon_steps must be positive")
    if not 1 <= time_step_minutes <= 1440:
        raise HTTPException(status_code=422, detail="time_step_minutes must be between 1 and 1440")
    model_id = f"model-{uuid.uuid4().hex[:12]}"
    artifact_path = MODEL_DIR / f"{model_id}.zip"
    artifact_path.write_bytes(body)
    if engine_name in {GNN_ENGINE_NAME, HYBRID_ENGINE_NAME}:
        # This package trains its temporal LSTM encoder and spatial GNN
        # jointly.  It must occupy its own registry lane; classifying it as a
        # temporal-only or spatial-only model would let incompatible models
        # silently replace one another during activation.
        normalized_kind = GNN_MODEL_KIND
    elif engine_name == ROUTE_GNN_ENGINE_NAME:
        # route_gnn_v2 consumes the active temporal LSTM forecast, so it owns
        # the SPATIAL lane and can be activated without disabling that LSTM.
        normalized_kind = "SPATIAL"
    elif kind in {"TEMPORAL", "LSTM"}:
        normalized_kind = "TEMPORAL"
    elif kind in {"SPATIOTEMPORAL", "GNN_LSTM"}:
        normalized_kind = GNN_MODEL_KIND
    else:
        normalized_kind = "SPATIAL"
    model = ModelVersion(
        id=model_id,
        name=name,
        kind=normalized_kind,
        version=resolved_version,
        engine=engine_name,
        status="registered",
        active=False,
        artifact_path=artifact_path.name,
        manifest_json=json.dumps(manifest, ensure_ascii=False),
        dataset_version=str(dataset_version) if dataset_version is not None else None,
        input_window_steps=input_window_steps,
        forecast_horizon_steps=forecast_horizon_steps,
        time_step_minutes=time_step_minutes,
    )
    db.add(model)
    db.commit()
    db.refresh(model)
    output = ModelOut.model_validate(model)
    benchmark = manifest.get("benchmark_test")
    integrity = manifest.get("integrity")
    if isinstance(benchmark, dict):
        overall = benchmark.get("overall")
        if isinstance(overall, dict):
            output.benchmark_metric = overall
    output.artifact_validated = bool(
        isinstance(integrity, dict) and integrity.get("status") == "validated"
    )
    return output


@app.post(f"{config.api_prefix}/models/{{model_id}}/activate", response_model=ModelOut)
def activate_model(model_id: str, db: Session = Depends(get_db)) -> ModelOut:
    model = db.get(ModelVersion, model_id)
    if not model:
        raise HTTPException(status_code=404, detail="Model not found")
    if not core_model_allowed(model.engine):
        raise HTTPException(status_code=409, detail=POLICY_REASON)
    supported = {
        "builtin_seasonal_trend",
        "builtin_idw",
        LSTM_ENGINE_NAME,
        GNN_ENGINE_NAME,
        ROUTE_GNN_ENGINE_NAME,
        HYBRID_ENGINE_NAME,
    }
    if model.engine not in supported:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Model engine {model.engine!r} is registered but its runtime adapter is not installed"
            ),
        )
    if model.engine == HYBRID_ENGINE_NAME:
        if model.kind != GNN_MODEL_KIND or not model.artifact_path:
            raise HTTPException(409, "Hybrid model requires a SPATIOTEMPORAL artifact")
        try:
            load_hybrid_model(resolve_model_artifact(model, model_dir=MODEL_DIR))
        except (OSError, ValueError) as exc:
            raise HTTPException(409, f"Hybrid runtime validation failed: {exc}") from exc
    elif model.engine == GNN_ENGINE_NAME:
        if model.kind != GNN_MODEL_KIND:
            raise HTTPException(
                status_code=409,
                detail="The joint GNN-LSTM engine must be registered as SPATIOTEMPORAL",
            )
        if not model.artifact_path:
            raise HTTPException(status_code=409, detail="GNN-LSTM model artifact is missing")
        try:
            load_gnn_lstm_model(resolve_model_artifact(model, model_dir=MODEL_DIR))
        except (GnnRuntimeError, OSError, ValueError) as exc:
            raise HTTPException(
                status_code=409,
                detail=f"GNN-LSTM runtime validation failed: {exc}",
            ) from exc
    elif model.engine == ROUTE_GNN_ENGINE_NAME:
        if model.kind != "SPATIAL":
            raise HTTPException(
                status_code=409,
                detail="route_gnn_v2 must be registered in the SPATIAL model lane",
            )
        if not model.artifact_path:
            raise HTTPException(status_code=409, detail="Route GNN artifact is missing")
        try:
            load_route_gnn_model(resolve_model_artifact(model, model_dir=MODEL_DIR))
        except (RouteGnnArtifactError, RouteGnnRuntimeError, OSError, ValueError) as exc:
            raise HTTPException(
                status_code=409,
                detail=f"Route GNN runtime validation failed: {exc}",
            ) from exc
    elif model.engine == LSTM_ENGINE_NAME:
        if model.kind != "TEMPORAL":
            raise HTTPException(
                status_code=409,
                detail="The five-station LSTM engine can only be activated as TEMPORAL",
            )
        if not model.artifact_path:
            raise HTTPException(status_code=409, detail="LSTM model artifact is missing")
        try:
            load_lstm_model(resolve_model_artifact(model, model_dir=MODEL_DIR))
        except (LstmArtifactError, OSError, ValueError) as exc:
            raise HTTPException(
                status_code=409,
                detail=f"LSTM artifact validation failed: {exc}",
            ) from exc
    # Five-station monitoring and two-station simulation keep independent selections.
    selection = select(ModelVersion)
    if model.engine == HYBRID_ENGINE_NAME:
        selection = selection.where(ModelVersion.engine == HYBRID_ENGINE_NAME)
    elif model.kind in {"TEMPORAL", GNN_MODEL_KIND}:
        selection = selection.where(ModelVersion.kind.in_(("TEMPORAL", GNN_MODEL_KIND)), ModelVersion.engine != HYBRID_ENGINE_NAME)
    else:
        selection = selection.where(ModelVersion.kind == model.kind)
    for active_model in db.scalars(
        selection
        .order_by(ModelVersion.id).with_for_update().execution_options(populate_existing=True)
    ):
        active_model.active = active_model.id == model.id
    model.status = "operational"
    db.commit()
    db.refresh(model)
    output = ModelOut.model_validate(model)
    output.forecast_scope = "simulation" if model.engine == HYBRID_ENGINE_NAME else "monitoring"
    try:
        manifest = json.loads(model.manifest_json or "{}")
    except json.JSONDecodeError:
        manifest = {}
    integrity = manifest.get("integrity", {}) if isinstance(manifest, dict) else {}
    benchmark = manifest.get("benchmark_test", {}) if isinstance(manifest, dict) else {}
    output.artifact_validated = bool(
        isinstance(integrity, dict) and integrity.get("status") == "validated"
    )
    if isinstance(benchmark, dict) and isinstance(benchmark.get("overall"), dict):
        output.benchmark_metric = benchmark["overall"]
    return output


@app.get(f"{config.api_prefix}/forecasts/latest", response_model=ForecastRunOut | None)
def latest_forecast(
    station_id: str | None = None,
    run_id: str | None = None,
    scope: str = Query(default="monitoring", pattern="^(monitoring|simulation)$"),
    db: Session = Depends(get_db),
) -> ForecastRunOut | None:
    run = db.get(ForecastRun, run_id) if run_id else (latest_simulation_forecast(db) if scope == "simulation" else latest_shared_forecast(db))
    if not run:
        return None
    output = _forecast_out(db, run)
    if station_id:
        output.values = [item for item in output.values if item.station_id == station_id]
    return output


@app.get(f"{config.api_prefix}/forecasts/spatial/latest")
def latest_spatial_forecast(forecast_run_id: str | None = None, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    run = db.get(ForecastRun, forecast_run_id) if forecast_run_id else latest_shared_forecast(db)
    if not run:
        return []
    values = list(
        db.scalars(
            select(SpatialForecast)
            .where(SpatialForecast.forecast_run_id == run.id)
            .order_by(SpatialForecast.target_at, SpatialForecast.node_name)
        )
    )
    return [
        {
            "forecast_run_id": run.id,
            "node_key": item.node_key,
            "node_name": item.node_name,
            "latitude": item.latitude,
            "longitude": item.longitude,
            "target_at": item.target_at,
            "estimated_level_m": item.estimated_level_m,
            "confidence_score": item.confidence_score,
            "method": item.method,
        }
        for item in values
    ]


@app.get(f"{config.api_prefix}/metrics/latest", response_model=list[MetricOut])
def latest_metrics(db: Session = Depends(get_db)) -> list[ModelMetric]:
    models = list(db.scalars(select(ModelVersion)))
    output: list[ModelMetric] = []
    for model in models:
        metric = db.scalar(
            select(ModelMetric)
            .where(ModelMetric.model_id == model.id)
            .order_by(ModelMetric.calculated_at.desc())
            .limit(1)
        )
        if metric:
            output.append(metric)
    return output


@app.post(f"{config.api_prefix}/pipeline/run", response_model=PipelineRunOut)
async def trigger_pipeline() -> PipelineRun:
    try:
        return await asyncio.to_thread(run_pipeline, "manual", None)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get(f"{config.api_prefix}/pipeline/status", response_model=PipelineStatusOut)
def pipeline_status() -> dict[str, Any]:
    return scheduler.status()


@app.get(f"{config.api_prefix}/pipeline/runs", response_model=list[PipelineRunOut])
def pipeline_runs(
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[PipelineRun]:
    return list(
        db.scalars(
            select(PipelineRun).order_by(PipelineRun.started_at.desc()).limit(limit)
        )
    )


@app.post(f"{config.api_prefix}/decisions/recommend", response_model=DecisionRunOut)
def recommend_departure(
    payload: DecisionRequest, db: Session = Depends(get_db)
) -> DecisionRunOut:
    try:
        run = run_decision(db, payload)
        return _decision_out(db, run)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post(f"{config.api_prefix}/decisions/simulation", response_model=DecisionRunOut)
def compare_simulated_departures(payload: SimulationDecisionRequest, db: Session = Depends(get_db)) -> DecisionRunOut:
    try:
        run, options, comparison = evaluate_departures(db, payload)
        return _decision_out(db, run, options, comparison)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get(f"{config.api_prefix}/decisions/latest", response_model=DecisionRunOut | None)
def latest_decision(db: Session = Depends(get_db)) -> DecisionRunOut | None:
    forecast = latest_simulation_forecast(db)
    if forecast is None or ForecastSnapshot(db, forecast, scope="simulation").issue:
        return None
    run = db.scalar(
        select(DecisionRun)
        .where(DecisionRun.route_id == OPERATIONAL_CORRIDOR_ROUTE_ID,
               DecisionRun.forecast_run_id == forecast.id,
               DecisionRun.search_end_at >= utc_now())
        .order_by(DecisionRun.requested_at.desc())
        .limit(1)
    )
    if run:
        try:
            option = db.scalar(select(DecisionOption).where(DecisionOption.decision_run_id == run.id).order_by(DecisionOption.id).limit(1))
            checks = json.loads(option.checks_json) if option else []
            context = JourneyContext(db, run.route_id, run.vessel_id, forecast.id)
            if not checks or checks[0].get("context_version") != context.version:
                return None
        except (ValueError, KeyError, TypeError):
            return None
    return _decision_out(db, run) if run else None


@app.get(f"{config.api_prefix}/dashboard", response_model=DashboardOut)
def dashboard(db: Session = Depends(get_db)) -> DashboardOut:
    stations = [_station_out(db, item) for item in db.scalars(select(Station).order_by(Station.name))]
    start_at = utc_now() - timedelta(hours=24)
    rows = list(
        db.execute(
            select(Observation.observed_at, Observation.station_id, Observation.water_level_m)
            .where(
                Observation.quality_status == "valid",
                Observation.observed_at >= start_at,
            )
            .order_by(Observation.observed_at)
        )
    )
    series_by_time: dict[str, dict[str, Any]] = {}
    for observed_at, station_id, level in rows:
        key = ensure_utc(observed_at).isoformat()
        series_by_time.setdefault(key, {"timestamp": key})[station_id] = level

    forecast = latest_shared_forecast(db)
    provider_count = db.scalar(
        select(func.count()).select_from(ProviderConfig).where(ProviderConfig.enabled.is_(True))
    ) or 0
    return DashboardOut(
        generated_at=utc_now(),
        data_mode="live" if provider_count else "awaiting_provider_configuration",
        stations=stations,
        observation_series=list(series_by_time.values()),
        latest_forecast_run=_forecast_out(db, forecast, include_values=False) if forecast else None,
        simulation_forecast_run=_forecast_out(db, simulation_forecast, include_values=False) if (simulation_forecast := latest_simulation_forecast(db)) else None,
        latest_decision=latest_decision(db),
        pipeline_status=PipelineStatusOut.model_validate(scheduler.status()),
        network=network_stats(db),
    )
