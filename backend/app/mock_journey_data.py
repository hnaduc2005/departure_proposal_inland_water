"""Deterministic research data for the journey-simulation contract.

The objects in this module mirror the shape expected from a future production
GNN-LSTM inference/bathymetry provider. No operational observation, AIS/GPS
position, or surveyed bathymetry is represented here.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any


ICT = timezone(timedelta(hours=7))
MOCK_DATA_NOTICE = (
    "Research Prototype — dữ liệu mô phỏng phục vụ nghiên cứu; không phải số liệu "
    "khai thác, khảo sát luồng, AIS/GPS hoặc căn cứ điều hành thực tế."
)

ROUTE = {
    "id": "r1",
    "name": "Sông Hậu – Route Demo",
    "riverName": "Sông Hậu",
    "river": "Sông Hậu",
    "startName": "Châu Đốc",
    "destinationName": "Cần Thơ",
    "origin": "Châu Đốc",
    "destination": "Cần Thơ",
    "totalLengthKm": 60.4,
    "bathymetrySource": "MOCK",
}

VESSELS = [
    {
        "id": "vessel-01",
        "name": "Tàu hàng mô phỏng 01",
        "type": "Cargo Vessel",
        "lengthM": 60.0,
        "widthM": 10.0,
        "draftM": 2.0,
        "minSpeedKmh": 6.0,
        "maxSpeedKmh": 14.0,
        "defaultSpeedKmh": 12.0,
        "speedKmh": 12.0,
        "dataSource": "MOCK",
    },
    {
        "id": "vessel-02",
        "name": "Sà lan mô phỏng 02",
        "type": "River Barge",
        "lengthM": 72.0,
        "widthM": 12.0,
        "draftM": 2.2,
        "minSpeedKmh": 5.0,
        "maxSpeedKmh": 11.0,
        "defaultSpeedKmh": 10.0,
        "speedKmh": 10.0,
        "dataSource": "MOCK",
    },
    {
        "id": "vessel-03",
        "name": "Tàu container mô phỏng 03",
        "type": "Container Vessel",
        "lengthM": 86.0,
        "widthM": 14.0,
        "draftM": 2.35,
        "minSpeedKmh": 6.0,
        "maxSpeedKmh": 13.0,
        "defaultSpeedKmh": 11.0,
        "speedKmh": 11.0,
        "dataSource": "MOCK",
    },
]

# id, name, lat, lon, chainage, x, z, base water level, bed elevation, width
_NODE_BLUEPRINTS = [
    ("node-01", "Châu Đốc", 10.7053, 105.1335, 0.0, -30.0, 2.8, 1.82, -1.55, 7.0),
    ("node-02", "Cồn Tiên", 10.6460, 105.1802, 5.4, -24.4, 0.9, 1.79, -1.42, 7.4),
    ("node-03", "Mỹ Hòa Hưng", 10.5867, 105.2304, 10.8, -19.0, -2.1, 1.73, -1.30, 6.8),
    ("node-04", "Vàm Nao – nút thắt", 10.5261, 105.2829, 16.2, -13.2, -0.6, 1.45, -0.89, 5.2),
    ("node-05", "Mỹ Hội Đông", 10.4665, 105.3372, 22.0, -7.7, 2.3, 1.66, -1.12, 6.1),
    ("node-06", "Bình Đức", 10.4096, 105.3970, 27.1, -2.0, 3.4, 1.58, -0.90, 5.7),
    ("node-07", "Long Xuyên", 10.3511, 105.4568, 33.0, 4.0, 1.4, 1.62, -1.20, 6.6),
    ("node-08", "Mỹ Thới", 10.2929, 105.5181, 38.6, 9.4, -2.2, 1.55, -0.98, 5.9),
    ("node-09", "Thốt Nốt", 10.2348, 105.5797, 44.2, 15.2, -3.0, 1.60, -1.28, 6.8),
    ("node-10", "Ô Môn", 10.1767, 105.6410, 49.5, 20.3, -0.7, 1.58, -1.20, 6.4),
    ("node-11", "Bình Thủy", 10.1160, 105.7115, 55.0, 25.6, 2.0, 1.54, -1.12, 6.2),
    ("node-12", "Cần Thơ", 10.0529, 105.7871, 60.4, 30.0, 0.2, 1.50, -1.42, 7.2),
]


def _node_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, values in enumerate(_NODE_BLUEPRINTS, start=1):
        node_id, name, lat, lon, distance, x, z, base_level, bed, width = values
        rows.append(
            {
                "id": node_id,
                "routeId": ROUTE["id"],
                "index": index - 1,
                "sequence": index,
                "name": name,
                "latitude": lat,
                "longitude": lon,
                "distanceFromStartKm": distance,
                "position3D": {"x": x, "y": 0.30, "z": z},
                "channelBedElevationM": bed,
                "riverWidthScene": width,
                "baseWaterLevelM": base_level,
                "bathymetrySource": "MOCK",
            }
        )
    return rows


NODES = _node_rows()


def _segment_rows() -> list[dict[str, Any]]:
    # Segment 03 is the deliberate bottleneck; Segment 05 is near-threshold.
    limits = [
        (7.0, 14.0, 12.0, "DEEP"),
        (7.0, 13.0, 12.0, "DEEP"),
        (6.0, 12.0, 12.0, "BOTTLENECK"),
        (7.0, 13.0, 11.0, "MEDIUM"),
        (6.0, 12.0, 11.0, "SHALLOW"),
        (7.0, 13.0, 12.0, "MEDIUM"),
        (6.0, 12.0, 11.0, "SHALLOW"),
        (7.0, 13.0, 12.0, "DEEP"),
        (7.0, 13.0, 12.0, "MEDIUM"),
        (6.0, 12.0, 11.0, "MEDIUM"),
        (7.0, 13.0, 12.0, "DEEP"),
    ]
    rows: list[dict[str, Any]] = []
    for index, (start, end) in enumerate(zip(NODES, NODES[1:]), start=1):
        min_speed, max_speed, default_speed, classification = limits[index - 1]
        rows.append(
            {
                "id": f"segment-{index:02d}",
                "routeId": ROUTE["id"],
                "index": index - 1,
                "sequence": index,
                "name": f"Segment {index:02d}",
                "startNodeId": start["id"],
                "endNodeId": end["id"],
                "lengthKm": round(end["distanceFromStartKm"] - start["distanceFromStartKm"], 2),
                "minSpeedKmh": min_speed,
                "maxSpeedKmh": max_speed,
                "defaultSpeedKmh": default_speed,
                "channelBedElevationM": max(
                    float(start["channelBedElevationM"]),
                    float(end["channelBedElevationM"]),
                ),
                "classification": classification,
                "bathymetrySource": "MOCK",
            }
        )
    return rows


SEGMENTS = _segment_rows()

FORECAST_RUN = {
    "id": "gnn-lstm-mock-20260921-0600",
    "modelName": "GNN-LSTM",
    "forecastStartTime": "2026-09-21T06:00:00+07:00",
    "horizonMinutes": 1440,
    "timestepMinutes": 15,
    "createdAt": "2026-09-21T05:58:00+07:00",
    "status": "COMPLETED",
    "dataSource": "MOCK",
    "sourceStations": ["Tân Châu", "Châu Đốc", "Vàm Nao", "Mỹ Thuận", "Cần Thơ"],
}


def get_route(route_id: str) -> dict[str, Any] | None:
    if route_id != ROUTE["id"]:
        return None
    return {
        **ROUTE,
        "geometry": [[node["longitude"], node["latitude"]] for node in NODES],
        "nodes": NODES,
        "segments": SEGMENTS,
    }


def get_vessel(vessel_id: str) -> dict[str, Any] | None:
    return next((item for item in VESSELS if item["id"] == vessel_id), None)


def get_forecast_run(run_id: str) -> dict[str, Any] | None:
    return FORECAST_RUN if run_id == FORECAST_RUN["id"] else None


def _forecast_level(node: dict[str, Any], timestamp: datetime) -> float:
    """Synthetic spatial-temporal output of the replaceable mock GNN-LSTM."""
    local_time = timestamp.astimezone(ICT)
    origin = datetime(2026, 9, 21, 6, 0, tzinfo=ICT)
    elapsed_hours = (local_time - origin).total_seconds() / 3600
    sequence = int(node["sequence"])
    primary = 0.06 * math.sin(math.tau * elapsed_hours / 12 + sequence * 0.13)
    secondary = 0.012 * math.cos(math.tau * elapsed_hours / 6 - sequence * 0.09)
    return round(float(node["baseWaterLevelM"]) + primary + secondary, 4)


def forecast_values(run_id: str) -> list[dict[str, Any]]:
    run = get_forecast_run(run_id)
    if run is None:
        raise ValueError("Không tìm thấy lượt dự báo GNN-LSTM")
    start = datetime.fromisoformat(str(run["forecastStartTime"]))
    step = int(run["timestepMinutes"])
    count = int(run["horizonMinutes"]) // step + 1
    return [
        {
            "runId": run_id,
            "nodeId": node["id"],
            "timestamp": (start + timedelta(minutes=offset * step)).isoformat(),
            "waterLevel": _forecast_level(node, start + timedelta(minutes=offset * step)),
            "dataSource": "MOCK_GNN_LSTM",
        }
        for offset in range(count)
        for node in NODES
    ]


def get_water_level(node_id: str, timestamp: datetime, run_id: str) -> float | None:
    """Interpolate between the two surrounding 15-minute forecast values."""
    run = get_forecast_run(run_id)
    node = next((item for item in NODES if item["id"] == node_id), None)
    if run is None or node is None:
        return None
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        timestamp = timestamp.replace(tzinfo=ICT)
    start = datetime.fromisoformat(str(run["forecastStartTime"]))
    end = start + timedelta(minutes=int(run["horizonMinutes"]))
    current = timestamp.astimezone(ICT)
    if current < start or current > end:
        return None
    step_minutes = int(run["timestepMinutes"])
    elapsed_minutes = (current - start).total_seconds() / 60
    lower_step = math.floor(elapsed_minutes / step_minutes)
    lower_time = start + timedelta(minutes=lower_step * step_minutes)
    upper_time = min(end, lower_time + timedelta(minutes=step_minutes))
    lower = _forecast_level(node, lower_time)
    upper = _forecast_level(node, upper_time)
    interval = max(1.0, (upper_time - lower_time).total_seconds())
    ratio = (current - lower_time).total_seconds() / interval
    return round(lower + (upper - lower) * ratio, 4)


# Backward-compatible name retained for the small water-level endpoint.
def mock_water_level(node: dict[str, Any], timestamp: datetime) -> float:
    return _forecast_level(node, timestamp)


def simulation_config() -> dict[str, Any]:
    return {
        "dataMode": "MOCK",
        "dataNotice": MOCK_DATA_NOTICE,
        "model": "GNN-LSTM",
        "routes": [get_route(str(ROUTE["id"]))],
        "vessels": VESSELS,
        "forecastRuns": [FORECAST_RUN],
        "defaults": {
            "routeId": ROUTE["id"],
            "vesselId": VESSELS[0]["id"],
            "departureTime": "2026-09-21T08:00:00+07:00",
            "forecastRunId": FORECAST_RUN["id"],
            "configuration": {
                "requiredUKC": 0.30,
                "speedStep": 2.0,
                "simulationMode": "DEMO",
            },
        },
    }


def run_mock_simulation(
    *, route_id: str, vessel_id: str, departure_time: datetime
) -> dict[str, Any]:
    """Compatibility entry point delegated to the backend simulation engine."""
    from .journey_simulation_engine import run_mock_simulation as execute

    return execute(
        route_id=route_id,
        vessel_id=vessel_id,
        departure_time=departure_time,
    )
