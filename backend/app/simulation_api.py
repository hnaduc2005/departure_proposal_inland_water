from __future__ import annotations

import json
import math
import threading
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import DATA_DIR
from .database import get_db
from .data_policy import policy_summary
from .model_artifacts import resolve_model_artifact
from .forecasting import _lstm_history
from .gnn_runtime import load_gnn_lstm_model, build_online_dynamic_features
from .lstm_runtime import ENGINE_NAME as LSTM_ENGINE_NAME, load_lstm_model
from .models import (
    ModelVersion,
    Observation,
    RiverNode,
    Route,
    RouteProfileEdge,
    RouteProfileUnit,
    SimulationConfig,
    SimulationRun,
    SimulationRunValue,
    Station,
    Vessel,
)
from .route_profile import RouteProfileConfig, config_checksum, generate_route_profile
from .route_gnn_artifact import ENGINE_NAME as ROUTE_GNN_ENGINE_NAME
from .route_gnn_runtime import RouteGnnRuntimeError, load_route_gnn_model
from . import simulation
from .simulation import (
    ScenarioDesign, StrictInput, generate_scenario, legacy_graph_tensors,
    export_simulation_input_zip,
)

router = APIRouter(prefix="/api/simulation", tags=["simulation"])
_export_lock = threading.Lock()
HISTORICAL_SOURCE = DATA_DIR / "processed_gnn_v1_1"


def scenario_or_404(scenario_id: uuid.UUID) -> dict:
    try:
        return simulation.load_scenario(scenario_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(409, "Kịch bản không hợp lệ; tạo lại từ thiết kế đã lưu") from exc


def _generate(design: ScenarioDesign, db: Session) -> dict:
    stations = [{"id": s.id, "name": s.name, "latitude": s.latitude, "longitude": s.longitude}
                for s in db.scalars(select(Station).where(Station.active.is_(True)))]
    try:
        return generate_scenario(design, stations)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _ensure_default(db: Session) -> None:
    if any(simulation.SCENARIO_DIR.glob("*.json")):
        return
    try:
        simulation.save_scenario(_generate(ScenarioDesign(), db))
    except HTTPException:
        # The API remains usable while a database is being migrated/seeded.
        return


@router.get("/status")
def status(db: Session = Depends(get_db)):
    _ensure_default(db)
    return {"data_policy": policy_summary(),
            "observation_count": db.scalar(select(func.count()).select_from(Observation)),
            "river_coordinate_count": db.scalar(select(func.count()).select_from(RiverNode)),
            "route_profile_config_count": db.scalar(select(func.count()).select_from(SimulationConfig)),
            "notebook02_inputs_available": (DATA_DIR / "notebook02_inputs" / "notebook02_inputs.zip").is_file(),
            "historical_water_available": (HISTORICAL_SOURCE / "test/Y_raw_base.npy").is_file(),
            "schema_version": simulation.CORE_SCHEMA_VERSION}


@router.post("/preview")
def preview(design: ScenarioDesign, db: Session = Depends(get_db)):
    return _generate(design, db)


@router.post("/scenarios", status_code=201)
def create(design: ScenarioDesign, db: Session = Depends(get_db)):
    return simulation.save_scenario(_generate(design, db))


@router.get("/scenarios")
def list_scenarios(db: Session = Depends(get_db)):
    _ensure_default(db)
    result = []
    for path in simulation.SCENARIO_DIR.glob("*.json"):
        try:
            saved = simulation.load_scenario(uuid.UUID(path.stem))
            result.append({"id": saved["id"], "name": saved["design"]["name"],
                           "created_at": saved["created_at"], "content_sha256": saved["content_sha256"]})
        except (ValueError, KeyError, TypeError, OSError):
            continue
    return sorted(result, key=lambda s: s["created_at"], reverse=True)


@router.get("/scenarios/{scenario_id}")
def get_scenario(scenario_id: uuid.UUID):
    return scenario_or_404(scenario_id)


@router.get("/scenarios/{scenario_id}/dataset")
def dataset(scenario_id: uuid.UUID):
    scenario = scenario_or_404(scenario_id)
    if not _export_lock.acquire(blocking=False):
        raise HTTPException(409, "Đang xuất bộ dữ liệu khác; vui lòng thử lại sau")
    try:
        target = simulation.SCENARIO_DIR / f"dataset_{scenario_id.hex}.zip"
        path = export_simulation_input_zip(scenario, target)
    except (ValueError, FileNotFoundError, KeyError) as exc:
        raise HTTPException(422, f"Không xuất được bộ dữ liệu: {exc}") from exc
    finally:
        _export_lock.release()
    return FileResponse(path, media_type="application/zip", filename=f"gnn_simulation_{scenario_id.hex[:8]}.zip")


def _route_config_payload(config: RouteProfileConfig) -> dict:
    """Return a JSON-safe v2 route profile, including generated graph arrays."""
    return generate_route_profile(config)


def _save_route_config(config: RouteProfileConfig, db: Session) -> dict:
    profile = _route_config_payload(config)
    checksum = config_checksum(config)
    existing = db.scalar(select(SimulationConfig).where(SimulationConfig.checksum == checksum))
    if existing:
        return _route_config_record(existing, db)
    config_id = uuid.uuid4().hex
    sources = profile["provenance_counts"]
    primary_source = max(sources, key=sources.get) if sources else "assumed"
    row = SimulationConfig(
        id=config_id,
        name=config.name,
        schema_version=config.schema_version,
        seed=config.seed,
        config_json=json.dumps(config.model_dump(mode="json"), ensure_ascii=False),
        checksum=checksum,
        lstm_model_id=config.lstm_model_id,
        gnn_model_id=config.gnn_model_id,
        data_version=config.data_version,
        parameter_source=primary_source,
        status="ready",
    )
    db.add(row)
    # Persist the parent before bulk-inserting child units/edges.  The ORM has
    # only scalar foreign-key values here (not relationships), so PostgreSQL
    # cannot otherwise guarantee the required insert order.
    db.flush()
    for unit in profile["units"]:
        db.add(RouteProfileUnit(simulation_config_id=config_id, **unit))
    for edge in profile["edges"]:
        db.add(RouteProfileEdge(simulation_config_id=config_id, **edge))
    db.commit()
    db.refresh(row)
    return _route_config_record(row, db, profile)


def _route_config_record(row: SimulationConfig, db: Session, profile: dict | None = None) -> dict:
    if profile is None:
        config = RouteProfileConfig.model_validate(json.loads(row.config_json))
        profile = _route_config_payload(config)
    return {
        "id": row.id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "name": row.name,
        "checksum": row.checksum,
        "status": row.status,
        "config": profile["config"],
        "units": profile["units"],
        "edges": profile["edges"],
        "station_anchor_indices": profile["station_anchor_indices"],
        "graph": profile["graph"],
        "provenance_counts": profile["provenance_counts"],
        "external_sources_used": [],
        "assumption_note": "Depth, width and missing route geometry are explicit research assumptions until surveyed values are supplied.",
    }


@router.post("/configs/preview")
def preview_route_config(config: RouteProfileConfig):
    try:
        return _route_config_payload(config)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/configs", status_code=201)
def create_route_config(config: RouteProfileConfig, db: Session = Depends(get_db)):
    try:
        return _save_route_config(config, db)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/configs")
def list_route_configs(db: Session = Depends(get_db)):
    rows = db.scalars(select(SimulationConfig).order_by(SimulationConfig.created_at.desc())).all()
    return [
        {
            "id": row.id,
            "name": row.name,
            "schema_version": row.schema_version,
            "checksum": row.checksum,
            "status": row.status,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


@router.get("/configs/{config_id}")
def get_route_config(config_id: str, db: Session = Depends(get_db)):
    row = db.get(SimulationConfig, config_id)
    if not row:
        raise HTTPException(404, "Không tìm thấy cấu hình route profile")
    return _route_config_record(row, db)


@router.post("/configs/{config_id}/generate")
def regenerate_route_config(config_id: str, db: Session = Depends(get_db)):
    """Regenerate units/edges from the persisted, checksummed configuration."""
    row = db.get(SimulationConfig, config_id)
    if not row:
        raise HTTPException(404, "Không tìm thấy cấu hình route profile")
    try:
        config = RouteProfileConfig.model_validate(json.loads(row.config_json))
        profile = _route_config_payload(config)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if config_checksum(config) != row.checksum:
        raise HTTPException(409, "Checksum cấu hình không còn khớp; cần lưu lại cấu hình")
    return _route_config_record(row, db, profile)


@router.get("/configs/{config_id}/report")
def route_config_report(config_id: str, db: Session = Depends(get_db)):
    """Return the reproducibility and data-readiness report for a route config."""
    row = db.get(SimulationConfig, config_id)
    if not row:
        raise HTTPException(404, "Không tìm thấy cấu hình route profile")
    profile = _route_config_record(row, db)
    return {
        "config_id": config_id,
        "checksum": row.checksum,
        "status": row.status,
        "simulation_only": True,
        "ready_for_notebook02": bool(profile["graph"]["node_count"] >= 2 and profile["graph"]["edge_count"] >= 2),
        "graph": profile["graph"],
        "provenance_counts": profile["provenance_counts"],
        "external_sources_used": [],
        "model_contract": {
            "lstm_input": [288, 5],
            "lstm_output": [96, 5],
            "gnn_output": [96, profile["graph"]["node_count"]],
            "station_anchor_indices": profile["station_anchor_indices"],
        },
        "limitations": [
            "Route depth, width and intermediate levels are assumptions/interpolations until surveyed values are supplied.",
            "Intermediate route units are pseudo-targets and must not be reported as independent observations.",
            "Run Notebook 02/03 with an exported route_gnn_v2 artifact for trained route forecasts.",
        ],
    }


class RouteProfileRunRequest(StrictInput):
    """Run request for the route-profile smoke simulation.

    A trained route_gnn_v2 artifact can replace the persistence baseline in
    Notebook 03.  Keeping the baseline here makes configuration/ETA/report
    wiring testable without silently presenting interpolated values as model
    predictions.
    """

    model_id: str | None = Field(default=None, max_length=64)
    lstm_model_id: str | None = Field(default=None, max_length=64)
    departure_at: datetime | None = None
    draft_m: float = Field(default=2.5, ge=0, le=20)
    clearance_m: float = Field(default=0.3, ge=0, le=10)
    speed_kmh: float | None = Field(default=None, gt=0, le=100)
    horizon_steps: int = Field(default=96, ge=1, le=96)

    @field_validator("departure_at")
    @classmethod
    def require_run_timezone(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("departure_at phải có múi giờ")
        return value


_STATION_CODE_BY_ID = {
    "tc": "TAN_CHAU",
    "cd": "CHAU_DOC",
    "vn": "VAM_NAO",
    "mt": "MY_THUAN",
    "ct": "CAN_THO",
}


def _selected_model(
    db: Session,
    explicit_id: str | None,
    configured_id: str | None,
    engine_name: str,
) -> ModelVersion | None:
    model_id = explicit_id or configured_id
    if model_id:
        model = db.get(ModelVersion, model_id)
        if not model:
            raise HTTPException(404, f"Không tìm thấy model {model_id!r}")
        if model.engine != engine_name:
            raise HTTPException(
                422,
                f"Model {model_id!r} dùng engine {model.engine!r}, cần {engine_name!r}",
            )
        return model
    return db.scalar(
        select(ModelVersion)
        .where(ModelVersion.engine == engine_name, ModelVersion.active.is_(True))
        .order_by(ModelVersion.created_at.desc())
        .limit(1)
    )


def _artifact_anchor_positions(route_config: dict) -> tuple[np.ndarray, list[int]]:
    positions: list[tuple[float, int]] = []
    station_order = list(_STATION_CODE_BY_ID.values())
    for waypoint in route_config.get("waypoints", []):
        code = waypoint.get("station_code")
        if not code and waypoint.get("station_id"):
            code = _STATION_CODE_BY_ID.get(str(waypoint["station_id"]).lower())
        if code in station_order and waypoint.get("chainage_m") is not None:
            positions.append((float(waypoint["chainage_m"]), station_order.index(code)))
    positions.sort(key=lambda item: item[0])
    if len(positions) < 2:
        raise HTTPException(422, "Artifact GNN cần ít nhất hai trạm neo LSTM trên tuyến")
    return (
        np.asarray([item[0] for item in positions], dtype=np.float32),
        [item[1] for item in positions],
    )


def _run_route_gnn(
    db: Session,
    config: RouteProfileConfig,
    profile: dict,
    request: RouteProfileRunRequest,
    route_model: ModelVersion,
    lstm_model: ModelVersion,
) -> tuple[dict, list[dict], datetime]:
    if not route_model.artifact_path or not lstm_model.artifact_path:
        raise HTTPException(409, "Model LSTM/GNN chưa có artifact để chạy")
    try:
        route_runtime = load_route_gnn_model(resolve_model_artifact(route_model))
        lstm_runtime = load_lstm_model(resolve_model_artifact(lstm_model))
        latest_observed_at = db.scalar(
            select(func.max(Observation.observed_at)).where(
                Observation.station_id.in_(lstm_runtime.station_ids)
            )
        )
        if latest_observed_at is None:
            raise ValueError("No water-level observations are available for the LSTM stations")
        if latest_observed_at.tzinfo is None:
            latest_observed_at = latest_observed_at.replace(tzinfo=timezone.utc)
        history, _stations, cutoff = _lstm_history(db, lstm_runtime, latest_observed_at)
        station_forecast = lstm_runtime.predict(history)
    except (OSError, ValueError, RouteGnnRuntimeError) as exc:
        raise HTTPException(422, f"Không chạy được pipeline LSTM → GNN: {exc}") from exc

    chainage = np.asarray([unit["chainage_m"] for unit in profile["units"]], dtype=np.float32)
    if chainage.shape != route_runtime.chainage_m.shape or not np.allclose(
        chainage, route_runtime.chainage_m, atol=0.05, rtol=0
    ):
        raise HTTPException(
            409,
            "Cấu hình tuyến không khớp graph đã dùng để train route_gnn_v2; hãy train lại Notebook 02 cho cấu hình này",
        )
    configured_depth = np.asarray([unit["depth_m"] for unit in profile["units"]], dtype=np.float32)
    configured_width = np.asarray([unit["width_m"] for unit in profile["units"]], dtype=np.float32)
    configured_slope = np.asarray(
        [unit["bottom_slope_m_per_km"] for unit in profile["units"]], dtype=np.float32
    )
    configured_coordinates = np.asarray(
        [[unit["latitude"], unit["longitude"]] for unit in profile["units"]],
        dtype=np.float32,
    )
    if (
        not np.allclose(configured_coordinates, route_runtime.static_raw[:, :2], atol=1e-5, rtol=0)
        or not np.allclose(configured_depth, route_runtime.static_raw[:, 3], atol=0.02, rtol=0)
        or not np.allclose(configured_width, route_runtime.static_raw[:, 4], atol=1.0, rtol=0)
        or not np.allclose(configured_slope, route_runtime.static_raw[:, 5], atol=1e-3, rtol=0)
    ):
        raise HTTPException(
            409,
            "Tọa độ hoặc thông số hình học tuyến đã thay đổi so với artifact GNN; cần chạy lại Notebook 02",
        )

    known_chainage, known_station_indices = _artifact_anchor_positions(route_runtime.route_config)
    seed = np.stack(
        [
            np.interp(chainage, known_chainage, row[known_station_indices])
            for row in station_forecast
        ],
        axis=0,
    ).astype(np.float32)
    horizon = route_runtime.forecast_horizon_steps
    anchor_mask = np.broadcast_to(route_runtime.anchor_mask[None, :], (horizon, len(chainage)))
    chainage_norm = (chainage - chainage.min()) / max(float(chainage.max() - chainage.min()), 1.0)
    dynamic = np.stack(
        [seed, anchor_mask, np.broadcast_to(chainage_norm[None, :], seed.shape)],
        axis=-1,
    ).astype(np.float32)
    route_forecast = route_runtime.predict(dynamic)

    forecast_start = cutoff + timedelta(minutes=15)
    requested_start = request.departure_at.astimezone(timezone.utc) if request.departure_at else forecast_start
    start_step = max(
        0,
        int(math.ceil((requested_start - forecast_start).total_seconds() / (15 * 60))),
    )
    speed_kmh = request.speed_kmh or config.vessel_speed_kmh
    travel_steps = np.rint((chainage / 1000.0) / speed_kmh * 4.0).astype(int)
    last_start = min(request.horizon_steps, horizon) - 1 - int(travel_steps.max())
    if start_step > last_start:
        raise HTTPException(
            422,
            "Khung dự báo 24 giờ không đủ cho thời điểm khởi hành và toàn bộ hành trình",
        )

    bottom = np.asarray([unit["bottom_elevation_m"] for unit in profile["units"]], dtype=np.float32)
    assumption_uncertainty = np.asarray([unit["uncertainty_m"] for unit in profile["units"]], dtype=np.float32)
    model_width = route_runtime.confidence_width_m()
    total_width = np.sqrt(model_width**2 + assumption_uncertainty**2)
    candidates: list[dict] = []
    for departure_step in range(start_step, last_start + 1):
        arrival_index = departure_step + travel_steps
        mean_level = route_forecast[arrival_index, np.arange(len(chainage))]
        lower_level = mean_level - total_width
        safety_margin = lower_level - bottom - request.draft_m - request.clearance_m
        bottleneck_index = int(np.argmin(safety_margin))
        candidates.append(
            {
                "departure_step": departure_step,
                "departure_at": (forecast_start + timedelta(minutes=15 * departure_step)).isoformat(),
                "eta_at": (forecast_start + timedelta(minutes=15 * int(arrival_index[-1]))).isoformat(),
                "feasible": bool(safety_margin.min() >= 0),
                "minimum_safety_margin_m": float(safety_margin.min()),
                "bottleneck_unit_id": profile["units"][bottleneck_index]["unit_id"],
                "bottleneck_chainage_m": float(chainage[bottleneck_index]),
            }
        )
    best = max(candidates, key=lambda item: (item["feasible"], item["minimum_safety_margin_m"], -item["departure_step"]))

    values: list[dict] = []
    for step in range(min(request.horizon_steps, horizon)):
        target_at = forecast_start + timedelta(minutes=15 * step)
        for index, unit in enumerate(profile["units"]):
            level = float(route_forecast[step, index])
            lower = level - float(total_width[index])
            upper = level + float(total_width[index])
            available_depth = lower - float(unit["bottom_elevation_m"])
            values.append(
                {
                    "unit_id": unit["unit_id"],
                    "target_at": target_at,
                    "predicted_level_m": level,
                    "lower_bound_m": lower,
                    "upper_bound_m": upper,
                    "available_depth_m": available_depth,
                    "safety_margin_m": available_depth - request.draft_m - request.clearance_m,
                    "confidence_score": float(1.0 / (1.0 + total_width[index])),
                    "value_source": "route_gnn_v2",
                }
            )
    report = {
        "status": "feasible" if best["feasible"] else "rejected",
        "method": "lstm_5station_to_route_gnn_v2",
        "forecast_start": forecast_start.isoformat(),
        "data_mode": "historical_replay",
        "observation_cutoff": cutoff.isoformat(),
        "selected_departure": best,
        "candidate_count": len(candidates),
        "minimum_safety_margin_m": best["minimum_safety_margin_m"],
        "bottleneck": {
            "unit_id": best["bottleneck_unit_id"],
            "chainage_m": best["bottleneck_chainage_m"],
        },
        "vessel": {
            "draft_m": request.draft_m,
            "clearance_m": request.clearance_m,
            "speed_kmh": speed_kmh,
        },
        "models": {"lstm_model_id": lstm_model.id, "gnn_model_id": route_model.id},
        "uncertainty": {
            "gnn_95_width_m": model_width,
            "combination": "sqrt(gnn_width^2 + route_assumption_uncertainty^2)",
            "decision_uses": "lower_95_bound",
        },
        "provenance_counts": profile["provenance_counts"],
        "limitations": [
            "Các nút không có trạm dùng pseudo-target nội suy trong huấn luyện GNN.",
            "Độ sâu, bề rộng và cao độ đáy giả định phải được thay bằng số liệu khảo sát trước khi dùng vận hành.",
        ],
    }
    return report, values, datetime.fromisoformat(best["departure_at"])


@router.post("/configs/{config_id}/run")
def run_route_profile(config_id: str, request: RouteProfileRunRequest, db: Session = Depends(get_db)):
    """Create a reproducible route journey smoke run from station anchors.

    This intentionally uses only the observed water-level table and spatial
    interpolation. It is a safe preflight until a validated route_gnn_v2 ZIP
    is supplied; it never mixes archived rainfall/tide/meteorology inputs.
    """
    row = db.get(SimulationConfig, config_id)
    if not row:
        raise HTTPException(404, "Không tìm thấy cấu hình route profile")
    if request.model_id and not db.get(ModelVersion, request.model_id):
        raise HTTPException(404, "Không tìm thấy model được chọn")
    config = RouteProfileConfig.model_validate(json.loads(row.config_json))
    profile = _route_config_payload(config)
    route_model = _selected_model(
        db, request.model_id, row.gnn_model_id or config.gnn_model_id, ROUTE_GNN_ENGINE_NAME
    )
    if route_model:
        lstm_model = _selected_model(
            db,
            request.lstm_model_id,
            row.lstm_model_id or config.lstm_model_id,
            LSTM_ENGINE_NAME,
        )
        if not lstm_model:
            raise HTTPException(
                422,
                "Chưa có LSTM 5 trạm đang hoạt động; hãy import/kích hoạt kết quả Notebook 01",
            )
        report, values, selected_departure = _run_route_gnn(
            db, config, profile, request, route_model, lstm_model
        )
        run_id = uuid.uuid4().hex
        db.add(
            SimulationRun(
                id=run_id,
                simulation_config_id=config_id,
                model_id=route_model.id,
                departure_at=selected_departure,
                status=report["status"],
                method=report["method"],
                report_json=json.dumps(report, ensure_ascii=False, default=str),
            )
        )
        db.flush()
        for item in values:
            db.add(SimulationRunValue(simulation_run_id=run_id, **item))
        db.commit()
        return {
            "run_id": run_id,
            "config_id": config_id,
            "simulation_only": True,
            "report": report,
            "values": values,
        }
    anchor_ids = [key for key in profile["station_anchor_indices"]]
    if len(anchor_ids) < 2:
        raise HTTPException(422, "Route profile cần ít nhất hai trạm neo để mô phỏng dọc tuyến")
    latest: dict[str, Observation] = {}
    for observation in db.scalars(
        select(Observation)
        .where(Observation.station_id.in_(anchor_ids))
        .order_by(Observation.observed_at.desc())
    ):
        latest.setdefault(observation.station_id, observation)
    if len(latest) < 2:
        raise HTTPException(422, "Chưa đủ quan trắc mực nước tại các trạm neo")
    known = sorted(
        ((profile["station_anchor_indices"][station_id], float(observation.water_level_m))
         for station_id, observation in latest.items()),
        key=lambda item: item[0],
    )
    known_indices = np.asarray([item[0] for item in known], dtype=np.float32)
    known_levels = np.asarray([item[1] for item in known], dtype=np.float32)
    unit_indices = np.arange(len(profile["units"]), dtype=np.float32)
    spatial_level = np.interp(unit_indices, known_indices, known_levels).astype(np.float32)
    departure = request.departure_at or datetime.now(timezone.utc)
    if departure.tzinfo is None or departure.utcoffset() is None:
        raise HTTPException(422, "departure_at phải có múi giờ")
    departure = departure.astimezone(timezone.utc)
    values: list[dict] = []
    minimum_margin = math.inf
    bottleneck = None
    for step in range(request.horizon_steps):
        target_at = departure + timedelta(minutes=15 * step)
        for index, unit in enumerate(profile["units"]):
            level = float(spatial_level[index])
            available_depth = level - float(unit["bottom_elevation_m"])
            margin = available_depth - request.draft_m - request.clearance_m
            minimum_margin = min(minimum_margin, margin)
            if bottleneck is None or margin < bottleneck["safety_margin_m"]:
                bottleneck = {"unit_id": unit["unit_id"], "chainage_m": unit["chainage_m"], "safety_margin_m": margin}
            values.append({
                "unit_id": unit["unit_id"],
                "target_at": target_at,
                "predicted_level_m": level,
                "lower_bound_m": level - float(unit["uncertainty_m"]),
                "upper_bound_m": level + float(unit["uncertainty_m"]),
                "available_depth_m": available_depth,
                "safety_margin_m": margin,
                "confidence_score": max(0.0, min(1.0, 1.0 - float(unit["uncertainty_m"]) / 10.0)),
                "value_source": "observed" if unit["is_station_anchor"] else "interpolated",
            })
    report = {
        "status": "feasible" if minimum_margin >= 0 else "rejected",
        "method": "anchor_persistence_baseline",
        "minimum_safety_margin_m": minimum_margin,
        "bottleneck": bottleneck,
        "departure_at": departure.isoformat(),
        "horizon_steps": request.horizon_steps,
        "station_observation_times": {station_id: observation.observed_at.isoformat() for station_id, observation in latest.items()},
        "provenance_counts": profile["provenance_counts"],
        "limitations": [
            "Đây là smoke simulation dùng mực nước neo quan trắc và nội suy không gian; chưa phải dự báo route_gnn_v2.",
            "Nút trung gian là pseudo-target và độ sâu/đáy giả định phải được thay bằng khảo sát trước khi dùng vận hành.",
        ],
    }
    run_id = uuid.uuid4().hex
    db.add(SimulationRun(
        id=run_id,
        simulation_config_id=config_id,
        model_id=request.model_id,
        departure_at=departure,
        status=report["status"],
        method=report["method"],
        report_json=json.dumps(report, ensure_ascii=False, default=str),
    ))
    db.flush()
    for item in values:
        db.add(SimulationRunValue(simulation_run_id=run_id, **item))
    db.commit()
    return {"run_id": run_id, "config_id": config_id, "simulation_only": True, "report": report, "values": values}


@router.get("/configs/{config_id}/dataset")
def export_route_config_dataset(config_id: str, db: Session = Depends(get_db)):
    row = db.get(SimulationConfig, config_id)
    if not row:
        raise HTTPException(404, "Không tìm thấy cấu hình route profile")
    config = RouteProfileConfig.model_validate(json.loads(row.config_json))
    profile = _route_config_payload(config)
    export_dir = DATA_DIR / "route_profile_exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    target = export_dir / f"route_profile_{config_id}.zip"
    import io
    import zipfile

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps({
            "schema_version": "route-profile-v2",
            "config_id": config_id,
            "checksum": row.checksum,
            "node_count": len(profile["units"]),
            "edge_count": len(profile["edges"]),
            "external_sources_used": [],
            "parameter_sources": profile["provenance_counts"],
        }, ensure_ascii=False, indent=2))
        archive.writestr("route_config.json", json.dumps(profile["config"], ensure_ascii=False, indent=2))
        archive.writestr("route_units.json", json.dumps(profile["units"], ensure_ascii=False, indent=2))
        archive.writestr("route_edges.json", json.dumps(profile["edges"], ensure_ascii=False, indent=2))
        for name, data in (("chainage_m", np.asarray([u["chainage_m"] for u in profile["units"]], dtype=np.float32)),
                           ("static_raw", np.asarray([[u["latitude"], u["longitude"], u["bottom_elevation_m"], u["depth_m"], u["width_m"], u["bottom_slope_m_per_km"], float(u["is_station_anchor"])] for u in profile["units"]], dtype=np.float32)),
                           ("edge_index", np.asarray([[e["source_index"] for e in profile["edges"]], [e["target_index"] for e in profile["edges"]]], dtype=np.int64)),
                           ("edge_attr_raw", np.asarray([[e["length_m"], e["direction_flag"], e["bottom_difference_m"], e["bottom_slope_m_per_km"]] for e in profile["edges"]], dtype=np.float32))):
            buffer = io.BytesIO()
            np.save(buffer, data, allow_pickle=False)
            archive.writestr(f"graph/{name}.npy", buffer.getvalue())
    return FileResponse(target, media_type="application/zip", filename=f"route_profile_{config_id[:8]}.zip")


class SimulationRequest(StrictInput):
    model_id: str = Field(min_length=1, max_length=64)
    water_source: str = Field(default="historical", pattern="^(historical|live)$")
    as_of: datetime | None = None
    draft_m: float = Field(default=2.5, ge=0, le=20)
    clearance_m: float = Field(default=0.3, ge=0, le=5)
    route_id: str | None = Field(default=None, max_length=64)
    vessel_id: str | None = Field(default=None, max_length=64)
    departure_at: datetime | None = None
    report_title: str = Field(default="Báo cáo hành trình mô phỏng", max_length=180)

    @field_validator("as_of")
    @classmethod
    def timezone_required(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("as_of phải có múi giờ")
        return value


def _journey_analysis(
    scenario: dict,
    predicted: np.ndarray,
    cutoff: datetime,
    route: Route,
    vessel: Vessel,
    departure_at: datetime,
    draft_override: float,
    clearance_override: float,
    report_title: str,
) -> dict:
    """Evaluate one complete route against the simulated 24-hour forecast."""
    if not route.active or not vessel.active:
        raise ValueError("Tuyến hoặc phương tiện đã chọn đang ngừng hoạt động")
    if vessel.speed_kmh <= 0 or vessel.draft_m < 0:
        raise ValueError("Thông số tốc độ/mớn tàu không hợp lệ")
    nodes = scenario["nodes"]
    by_station = {node["station_id"]: node for node in nodes}
    # A scenario is a self-contained replay.  Re-anchor the 96 forecast steps
    # at the selected departure so a historical replay can still describe a
    # complete journey when its source observations are older than today.
    _ = cutoff
    checks: list[dict] = []
    margins: list[tuple[float, str]] = []
    for waypoint in sorted(route.waypoints, key=lambda item: item.sequence):
        arrival = departure_at + timedelta(
            minutes=float(waypoint.cumulative_distance_km) / vessel.speed_kmh * 60
        )
        elapsed_minutes = (arrival - departure_at).total_seconds() / 60
        step = int(round(elapsed_minutes / 15))
        node = by_station.get(waypoint.station_id or "")
        if node is None and nodes:
            node = min(
                nodes,
                key=lambda item: (float(item["latitude"]) - waypoint.latitude) ** 2
                + (float(item["longitude"]) - waypoint.longitude) ** 2,
            )
        predicted_level = None
        available_depth = None
        required_level = None
        margin = None
        status = "insufficient_data"
        reason = "Thời điểm qua waypoint nằm ngoài cửa sổ mô phỏng 24 giờ."
        if 0 <= step < predicted.shape[0] and node is not None:
            node_index = int(node["index"])
            predicted_level = float(predicted[step, node_index])
            bottom = float(node["bottom_elevation_m"])
            ukc = float(clearance_override)
            required_level = bottom + draft_override + ukc
            available_depth = predicted_level - bottom
            margin = available_depth - draft_override - ukc
            status = "sufficient" if margin >= 0 else "failed"
            reason = (
                "Đủ độ sâu giả lập theo mớn tàu và khoảng hở đáy đã cấu hình."
                if margin >= 0
                else "Không đủ độ sâu giả lập theo mớn tàu và khoảng hở đáy đã cấu hình."
            )
            margins.append((margin, waypoint.name))
        checks.append(
            {
                "sequence": waypoint.sequence,
                "waypoint": waypoint.name,
                "arrival_at": arrival.isoformat(),
                "predicted_level_m": predicted_level,
                "required_level_m": required_level,
                "available_depth_m": available_depth,
                "safety_margin_m": margin,
                "status": status,
                "reason": reason,
                "constraint_basis": "synthetic_bathymetry",
                "constraint_source": scenario["content_sha256"],
                "matched_node": node["station_id"] if node else None,
            }
        )
    failed = [item for item in checks if item["status"] == "failed"]
    unknown = [item for item in checks if item["status"] == "insufficient_data"]
    if failed:
        status = "rejected"
    elif unknown:
        status = "insufficient_data"
    else:
        status = "feasible"
    bottleneck = min(margins, default=(None, None), key=lambda item: item[0])
    eta = departure_at + timedelta(minutes=float(route.distance_km) / vessel.speed_kmh * 60)
    return {
        "report_title": report_title,
        "status": status,
        "simulation_only": True,
        "route_id": route.id,
        "route_name": route.name,
        "origin": route.origin,
        "destination": route.destination,
        "distance_km": route.distance_km,
        "vessel_id": vessel.id,
        "vessel_name": vessel.name,
        "draft_m": draft_override,
        "under_keel_clearance_m": clearance_override,
        "departure_at": departure_at.isoformat(),
        "eta_at": eta.isoformat(),
        "duration_minutes": int(math.ceil(route.distance_km / vessel.speed_kmh * 60)),
        "minimum_safety_margin_m": bottleneck[0],
        "bottleneck_waypoint": bottleneck[1],
        "waypoint_count": len(checks),
        "passed_waypoints": len(checks) - len(failed) - len(unknown),
        "failed_waypoints": len(failed),
        "unknown_waypoints": len(unknown),
        "checks": checks,
        "method": "GNN–LSTM water forecast + synthetic bathymetry/graph scenario; forecast profile re-anchored at departure",
        "limitations": [
            "Độ sâu, graph và bề rộng là giả lập; không thay thế khảo sát đáy hoặc thông báo luồng.",
            "Mực nước đầu vào lấy từ quan trắc lịch sử; kết quả không ghi vào dữ liệu vận hành.",
            "Dải dự báo 96 bước được tái mốc theo giờ khởi hành để phục vụ báo cáo kịch bản; đây không phải dự báo vận hành theo thời gian thực.",
        ],
    }


def historical_input(runtime, source: Path, as_of: datetime | None, *, simulation_mode: bool = False):
    # The historical replay deliberately reads only raw observed water and its mask.
    metadata = json.loads((source / "metadata.json").read_text(encoding="utf-8"))
    if tuple(s["code"] for s in metadata["stations"]) != runtime.station_codes:
        raise ValueError("Thứ tự trạm dữ liệu lịch sử không khớp mô hình")
    region = source / "test"
    times = np.load(region / "timestamps_utc_ns.npy", allow_pickle=False, mmap_mode="r")
    end = len(times) if as_of is None else int(np.searchsorted(times, pd.Timestamp(as_of).value, side="right"))
    if as_of is not None and (pd.Timestamp(as_of).value < times[0] or pd.Timestamp(as_of).value > times[-1]):
        raise ValueError("Mốc phát lại phải thuộc tập test lịch sử")
    if end < 288:
        raise ValueError("Không đủ 288 bước lịch sử trước mốc mô phỏng")
    timeline = pd.to_datetime(times[end - 288:end], utc=True)
    if np.any(np.diff(timeline.asi8) != 900_000_000_000):
        raise ValueError("Chuỗi lịch sử không liên tục theo bước 15 phút")
    water = np.load(region / "Y_raw_base.npy", allow_pickle=False, mmap_mode="r")[end - 288:end]
    mask = np.load(region / "target_mask_base.npy", allow_pickle=False, mmap_mode="r")[end - 288:end]
    if water.shape != (288, 5) or mask.shape != water.shape or not np.any(mask, axis=0).all():
        raise ValueError("Thiếu quan trắc lịch sử cho một hoặc nhiều trạm")
    tensor, diagnostics = build_online_dynamic_features(
        runtime, timeline, water, mask, simulation_mode=simulation_mode
    )
    return tensor, timeline[-1].to_pydatetime(), diagnostics


@router.post("/scenarios/{scenario_id}/run")
def run(scenario_id: uuid.UUID, request: SimulationRequest, db: Session = Depends(get_db)):
    scenario = scenario_or_404(scenario_id)
    model = db.get(ModelVersion, request.model_id)
    if not model or not model.artifact_path or model.engine != "torch_gnn_lstm_v1":
        raise HTTPException(422, "Chọn model GNN–LSTM core đã huấn luyện và import")
    try:
        runtime = load_gnn_lstm_model(resolve_model_artifact(model))
        if request.water_source == "historical":
            x, cutoff, diagnostics = historical_input(runtime, HISTORICAL_SOURCE, request.as_of, simulation_mode=True)
        else:
            from .forecasting import _gnn_history
            from .models import utc_now
            x, _, _, cutoff, _, diagnostics = _gnn_history(
                db, runtime, request.as_of or utc_now(), simulation_mode=True
            )
        graph = legacy_graph_tensors(scenario, runtime)
        scenario_runtime = replace(runtime, node_features=graph["node_features"],
                                   edge_index=graph["edge_index"], edge_attr=graph["edge_attr"])
        predicted = scenario_runtime.predict(x)
        reference = runtime.predict(x)
        journey = None
        if request.route_id or request.vessel_id:
            if not request.route_id or not request.vessel_id:
                raise ValueError("Phân tích hành trình cần chọn cả tuyến và phương tiện")
            route = db.get(Route, request.route_id)
            vessel = db.get(Vessel, request.vessel_id)
            if not route or not vessel:
                raise ValueError("Không tìm thấy tuyến hoặc phương tiện đã chọn")
            departure = request.departure_at or (cutoff + timedelta(minutes=15))
            if departure.tzinfo is None or departure.utcoffset() is None:
                raise ValueError("departure_at phải có múi giờ")
            journey = _journey_analysis(
                scenario, predicted, cutoff, route, vessel,
                departure.astimezone(timezone.utc), request.draft_m,
                request.clearance_m, request.report_title,
            )
    except (ValueError, OSError, KeyError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    values = []
    output_anchor = departure.astimezone(timezone.utc) if journey else cutoff
    for step in range(96):
        target = (output_anchor + timedelta(minutes=step * 15)).isoformat()
        for i, node in enumerate(scenario["nodes"]):
            level = float(predicted[step, i])
            depth = level - node["bottom_elevation_m"]
            values.append({"station_id": node["station_id"], "target_at": target,
                           "water_level_m": level, "available_depth_m": depth,
                           "clearance_margin_m": depth - request.draft_m - request.clearance_m,
                           "change_from_training_graph_m": float(predicted[step, i] - reference[step, i])})
    return {"scenario_id": scenario["id"], "scenario_sha256": scenario["content_sha256"],
            "model_id": model.id, "simulation_only": True, "water_source": request.water_source,
            "input_end_at": cutoff.isoformat(),
            "simulation_start_at": output_anchor.isoformat(),
            "diagnostics": diagnostics, "values": values,
            "journey_analysis": journey,
            "notes": ["Kết quả mô phỏng GNN–LSTM với hình học giả lập, không ghi vào quan trắc/dự báo vận hành.",
                      "Chênh lệch so với graph huấn luyện là phép thử độ nhạy; cần dữ liệu huấn luyện biến thiên hình học để kiểm chứng tác động."]}
