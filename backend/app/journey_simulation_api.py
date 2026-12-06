from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .journey_context import (NOTICE, ForecastSnapshot, simulation_route, evaluate_journey,
                              latest_simulation_forecast, vessel_profile)
from .models import ForecastRun, PipelineRun, Vessel
from .schemas import JourneyVesselParameters

router = APIRouter(prefix="/api/simulation", tags=["journey-simulation"])
route_router = APIRouter(prefix="/api/routes", tags=["journey-simulation"])
forecast_router = APIRouter(prefix="/api/forecast", tags=["journey-forecast"])
_RUNS: OrderedDict[str, dict] = OrderedDict()


class SimulationConfiguration(BaseModel):
    fillBedGaps: bool = False
    checkBridges: bool = False
    requiredUKC: float | None = Field(default=None, ge=0.05, le=2.0)
    speedStep: float = Field(default=2.0, ge=0.5, le=5.0)
    simulationMode: Literal["LIVE", "AUTO", "HISTORICAL"] = "AUTO"


class SimulationRunRequest(BaseModel):
    routeId: Literal["r1"] = "r1"
    vesselId: str = Field(min_length=1, max_length=64)
    departureTime: datetime
    forecastRunId: str | None = Field(default=None, max_length=96)
    pinForecast: bool = False
    contextVersion: str | None = Field(default=None, max_length=64)
    vesselParameters: JourneyVesselParameters | None = None
    includePlaybackHydrology: bool = False
    includeLongitudinalProfile: bool = False
    configuration: SimulationConfiguration = Field(default_factory=SimulationConfiguration)


@router.get("/config")
def get_simulation_config(db: Session = Depends(get_db)):
    route = simulation_route(db, "r1")
    vessels = [vessel_profile(row) for row in db.scalars(select(Vessel).where(Vessel.active.is_(True)).order_by(Vessel.id))]
    snapshot = ForecastSnapshot(db, latest_simulation_forecast(db), scope="simulation")
    pipeline = db.scalar(select(PipelineRun).order_by(PipelineRun.started_at.desc()).limit(1))
    departure = datetime.now(timezone.utc) + timedelta(minutes=30)
    if snapshot.start and snapshot.start > departure:
        departure = snapshot.start
    return {"dataMode": "LIVE_WITH_ASSUMPTIONS", "dataNotice": route.get("dataNotice", NOTICE),
            "model": snapshot.metadata["modelName"], "routes": [route], "vessels": vessels,
            "forecastRuns": [snapshot.metadata] if snapshot.run else [],
            "forecastIssue": snapshot.issue,
            "pipelineIssue": pipeline.error_message if pipeline and pipeline.status in {"failed", "skipped", "partial"} else None,
            "defaults": {"routeId": route["id"], "vesselId": vessels[0]["id"] if vessels else "",
                         "departureTime": departure.replace(second=0, microsecond=0).isoformat(),
                         "forecastRunId": snapshot.metadata["id"],
                         "configuration": {"requiredUKC": (vessels[0]["requiredUKCM"] or 0.3) if vessels else 0.3,
                                           "speedStep": 2.0, "simulationMode": "LIVE", "fillBedGaps": True}}}


@router.get("/routes")
def get_simulation_routes(db: Session = Depends(get_db)):
    return [simulation_route(db, "r1")]


@router.get("/vessels")
def get_simulation_vessels(db: Session = Depends(get_db)):
    return [vessel_profile(row) for row in db.scalars(select(Vessel).where(Vessel.active.is_(True)).order_by(Vessel.id))]


@router.post("/run")
def run_journey_simulation(request: SimulationRunRequest, db: Session = Depends(get_db)):
    try:
        result = evaluate_journey(db, route_id=request.routeId, vessel_id=request.vesselId,
                                  departure_time=request.departureTime, forecast_id=request.forecastRunId,
                                  required_ukc=request.configuration.requiredUKC,
                                  speed_step=request.configuration.speedStep,
                                  expected_context_version=request.contextVersion,
                                  vessel_parameters=request.vesselParameters,
                                  fill_bed_gaps=request.configuration.fillBedGaps,
                                  check_bridges=request.configuration.checkBridges,
                                  pin_forecast=request.pinForecast,
                                  include_playback_hydrology=request.includePlaybackHydrology,
                                  include_longitudinal_profile=request.includeLongitudinalProfile)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _RUNS[result["simulationId"]] = result
    while len(_RUNS) > 128:
        _RUNS.popitem(last=False)
    return result


@router.get("/water-level")
def get_water_level(node_id: str = Query(min_length=1), timestamp: datetime = Query(),
                    forecast_run_id: str | None = None, db: Session = Depends(get_db)):
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise HTTPException(422, "timestamp phải có múi giờ")
    route = simulation_route(db, "r1")
    node = next((row for row in route["nodes"] if row["id"] == node_id), None)
    if node is None:
        raise HTTPException(404, "Không tìm thấy node mô phỏng")
    run = db.get(ForecastRun, forecast_run_id) if forecast_run_id else latest_simulation_forecast(db)
    if forecast_run_id and run is None:
        raise HTTPException(404, "Không tìm thấy lượt dự báo")
    snapshot = ForecastSnapshot(db, run, scope="simulation")
    reading = snapshot.reading(node, timestamp, route.get("surveyIntegration", {}).get("waterOffsets"))
    return {"nodeId": node_id, "timestamp": timestamp.isoformat(), "waterLevelM": reading["predicted"],
            "lowerWaterLevelM": reading["lower"], "upperWaterLevelM": reading["upper"],
            "interpolation": snapshot.metadata["spatialMethod"], "model": snapshot.metadata["modelName"],
            "forecastRunId": snapshot.metadata["id"], "dataMode": "LIVE_WITH_ASSUMPTIONS",
            "unavailableReason": snapshot.issue}


@router.get("/{simulation_id}")
def get_simulation(simulation_id: str):
    result = _RUNS.get(simulation_id)
    if result is None:
        raise HTTPException(404, "Không tìm thấy lượt mô phỏng; hãy chạy lại sau khi backend khởi động")
    return result


@router.post("/{simulation_id}/reset")
def reset_simulation(simulation_id: str):
    # Reset playback against the original immutable result, never a new forecast.
    return get_simulation(simulation_id)


@route_router.get("/{route_id}")
def get_route_detail(route_id: str, db: Session = Depends(get_db)):
    try:
        return simulation_route(db, route_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@route_router.get("/{route_id}/nodes")
def get_route_nodes(route_id: str, db: Session = Depends(get_db)):
    return get_route_detail(route_id, db)["nodes"]


@route_router.get("/{route_id}/segments")
def get_route_segments(route_id: str, vessel_id: str | None = None, db: Session = Depends(get_db)):
    if vessel_id:
        vessel = db.get(Vessel, vessel_id)
        if vessel is None or not vessel.active:
            raise HTTPException(404, "Không tìm thấy phương tiện")
    return get_route_detail(route_id, db)["segments"]


@route_router.get("/{route_id}/simulation-detail")
def get_route_simulation_detail(route_id: str, db: Session = Depends(get_db)):
    route = get_route_detail(route_id, db)
    return {**route, "routeType": route["bathymetrySource"], "operationalRouteId": route_id}


@forecast_router.get("/runs")
def list_forecast_runs(db: Session = Depends(get_db)):
    run = latest_simulation_forecast(db)
    return [ForecastSnapshot(db, run, scope="simulation").metadata] if run else []


@forecast_router.get("/{run_id}")
def get_forecast(run_id: str, db: Session = Depends(get_db)):
    run = db.get(ForecastRun, run_id)
    if run is None:
        raise HTTPException(404, "Không tìm thấy lượt dự báo")
    snapshot = ForecastSnapshot(db, run, scope="simulation")
    route = simulation_route(db, "r1")
    times = sorted({point[0] for points in snapshot.series.values() for point in points})
    return {**snapshot.metadata, "values": [
        {"runId": run.id, "nodeId": node["id"], "timestamp": at.isoformat(),
         "waterLevel": snapshot.reading(node, at, route.get("surveyIntegration", {}).get("waterOffsets"))["predicted"], "dataSource": "MODEL_IDW"}
        for at in times for node in route["nodes"]]}
