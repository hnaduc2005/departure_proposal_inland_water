from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .journey_simulation_engine import run_simulation
from .mock_journey_data import (
    FORECAST_RUN,
    NODES,
    ROUTE,
    SEGMENTS,
    VESSELS,
    forecast_values,
    get_forecast_run,
    get_route,
    get_vessel,
    get_water_level,
    simulation_config,
)


router = APIRouter(prefix="/api/simulation", tags=["journey-simulation"])
route_router = APIRouter(prefix="/api/routes", tags=["journey-simulation"])
forecast_router = APIRouter(prefix="/api/forecast", tags=["journey-forecast"])
_RUNS: dict[str, dict] = {}
_RUN_REQUESTS: dict[str, dict] = {}


class SimulationConfiguration(BaseModel):
    requiredUKC: float = Field(default=0.30, ge=0.05, le=2.0)
    speedStep: float = Field(default=2.0, ge=0.5, le=5.0)
    simulationMode: Literal["DEMO"] = "DEMO"


class SimulationRunRequest(BaseModel):
    routeId: str = Field(min_length=1, max_length=64)
    vesselId: str = Field(min_length=1, max_length=64)
    departureTime: datetime
    forecastRunId: str = Field(default=str(FORECAST_RUN["id"]), min_length=1, max_length=96)
    configuration: SimulationConfiguration = Field(default_factory=SimulationConfiguration)


def _execute(request: SimulationRunRequest) -> dict:
    try:
        result = run_simulation(
            route_id=request.routeId,
            vessel_id=request.vesselId,
            departure_time=request.departureTime,
            forecast_run_id=request.forecastRunId,
            configuration=request.configuration.model_dump(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _RUNS[result["simulationId"]] = result
    _RUN_REQUESTS[result["simulationId"]] = request.model_dump(mode="json")
    return result


@router.get("/config")
def get_simulation_config():
    return simulation_config()


@router.get("/routes")
def get_simulation_routes():
    return [get_route(str(ROUTE["id"]))]


@router.get("/vessels")
def get_simulation_vessels():
    return VESSELS


@router.post("/run")
def run_journey_simulation(request: SimulationRunRequest):
    return _execute(request)


@router.get("/water-level")
def get_mock_water_level(
    node_id: str = Query(min_length=1),
    timestamp: datetime = Query(),
    forecast_run_id: str = Query(default=str(FORECAST_RUN["id"])),
):
    node = next((item for item in NODES if item["id"] == node_id), None)
    if node is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy node mô phỏng")
    level = get_water_level(node_id, timestamp, forecast_run_id)
    return {
        "nodeId": node_id,
        "timestamp": timestamp.isoformat(),
        "waterLevelM": level,
        "interpolation": "LINEAR_15_MINUTE",
        "model": "GNN-LSTM",
        "dataMode": "MOCK",
    }


@router.get("/{simulation_id}")
def get_simulation(simulation_id: str):
    result = _RUNS.get(simulation_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy lượt mô phỏng")
    return result


@router.post("/{simulation_id}/reset")
def reset_simulation(simulation_id: str):
    payload = _RUN_REQUESTS.get(simulation_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy lượt mô phỏng")
    return _execute(SimulationRunRequest.model_validate(payload))


@route_router.get("/{route_id}")
def get_route_detail(route_id: str):
    route = get_route(route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tuyến mô phỏng")
    return route


@route_router.get("/{route_id}/nodes")
def get_route_nodes(route_id: str):
    if get_route(route_id) is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tuyến mô phỏng")
    return NODES


@route_router.get("/{route_id}/segments")
def get_route_segments(route_id: str, vessel_id: str | None = None):
    if get_route(route_id) is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tuyến mô phỏng")
    if vessel_id and get_vessel(vessel_id) is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy phương tiện mô phỏng")
    return SEGMENTS


@route_router.get("/{route_id}/simulation-detail")
def get_route_simulation_detail(route_id: str):
    route = get_route(route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy tuyến mô phỏng")
    return {**route, "routeType": "MOCK", "operationalRouteId": ROUTE["id"]}


@forecast_router.get("/runs")
def list_forecast_runs():
    return [FORECAST_RUN]


@forecast_router.get("/{run_id}")
def get_forecast(run_id: str):
    run = get_forecast_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy lượt dự báo GNN-LSTM")
    return {**run, "values": forecast_values(run_id)}
