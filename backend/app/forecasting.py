from __future__ import annotations

import json
import math
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .data_policy import enforce_core_model_policy, policy_summary
from .model_artifacts import resolve_model_artifact
from .lstm2_route_runtime import ENGINE_NAME as HYBRID_ENGINE_NAME, load_hybrid_model

from .gnn_artifact import (
    ENGINE_NAME as GNN_ENGINE_NAME,
    MODEL_KIND as GNN_MODEL_KIND,
)
from .gnn_runtime import (
    FORECAST_STEPS as GNN_FORECAST_STEPS,
    INPUT_STEPS as GNN_INPUT_STEPS,
    TIME_STEP_MINUTES as GNN_STEP_MINUTES,
    GnnLstmRuntimeModel,
    GnnRuntimeError,
    build_online_dynamic_features,
    load_gnn_lstm_model,
)
from .lstm_runtime import (
    ENGINE_NAME as LSTM_ENGINE_NAME,
    FORECAST_STEPS as LSTM_FORECAST_STEPS,
    INPUT_STEPS as LSTM_INPUT_STEPS,
    TIME_STEP_MINUTES as LSTM_STEP_MINUTES,
    LstmArtifactError,
    LstmRuntimeModel,
    load_lstm_model,
)
from .models import (
    ForecastRun,
    ForecastValue,
    ModelMetric,
    ModelVersion,
    Observation,
    Route,
    RouteWaypoint,
    SpatialForecast,
    Station,
    SystemSetting,
    utc_now,
)


STEP_MINUTES = 15


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def floor_to_step(value: datetime, minutes: int = STEP_MINUTES) -> datetime:
    value = ensure_utc(value)
    return value.replace(
        minute=value.minute - value.minute % minutes,
        second=0,
        microsecond=0,
    )


def ceil_to_step(value: datetime, minutes: int = STEP_MINUTES) -> datetime:
    floored = floor_to_step(value, minutes)
    if floored == ensure_utc(value):
        return floored + timedelta(minutes=minutes)
    return floored + timedelta(minutes=minutes)


def _active_forecasting_model(db: Session) -> ModelVersion:
    enforce_core_model_policy(db)
    from .forecast_scopes import monitoring_model
    # This selector is only for monitoring; route forecasts pass their model explicitly.
    model = monitoring_model(db)
    if not model:
        raise RuntimeError("No operational five-station monitoring model is active")
    if model.engine not in {GNN_ENGINE_NAME, LSTM_ENGINE_NAME, "builtin_seasonal_trend"}:
        raise RuntimeError(
            f"Active model engine {model.engine!r} is registered but no runtime adapter is installed"
        )
    return model


def _station_series(
    db: Session, station_id: str, start_at: datetime, end_at: datetime, gap_limit: int,
    *, observed_only: bool = False,
) -> pd.Series:
    rows = list(
        db.execute(
            select(Observation.observed_at, Observation.water_level_m)
            .where(
                Observation.station_id == station_id,
                Observation.quality_status == "valid",
                Observation.observed_at >= start_at,
                Observation.observed_at <= end_at,
                Observation.is_interpolated.is_(False) if observed_only else True,
            )
            .order_by(Observation.observed_at)
        )
    )
    if not rows:
        return pd.Series(dtype=float)
    index = pd.to_datetime([ensure_utc(row[0]) for row in rows], utc=True)
    series = pd.Series([row[1] for row in rows], index=index, dtype=float)
    series = series[~series.index.duplicated(keep="last")]
    limit_steps = max(0, gap_limit // STEP_MINUTES)
    dense = series.resample(f"{STEP_MINUTES}min").mean()
    if limit_steps:
        dense = dense.interpolate(method="time", limit=limit_steps, limit_area="inside")
    return dense


def _predict_series(
    series: pd.Series, first_target: datetime, steps: int
) -> tuple[list[float], list[float], list[float]]:
    clean = series.dropna()
    if len(clean) < 4:
        raise ValueError("At least four valid observations are required")

    last_level = float(clean.iloc[-1])
    recent_diff = clean.diff().dropna().tail(16).to_numpy(dtype=float)
    slope = float(np.median(recent_diff)) if recent_diff.size else 0.0
    slope = float(np.clip(slope, -0.05, 0.05))
    residual_sigma = float(np.std(recent_diff)) if recent_diff.size > 1 else 0.02
    residual_sigma = max(0.02, min(residual_sigma, 0.30))

    predictions: list[float] = []
    lower: list[float] = []
    upper: list[float] = []
    first_ts = pd.Timestamp(ensure_utc(first_target))
    last_ts = clean.index[-1]

    for index in range(steps):
        target = first_ts + pd.Timedelta(minutes=STEP_MINUTES * index)
        steps_from_last = max(1.0, (target - last_ts).total_seconds() / (STEP_MINUTES * 60))
        trend_value = last_level + slope * steps_from_last
        seasonal_target = target - pd.Timedelta(hours=24)
        seasonal_value: float | None = None
        if seasonal_target in series.index and not pd.isna(series.loc[seasonal_target]):
            seasonal_value = float(series.loc[seasonal_target])
        predicted = (
            0.8 * seasonal_value + 0.2 * trend_value
            if seasonal_value is not None
            else trend_value
        )
        uncertainty = min(1.5, 1.96 * residual_sigma * math.sqrt(steps_from_last))
        predictions.append(round(predicted, 4))
        lower.append(round(predicted - uncertainty, 4))
        upper.append(round(predicted + uncertainty, 4))
    return predictions, lower, upper


def _lstm_history(
    db: Session,
    runtime: LstmRuntimeModel,
    now: datetime,
) -> tuple[np.ndarray, dict[str, Station], datetime]:
    """Return the newest complete 72-hour window for the runtime's stations.

    The training artifact explicitly rejects windows that cross missing-data
    gaps. Live inference follows that same contract and never invents new
    interpolated values for LSTM inputs.
    """
    end_at = floor_to_step(now, LSTM_STEP_MINUTES)
    start_at = end_at - timedelta(days=30)
    grid = pd.date_range(
        start=pd.Timestamp(start_at),
        end=pd.Timestamp(end_at),
        freq=f"{LSTM_STEP_MINUTES}min",
        tz="UTC",
    )
    columns: list[np.ndarray] = []
    stations: dict[str, Station] = {}
    for station_id in runtime.station_ids:
        station = db.get(Station, station_id)
        if not station or not station.active:
            raise ValueError(f"Required LSTM station {station_id!r} is missing or inactive")
        stations[station_id] = station
        series = _station_series(db, station_id, start_at, now, gap_limit=0, observed_only=True)
        columns.append(series.reindex(grid).to_numpy(dtype=np.float32))

    matrix = np.column_stack(columns)
    complete_rows = np.isfinite(matrix).all(axis=1)
    consecutive = 0
    best_consecutive = 0
    latest_end: int | None = None
    for index, is_complete in enumerate(complete_rows):
        consecutive = consecutive + 1 if is_complete else 0
        best_consecutive = max(best_consecutive, consecutive)
        if consecutive >= LSTM_INPUT_STEPS:
            latest_end = index
    if latest_end is None:
        raise ValueError(
            f"No complete synchronized 72-hour window for {', '.join(runtime.station_ids)} "
            f"(longest complete run: {best_consecutive} of {LSTM_INPUT_STEPS} steps)"
        )

    first_index = latest_end - LSTM_INPUT_STEPS + 1
    history = matrix[first_index : latest_end + 1]
    cutoff = grid[latest_end].to_pydatetime()
    from .config import config
    if ensure_utc(now) - ensure_utc(cutoff) > timedelta(minutes=config.station_stale_after_minutes):
        raise ValueError("Cửa sổ LSTM mới nhất đã quá cũ; không đổi mốc dữ liệu lịch sử thành dự báo hiện tại")
    return history, stations, cutoff


def _predict_lstm(
    db: Session,
    model: ModelVersion,
    now: datetime,
    steps: int,
) -> tuple[
    dict[datetime, list[tuple[Station, float]]],
    int,
    datetime,
    list[tuple[Station, datetime, float, float, float]],
]:
    if not model.artifact_path:
        raise LstmArtifactError("Active LSTM model has no artifact path")
    if model.time_step_minutes != LSTM_STEP_MINUTES:
        raise ValueError(
            f"LSTM time step must be {LSTM_STEP_MINUTES} minutes, "
            f"received {model.time_step_minutes}"
        )
    if not 1 <= steps <= LSTM_FORECAST_STEPS:
        raise ValueError(
            f"LSTM supports 1-{LSTM_FORECAST_STEPS} forecast steps, received {steps}"
        )

    runtime = (load_hybrid_model if model.engine == HYBRID_ENGINE_NAME else load_lstm_model)(resolve_model_artifact(model))
    history, stations, cutoff = _lstm_history(db, runtime, now)
    if model.engine == HYBRID_ENGINE_NAME and cutoff < datetime.fromisoformat(runtime.manifest["calibration_end_utc"]):
        raise ValueError("Forecast origin precedes the model calibration period")
    first_target = cutoff + timedelta(minutes=LSTM_STEP_MINUTES)
    predicted_matrix = runtime.predict(history)[:steps]
    confidence_widths = runtime.confidence_widths(steps)
    spatial_input: dict[datetime, list[tuple[Station, float]]] = defaultdict(list)
    values: list[tuple[Station, datetime, float, float, float]] = []
    for step_index in range(steps):
        target_at = first_target + timedelta(minutes=LSTM_STEP_MINUTES * step_index)
        for station_index, station_id in enumerate(runtime.station_ids):
            station = stations[station_id]
            predicted = float(predicted_matrix[step_index, station_index])
            width = float(confidence_widths[step_index, station_index])
            values.append(
                (
                    station,
                    target_at,
                    round(predicted, 4),
                    round(predicted - width, 4),
                    round(predicted + width, 4),
                )
            )
            spatial_input[target_at].append((station, round(predicted, 4)))
    return spatial_input, int(history.size), cutoff, values


def _gnn_history(
    db: Session,
    runtime: GnnLstmRuntimeModel,
    now: datetime,
    *,
    simulation_mode: bool = False,
) -> tuple[np.ndarray, dict[str, Station], datetime, datetime, int, dict[str, object]]:
    """Build a causal 72-hour runtime tensor without inventing observations."""

    feature_end = floor_to_step(now, GNN_STEP_MINUTES)
    feature_start = feature_end - timedelta(
        minutes=(GNN_INPUT_STEPS - 1) * GNN_STEP_MINUTES
    )
    timeline = pd.date_range(
        start=pd.Timestamp(feature_start),
        end=pd.Timestamp(feature_end),
        freq=f"{GNN_STEP_MINUTES}min",
        tz="UTC",
    )
    if len(timeline) != GNN_INPUT_STEPS:
        raise GnnRuntimeError(
            f"Online GNN timeline has {len(timeline)} rows, expected {GNN_INPUT_STEPS}"
        )

    water = np.full((GNN_INPUT_STEPS, len(runtime.station_ids)), np.nan, dtype=np.float32)
    observed = np.zeros_like(water, dtype=bool)
    stations: dict[str, Station] = {}
    latest_observations: list[datetime] = []
    for node_index, station_id in enumerate(runtime.station_ids):
        station = db.get(Station, station_id)
        if not station or not station.active:
            raise GnnRuntimeError(
                f"Required GNN-LSTM station {station_id!r} is missing or inactive"
            )
        stations[station_id] = station
        series = _station_series(
            db, station_id, feature_start, feature_end, gap_limit=0
        ).reindex(timeline)
        values = series.to_numpy(dtype=np.float32)
        valid = np.isfinite(values)
        if not valid.any():
            raise GnnRuntimeError(
                f"Station {station_id!r} has no valid observation in the 72-hour input window"
            )
        water[:, node_index] = values
        observed[:, node_index] = valid
        latest_observations.append(timeline[np.flatnonzero(valid)[-1]].to_pydatetime())

    from .config import config
    stale_stations = [station_id for station_id, latest in zip(runtime.station_ids, latest_observations)
                      if ensure_utc(now) - ensure_utc(latest) > timedelta(minutes=config.station_stale_after_minutes)]
    if stale_stations:
        raise GnnRuntimeError(f"Quan trắc quá cũ tại các trạm: {', '.join(stale_stations)}; không tạo dự báo realtime")

    configured_minimum = float(
        runtime.dataset_metadata.get("reproducibility", {})
        .get("config", {})
        .get("minimum_input_observed_fraction", 0.01)
    )
    coverage = float(observed.mean())
    if coverage < configured_minimum:
        raise GnnRuntimeError(
            "Online water-level coverage is below the artifact training policy: "
            f"{coverage:.3f} < {configured_minimum:.3f}"
        )
    x_dynamic, diagnostics = build_online_dynamic_features(
        runtime,
        timeline,
        water,
        observed,
        simulation_mode=simulation_mode,
    )
    data_cutoff = max(latest_observations)
    diagnostics["station_latest_observation_utc"] = {
        station_id: latest_observations[index].isoformat()
        for index, station_id in enumerate(runtime.station_ids)
    }
    return (
        x_dynamic,
        stations,
        data_cutoff,
        feature_end,
        int(observed.sum()),
        diagnostics,
    )


def _predict_gnn_lstm(
    db: Session,
    model: ModelVersion,
    now: datetime,
    steps: int,
) -> tuple[
    dict[datetime, list[tuple[Station, float]]],
    int,
    datetime,
    list[tuple[Station, datetime, float, float, float]],
    dict[str, object],
]:
    if not model.artifact_path:
        raise GnnRuntimeError("Active GNN-LSTM model has no artifact path")
    if model.time_step_minutes != GNN_STEP_MINUTES:
        raise GnnRuntimeError(
            f"GNN-LSTM time step must be {GNN_STEP_MINUTES} minutes, "
            f"received {model.time_step_minutes}"
        )
    if not 1 <= steps <= GNN_FORECAST_STEPS:
        raise GnnRuntimeError(
            f"GNN-LSTM supports 1-{GNN_FORECAST_STEPS} forecast steps, received {steps}"
        )

    runtime = load_gnn_lstm_model(resolve_model_artifact(model))
    x_dynamic, stations, cutoff, feature_end, input_count, diagnostics = _gnn_history(
        db, runtime, now
    )
    prediction = runtime.predict(x_dynamic)[:steps]
    widths = runtime.confidence_widths(steps)
    first_target = feature_end + timedelta(minutes=GNN_STEP_MINUTES)
    spatial_input: dict[datetime, list[tuple[Station, float]]] = defaultdict(list)
    values: list[tuple[Station, datetime, float, float, float]] = []
    for step_index in range(steps):
        target_at = first_target + timedelta(minutes=GNN_STEP_MINUTES * step_index)
        for station_index, station_id in enumerate(runtime.station_ids):
            station = stations[station_id]
            predicted = float(prediction[step_index, station_index])
            width = float(widths[step_index, station_index])
            values.append(
                (
                    station,
                    target_at,
                    round(predicted, 4),
                    round(predicted - width, 4),
                    round(predicted + width, 4),
                )
            )
            spatial_input[target_at].append((station, predicted))
    return spatial_input, input_count, cutoff, values, diagnostics


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    radius = 6371.0088
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def _create_spatial_forecasts(
    db: Session,
    run: ForecastRun,
    station_predictions: dict[datetime, list[tuple[Station, float]]],
    *,
    method: str = "idw_baseline",
) -> int:
    waypoints = list(
        db.scalars(select(RouteWaypoint).where(RouteWaypoint.station_id.is_(None)))
    )
    unique: dict[str, RouteWaypoint] = {}
    for waypoint in waypoints:
        key = f"{waypoint.latitude:.6f}:{waypoint.longitude:.6f}"
        unique.setdefault(key, waypoint)

    # The same assumed intermediate nodes are visible in forecasting,
    # journey analysis and simulation. Their estimates use identical IDW.
    from types import SimpleNamespace
    from .journey_context import assumed_route
    route = db.get(Route, "r1")
    if route and route.active:
        for node in assumed_route(db, "r1")["nodes"]:
            if node.get("stationId"):
                continue
            key = f"{node['latitude']:.6f}:{node['longitude']:.6f}"
            unique[key] = SimpleNamespace(name=node["name"], latitude=node["latitude"], longitude=node["longitude"])

    created = 0
    for target_at, values in station_predictions.items():
        if not values:
            continue
        for node_key, waypoint in unique.items():
            weighted_sum = weight_total = 0.0
            nearest = float("inf")
            for station, level in values:
                distance = max(
                    0.1,
                    _haversine_km(
                        waypoint.latitude,
                        waypoint.longitude,
                        station.latitude,
                        station.longitude,
                    ),
                )
                nearest = min(nearest, distance)
                weight = 1 / (distance ** 2)
                weighted_sum += weight * level
                weight_total += weight
            estimated = weighted_sum / weight_total
            confidence = max(0.35, min(0.95, math.exp(-nearest / 220)))
            db.add(
                SpatialForecast(
                    forecast_run_id=run.id,
                    node_key=node_key,
                    node_name=waypoint.name,
                    latitude=waypoint.latitude,
                    longitude=waypoint.longitude,
                    target_at=target_at,
                    estimated_level_m=round(estimated, 4),
                    confidence_score=round(confidence, 4),
                    method=method,
                )
            )
            created += 1
    return created


def _create_hybrid_spatial_forecasts(db, run, field, predictions, method):
    from .journey_context import simulation_route
    nodes = simulation_route(db, "r1")["nodes"]
    for target_at, values in predictions.items():
        by_station = {station.id: level for station, level in values}
        for node in nodes:
            if node.get("stationId"):
                continue
            position = field.project(node["latitude"], node["longitude"])
            if position is None:
                continue
            level = field.reading(position, target_at, (by_station["cd"], None, None),
                                  (by_station["ct"], None, None))["predicted"]
            db.add(SpatialForecast(forecast_run_id=run.id,
                node_key=f"{node['latitude']:.6f}:{node['longitude']:.6f}", node_name=node["name"],
                latitude=node["latitude"], longitude=node["longitude"], target_at=target_at,
                # Legacy storage requires a score. Zero denotes uncalibrated,
                # and the UI displays that status instead of a percentage.
                estimated_level_m=round(level, 4), confidence_score=0., method=method))


def create_forecast_run(
    db: Session, generated_at: datetime | None = None, horizon_hours: int | None = None,
    *, historical: bool = False, model: ModelVersion | None = None,
) -> ForecastRun:
    now = ensure_utc(generated_at or utc_now())
    settings = db.get(SystemSetting, 1)
    if not settings:
        raise RuntimeError("System settings are missing")
    horizon = horizon_hours or settings.forecast_horizon_hours
    model = model or _active_forecasting_model(db)
    stations = list(db.scalars(select(Station).where(Station.active.is_(True))))
    steps = int(horizon * 60 / STEP_MINUTES)
    run = ForecastRun(
        id=uuid.uuid4().hex,
        model_id=model.id,
        generated_at=now,
        horizon_hours=horizon,
        status="running",
    )
    db.add(run)
    db.flush()

    station_predictions: dict[datetime, list[tuple[Station, float]]] = defaultdict(list)
    total_input = total_values = 0
    cutoffs: list[datetime] = []
    errors: list[str] = []
    diagnostics: dict[str, object] = {
        "forecast_scope": "simulation" if model.engine == HYBRID_ENGINE_NAME else "monitoring",
        "engine": model.engine,
        "model_id": model.id,
        "data_policy": policy_summary(),
        "mode": "HISTORICAL" if historical else "LIVE",
        "created_at_utc": utc_now().isoformat(),
        "as_of_utc": now.isoformat(),
    }

    spatial_method = "idw_baseline"
    if model.engine == HYBRID_ENGINE_NAME:
        spatial_method = "lstm2_tidal_amplitude_phase_residual_1d"
        diagnostics["required_station_ids"] = ["cd", "ct"]
        try:
            runtime = load_hybrid_model(resolve_model_artifact(model))
            station_predictions, total_input, cutoff, lstm_values = _predict_lstm(db, model, now, steps)
            diagnostics["route_field"] = runtime.field.payload
            diagnostics["uncertainty_method"] = "validation_endpoint_envelope_plus_interpolation_sensitivity"
            diagnostics["interior_coverage_verified"] = False
            diagnostics["datum_verification"] = runtime.manifest["vertical_datum_verification"]
            cutoffs.append(cutoff)
            for station, target_at, predicted, lower, upper in lstm_values:
                db.add(ForecastValue(forecast_run_id=run.id, station_id=station.id, target_at=target_at,
                                    predicted_level_m=predicted, lower_bound_m=lower, upper_bound_m=upper))
                total_values += 1
        except (OSError, ValueError) as exc:
            errors.append(f"LSTM2–TidalRoute: {exc}")
    elif model.engine == GNN_ENGINE_NAME:
        spatial_method = "gnn_lstm_station_graph_plus_idw"
        try:
            (
                station_predictions,
                total_input,
                cutoff,
                gnn_values,
                runtime_diagnostics,
            ) = _predict_gnn_lstm(db, model, now, steps)
            diagnostics["runtime_features"] = runtime_diagnostics
            cutoffs.append(cutoff)
            for station, target_at, predicted, lower, upper in gnn_values:
                db.add(
                    ForecastValue(
                        forecast_run_id=run.id,
                        station_id=station.id,
                        target_at=target_at,
                        predicted_level_m=predicted,
                        lower_bound_m=lower,
                        upper_bound_m=upper,
                    )
                )
                total_values += 1
        except (GnnRuntimeError, OSError, ValueError) as exc:
            errors.append(f"GNN-LSTM: {exc}")
    elif model.engine == LSTM_ENGINE_NAME:
        try:
            station_predictions, total_input, cutoff, lstm_values = _predict_lstm(
                db, model, now, steps
            )
            cutoffs.append(cutoff)
            for station, target_at, predicted, lower, upper in lstm_values:
                db.add(
                    ForecastValue(
                        forecast_run_id=run.id,
                        station_id=station.id,
                        target_at=target_at,
                        predicted_level_m=predicted,
                        lower_bound_m=lower,
                        upper_bound_m=upper,
                    )
                )
                total_values += 1
        except (LstmArtifactError, OSError, ValueError) as exc:
            errors.append(f"LSTM: {exc}")
    else:
        history_start = now - timedelta(hours=max(settings.input_window_hours, 48) + 24)
        first_target = ceil_to_step(now)
        for station in stations:
            series = _station_series(
                db,
                station.id,
                history_start,
                now,
                settings.short_gap_limit_minutes,
            )
            total_input += int(series.notna().sum())
            clean = series.dropna()
            if clean.empty:
                errors.append(f"{station.name}: no observations")
                continue
            cutoffs.append(clean.index[-1].to_pydatetime())
            try:
                predictions, lower, upper = _predict_series(series, first_target, steps)
            except ValueError as exc:
                errors.append(f"{station.name}: {exc}")
                continue
            for index, predicted in enumerate(predictions):
                target_at = first_target + timedelta(minutes=STEP_MINUTES * index)
                db.add(
                    ForecastValue(
                        forecast_run_id=run.id,
                        station_id=station.id,
                        target_at=target_at,
                        predicted_level_m=predicted,
                        lower_bound_m=lower[index],
                        upper_bound_m=upper[index],
                    )
                )
                station_predictions[target_at].append((station, predicted))
                total_values += 1

    run.input_observation_count = total_input
    run.data_cutoff_at = max(cutoffs) if cutoffs else None
    diagnostics["spatial_method"] = spatial_method
    diagnostics["forecast_value_count"] = total_values
    diagnostics["errors"] = errors
    run.diagnostics_json = json.dumps(diagnostics, ensure_ascii=False)
    if total_values:
        if model.engine == HYBRID_ENGINE_NAME:
            _create_hybrid_spatial_forecasts(db, run, runtime.field, station_predictions, spatial_method)
        else:
            _create_spatial_forecasts(db, run, station_predictions, method=spatial_method)
        run.status = "completed" if not errors else "partial"
        run.error_message = "; ".join(errors) or None
    else:
        run.status = "skipped"
        run.error_message = "; ".join(errors) or "No station produced a forecast"
    if historical:
        # Distinct statuses keep reconstructed forecasts out of live selection,
        # scheduler reconciliation and operational accuracy metrics.
        run.status = f"historical_{run.status}"
    db.commit()
    db.refresh(run)
    return run


def evaluate_due_forecasts(db: Session, evaluated_at: datetime | None = None) -> int:
    now = floor_to_step(evaluated_at or utc_now())
    due = list(
        db.scalars(
            select(ForecastValue)
            .join(ForecastRun, ForecastRun.id == ForecastValue.forecast_run_id)
            .where(
                ForecastRun.status.in_(("completed", "partial")),
                ForecastValue.target_at <= now,
                ForecastValue.evaluated_at.is_(None),
            )
            .order_by(ForecastValue.target_at)
            .limit(5000)
        )
    )
    if not due:
        return 0

    station_ids = {item.station_id for item in due}
    start_at = min(ensure_utc(item.target_at) for item in due) - timedelta(minutes=8)
    end_at = max(ensure_utc(item.target_at) for item in due) + timedelta(minutes=8)
    observations = list(
        db.scalars(
            select(Observation).where(
                Observation.station_id.in_(station_ids),
                Observation.quality_status == "valid",
                Observation.observed_at >= start_at,
                Observation.observed_at <= end_at,
            )
        )
    )
    by_station: dict[str, list[Observation]] = defaultdict(list)
    for observation in observations:
        by_station[observation.station_id].append(observation)

    count = 0
    for value in due:
        target = ensure_utc(value.target_at)
        candidates = by_station.get(value.station_id, [])
        if not candidates:
            continue
        nearest = min(
            candidates,
            key=lambda item: abs((ensure_utc(item.observed_at) - target).total_seconds()),
        )
        if abs((ensure_utc(nearest.observed_at) - target).total_seconds()) > 8 * 60:
            continue
        value.actual_level_m = nearest.water_level_m
        value.error_m = value.predicted_level_m - nearest.water_level_m
        value.evaluated_at = ensure_utc(evaluated_at or utc_now())
        count += 1

    db.commit()
    if count:
        calculate_model_metrics(db, now)
    return count


def calculate_model_metrics(db: Session, calculated_at: datetime | None = None) -> list[ModelMetric]:
    now = ensure_utc(calculated_at or utc_now())
    period_start = now - timedelta(days=30)
    models = list(
        db.scalars(
            select(ModelVersion).where(
                ModelVersion.kind.in_(["TEMPORAL", GNN_MODEL_KIND])
            )
        )
    )
    metrics: list[ModelMetric] = []
    for model in models:
        error = ForecastValue.predicted_level_m - ForecastValue.actual_level_m
        aggregate = db.execute(
            select(
                func.count(ForecastValue.id),
                func.sum(func.abs(error)),
                func.sum(error * error),
                func.sum(ForecastValue.actual_level_m),
                func.sum(
                    ForecastValue.actual_level_m * ForecastValue.actual_level_m
                ),
            )
            .join(ForecastRun, ForecastRun.id == ForecastValue.forecast_run_id)
            .where(
                ForecastRun.model_id == model.id,
                ForecastRun.status.in_(("completed", "partial")),
                ForecastValue.evaluated_at >= period_start,
                ForecastValue.actual_level_m.is_not(None),
            )
        )
        sample_count, absolute_error, squared_error, actual_sum, actual_squared_sum = (
            aggregate.one()
        )
        if not sample_count:
            continue
        count = int(sample_count)
        squared_error_value = float(squared_error or 0.0)
        mae = float(absolute_error or 0.0) / count
        rmse = math.sqrt(squared_error_value / count)
        denominator = float(actual_squared_sum or 0.0) - (
            float(actual_sum or 0.0) ** 2 / count
        )
        r2 = 1 - squared_error_value / denominator if denominator > 0 else None
        metric = ModelMetric(
            model_id=model.id,
            calculated_at=now,
            period_start_at=period_start,
            period_end_at=now,
            sample_count=count,
            mae_m=mae,
            rmse_m=rmse,
            r2=r2,
        )
        db.add(metric)
        metrics.append(metric)
    db.commit()
    return metrics
