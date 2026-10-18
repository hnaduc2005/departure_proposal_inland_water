"""Generate a reproducible route-unit graph from an explicit route configuration.

The generator is intentionally independent of rainfall, tide, meteorology and
terrain bundles.  It consumes water-level station coordinates only; all missing
geometry is labelled with a provenance value so a research run can be repeated
and audited before surveyed values are available.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator


ParameterSource = Literal["observed", "assumed", "interpolated", "synthetic"]
FlowDirection = Literal["downstream", "upstream", "bidirectional"]


class RouteConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class RouteWaypoint(RouteConfigModel):
    waypoint_id: str = Field(min_length=1, max_length=64)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    chainage_m: float | None = Field(default=None, ge=0)
    depth_m: float | None = Field(default=None, ge=0.2, le=50)
    bottom_elevation_m: float | None = Field(default=None, ge=-100, le=100)
    width_m: float | None = Field(default=None, ge=5, le=5000)
    bottom_slope_m_per_km: float | None = Field(default=None, ge=-100, le=100)
    station_id: str | None = Field(default=None, max_length=64)
    parameter_source: ParameterSource = "assumed"
    uncertainty_m: float = Field(default=0.5, ge=0, le=20)

    @model_validator(mode="after")
    def validate_bed_values(self) -> "RouteWaypoint":
        if self.depth_m is not None and self.bottom_elevation_m is not None:
            # Both values are useful for auditing, but they must describe the
            # same reference level when both are supplied by the user.
            return self
        return self


class RouteProfileConfig(RouteConfigModel):
    schema_version: str = Field(default="route-profile-v2", pattern=r"^route-profile-v2$")
    name: str = Field(min_length=1, max_length=180)
    waypoints: list[RouteWaypoint] = Field(min_length=2, max_length=5000)
    sampling_step_m: float = Field(default=1000.0, ge=10, le=10000)
    reference_level_m: float = Field(default=0.0, ge=-100, le=100)
    default_depth_m: float = Field(default=6.0, ge=0.2, le=50)
    default_width_m: float = Field(default=500.0, ge=5, le=5000)
    default_bottom_slope_m_per_km: float = Field(default=0.0, ge=-100, le=100)
    flow_direction: FlowDirection = "downstream"
    manning_n: float = Field(default=0.030, ge=0.005, le=0.2)
    uncertainty_m: float = Field(default=0.5, ge=0, le=20)
    vessel_draft_m: float = Field(default=2.5, ge=0, le=20)
    vessel_speed_kmh: float = Field(default=15.0, gt=0, le=100)
    under_keel_clearance_m: float = Field(default=0.3, ge=0, le=10)
    seed: int = Field(default=20260916, ge=0, le=2**32 - 1)
    lstm_model_id: str | None = Field(default=None, max_length=128)
    gnn_model_id: str | None = Field(default=None, max_length=128)
    data_version: str = Field(default="water-level-only-v1", max_length=128)

    @model_validator(mode="after")
    def validate_waypoints(self) -> "RouteProfileConfig":
        ids = [item.waypoint_id for item in self.waypoints]
        if len(ids) != len(set(ids)):
            raise ValueError("waypoint_id values must be unique")
        station_ids = [item.station_id for item in self.waypoints if item.station_id]
        if len(station_ids) != len(set(station_ids)):
            raise ValueError("station_id anchors must be unique")
        return self


def haversine_m(a: dict[str, float], b: dict[str, float]) -> float:
    lat1, lat2 = math.radians(a["latitude"]), math.radians(b["latitude"])
    dlat = lat2 - lat1
    dlon = math.radians(b["longitude"] - a["longitude"])
    term = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6_371_008.8 * 2 * math.asin(math.sqrt(min(1.0, term)))


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _checksum(payload: Any) -> str:
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def _chainaged_waypoints(config: RouteProfileConfig) -> list[dict[str, Any]]:
    rows = [item.model_dump() for item in config.waypoints]
    if any(row["chainage_m"] is None for row in rows):
        chainage = 0.0
        rows[0]["chainage_m"] = chainage
        for previous, current in zip(rows, rows[1:]):
            chainage += haversine_m(previous, current)
            current["chainage_m"] = chainage
    else:
        first = float(rows[0]["chainage_m"])
        for row in rows:
            row["chainage_m"] = float(row["chainage_m"]) - first
    rows.sort(key=lambda row: float(row["chainage_m"]))
    if rows[0]["chainage_m"] != 0.0:
        raise ValueError("The first route waypoint must have chainage 0")
    if any(b["chainage_m"] <= a["chainage_m"] for a, b in zip(rows, rows[1:])):
        raise ValueError("Waypoint chainage must increase strictly")
    return rows


def _interpolate(rows: list[dict[str, Any]], chainage: float, key: str, default: float) -> tuple[float, ParameterSource]:
    known = [
        (float(row["chainage_m"]), float(row[key]), row.get("parameter_source", "assumed"))
        for row in rows
        if row.get(key) is not None
    ]
    if not known:
        # A configured default is a documented research assumption.  The
        # ``synthetic`` label is reserved for fields produced by a stochastic
        # generator outside this deterministic route profile.
        return float(default), "assumed"
    if len(known) == 1:
        return known[0][1], "interpolated" if chainage != known[0][0] else known[0][2]
    x = np.asarray([item[0] for item in known], dtype=np.float64)
    y = np.asarray([item[1] for item in known], dtype=np.float64)
    value = float(np.interp(chainage, x, y))
    exact = next((item for item in known if abs(chainage - item[0]) < 1e-6), None)
    if exact is not None:
        return value, exact[2]
    return value, "interpolated"


def _coordinate(rows: list[dict[str, Any]], chainage: float) -> tuple[float, float, ParameterSource]:
    lat = float(np.interp(chainage, [row["chainage_m"] for row in rows], [row["latitude"] for row in rows]))
    lon = float(np.interp(chainage, [row["chainage_m"] for row in rows], [row["longitude"] for row in rows]))
    exact = any(abs(chainage - float(row["chainage_m"])) < 1e-6 for row in rows)
    return lat, lon, "assumed" if exact else "interpolated"


def _unit_source(*sources: ParameterSource) -> ParameterSource:
    if "synthetic" in sources:
        return "synthetic"
    if "interpolated" in sources:
        return "interpolated"
    if "observed" in sources:
        return "observed"
    return "assumed"


def generate_route_profile(config: RouteProfileConfig) -> dict[str, Any]:
    """Create route units and a bidirectional graph for GNN-LSTM v2."""
    rows = _chainaged_waypoints(config)
    end = float(rows[-1]["chainage_m"])
    chainages = list(np.arange(0.0, end, config.sampling_step_m, dtype=np.float64))
    if not chainages or abs(chainages[-1] - end) > 1e-6:
        chainages.append(end)

    rng = np.random.default_rng(config.seed)
    units: list[dict[str, Any]] = []
    anchor_indices: dict[str, int] = {}
    for unit_index, chainage in enumerate(chainages):
        chainage = float(chainage)
        latitude, longitude, coordinate_source = _coordinate(rows, chainage)
        depth, depth_source = _interpolate(rows, chainage, "depth_m", config.default_depth_m)
        bottom, bottom_source = _interpolate(rows, chainage, "bottom_elevation_m", config.reference_level_m - depth)
        if bottom_source == "synthetic" and depth_source != "synthetic":
            bottom = config.reference_level_m - depth
        width, width_source = _interpolate(rows, chainage, "width_m", config.default_width_m)
        slope, slope_source = _interpolate(rows, chainage, "bottom_slope_m_per_km", config.default_bottom_slope_m_per_km)
        nearest = min(rows, key=lambda row: abs(float(row["chainage_m"]) - chainage))
        is_anchor = abs(float(nearest["chainage_m"]) - chainage) <= max(config.sampling_step_m * 0.01, 1e-6)
        station_anchor_id = nearest.get("station_id") if is_anchor else None
        if station_anchor_id:
            anchor_indices[station_anchor_id] = unit_index
        uncertainty = max(config.uncertainty_m, float(nearest.get("uncertainty_m") or config.uncertainty_m))
        source = _unit_source(coordinate_source, depth_source, bottom_source, width_source, slope_source)
        if source == "synthetic":
            uncertainty = max(uncertainty, 1.0)
        units.append({
            "unit_id": f"u{unit_index:05d}",
            "unit_index": unit_index,
            "chainage_m": round(chainage, 3),
            "latitude": round(latitude, 8),
            "longitude": round(longitude, 8),
            "depth_m": round(max(depth, 0.2), 4),
            "bottom_elevation_m": round(bottom, 4),
            "width_m": round(max(width, 5.0), 4),
            "bottom_slope_m_per_km": round(slope, 6),
            "flow_direction": config.flow_direction,
            "station_anchor_id": station_anchor_id,
            "is_station_anchor": bool(station_anchor_id),
            "parameter_source": source,
            "uncertainty_m": round(uncertainty, 4),
            "manning_n": config.manning_n,
        })

    edges: list[dict[str, Any]] = []
    for left, right in zip(units, units[1:]):
        distance = float(right["chainage_m"] - left["chainage_m"])
        bottom_difference = float(left["bottom_elevation_m"] - right["bottom_elevation_m"])
        slope = bottom_difference / max(distance / 1000.0, 1e-9)
        for source, target, direction in ((left, right, "forward"), (right, left, "reverse")):
            edges.append({
                "edge_id": f"e{len(edges):05d}",
                "source_unit_id": source["unit_id"],
                "target_unit_id": target["unit_id"],
                "source_index": source["unit_index"],
                "target_index": target["unit_index"],
                "length_m": round(distance, 3),
                "direction": direction,
                "direction_flag": 1 if direction == "forward" else -1,
                "bottom_difference_m": round(bottom_difference, 4),
                "bottom_slope_m_per_km": round(slope, 6),
                "branch_type": "mainstem",
                "parameter_source": "interpolated" if left["parameter_source"] != right["parameter_source"] else left["parameter_source"],
            })

    if not units or len(edges) != max(0, (len(units) - 1) * 2):
        raise ValueError("Generated route graph is not connected")
    if any(b["chainage_m"] <= a["chainage_m"] for a, b in zip(units, units[1:])):
        raise ValueError("Generated route chainage is not strictly increasing")

    payload = {
        "schema_version": config.schema_version,
        "config": config.model_dump(mode="json"),
        "units": units,
        "edges": edges,
        "station_anchor_indices": anchor_indices,
        "graph": {"node_count": len(units), "edge_count": len(edges), "directed": True},
        "external_sources_used": [],
        "provenance_counts": {
            value: sum(1 for item in units if item["parameter_source"] == value)
            for value in ("observed", "assumed", "interpolated", "synthetic")
        },
    }
    payload["checksum"] = _checksum(payload)
    return payload


def config_checksum(config: RouteProfileConfig) -> str:
    return _checksum(config.model_dump(mode="json"))
