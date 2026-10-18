"""Reproducible synthetic river geometry for the five-station GNN contract.

Water observations never pass through the synthetic generator. Scenario graph
scaling uses fixed physical units, shared by training and scenario inference.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .config import DATA_DIR
from .gnn_artifact import (
    CORE_SCHEMA_VERSION, CORE_DYNAMIC_FEATURES, CORE_STATIC_FEATURES,
    CORE_EDGE_FEATURES, STATION_IDS, STATION_CODES,
    _EXPECTED_STATIC_FEATURES, _EXPECTED_EDGE_FEATURES,
)

SCENARIO_DIR = DATA_DIR / "simulation_scenarios"
BASE_LINKS = ((0, 2), (0, 3), (1, 4), (2, 4))
STATIC_MEAN = np.array([10.0, 105.0, 0.0, 0.0], dtype=np.float32)
STATIC_SCALE = np.array([1.0, 1.0, 10.0, 1000.0], dtype=np.float32)
EDGE_SCALE = np.array([100.0, 1.0, 1.0, 10.0, 1.0], dtype=np.float32)


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class NodeDesign(StrictInput):
    station_id: Literal["tc", "cd", "vn", "mt", "ct"]
    depth_m: float | None = Field(default=None, ge=0.2, le=50)
    width_m: float | None = Field(default=None, ge=5, le=5000)


class LinkDesign(StrictInput):
    source: int = Field(ge=0, le=4)
    target: int = Field(ge=0, le=4)
    length_km: float = Field(gt=0, le=1000)


class ScenarioDesign(StrictInput):
    name: str = Field(default="Kịch bản sông giả lập", min_length=1, max_length=120)
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    reference_level_m: float = Field(default=0, ge=-20, le=30)
    mean_depth_m: float = Field(default=6, ge=0.2, le=50)
    depth_variation_m: float = Field(default=1, ge=0, le=10)
    mean_width_m: float = Field(default=500, ge=5, le=5000)
    width_variation_pct: float = Field(default=15, ge=0, le=80)
    length_multiplier: float = Field(default=1.2, ge=1, le=5)
    nodes: list[NodeDesign] = Field(default_factory=list, max_length=5)
    links: list[LinkDesign] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def unique_designs(self):
        if len({n.station_id for n in self.nodes}) != len(self.nodes):
            raise ValueError("Mỗi trạm chỉ được cấu hình một lần")
        pairs = [(e.source, e.target) for e in self.links]
        if len(set(pairs)) != len(pairs) or any(p not in BASE_LINKS for p in pairs):
            raise ValueError("Liên kết phải thuộc 4 nhánh của hợp đồng GNN–LSTM, không trùng lặp")
        if self.mean_depth_m - self.depth_variation_m < 0.2 or self.mean_depth_m + self.depth_variation_m > 50:
            raise ValueError("Khoảng độ sâu giả lập phải nằm trong 0,2–50 m")
        if self.mean_width_m * (1 - self.width_variation_pct / 100) < 5 or self.mean_width_m * (1 + self.width_variation_pct / 100) > 5000:
            raise ValueError("Khoảng bề rộng giả lập phải nằm trong 5–5.000 m")
        return self


def haversine_km(a: dict, b: dict) -> float:
    lat1, lat2 = math.radians(a["latitude"]), math.radians(b["latitude"])
    dlat, dlon = lat2 - lat1, math.radians(b["longitude"] - a["longitude"])
    term = math.sin(dlat / 2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2)**2
    return 6371.0088 * 2 * math.asin(math.sqrt(min(1, term)))


def generate_scenario(design: ScenarioDesign, stations: list[dict]) -> dict:
    by_id = {s["id"]: s for s in stations}
    if any(sid not in by_id for sid in STATION_IDS):
        raise ValueError("Cần đủ tọa độ 5 trạm của mô hình")
    rng = np.random.default_rng(design.seed)
    overrides = {n.station_id: n for n in design.nodes}
    nodes = []
    for index, (sid, code) in enumerate(zip(STATION_IDS, STATION_CODES, strict=True)):
        s = by_id[sid]
        lat, lon = float(s["latitude"]), float(s["longitude"])
        if not math.isfinite(lat) or not math.isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise ValueError(f"Tọa độ trạm {sid} không hợp lệ")
        depth = design.mean_depth_m + rng.uniform(-design.depth_variation_m, design.depth_variation_m)
        width = design.mean_width_m * (1 + rng.uniform(-1, 1) * design.width_variation_pct / 100)
        override = overrides.get(sid)
        if override:
            depth = override.depth_m if override.depth_m is not None else depth
            width = override.width_m if override.width_m is not None else width
        nodes.append({
            "index": index, "station_id": sid, "code": code, "name": s["name"],
            "latitude": lat, "longitude": lon, "depth_m": round(float(depth), 4),
            "bottom_elevation_m": round(design.reference_level_m - float(depth), 4),
            "width_m": round(float(width), 4), "coordinate_source": "station_reference",
            "hydraulic_source": "synthetic",
        })
    lengths = {(e.source, e.target): e.length_km for e in design.links}
    edges = []
    for source, target in BASE_LINKS:
        straight = haversine_km(nodes[source], nodes[target])
        length = lengths.get((source, target), straight * design.length_multiplier)
        if length < straight:
            raise ValueError(f"Chiều dài nhánh {source} → {target} phải ≥ khoảng cách thẳng {straight:.3f} km")
        for start, end, direction, reverse in ((source, target, 1, 0), (target, source, -1, 1)):
            delta = nodes[start]["bottom_elevation_m"] - nodes[end]["bottom_elevation_m"]
            edges.append({"source": start, "target": end, "length_km": round(length, 6),
                          "direction_flag": direction, "reverse_direction_flag": reverse,
                          "bottom_difference_m": delta, "bottom_slope_m_per_km": delta / length,
                          "provenance": "synthetic"})
    scenario = {
        "schema_version": CORE_SCHEMA_VERSION, "design": design.model_dump(),
        "nodes": nodes, "edges": edges, "simulation_only": True,
        "station_order": list(STATION_CODES),
        "features": {"dynamic": "artifact_dynamic_features (35 hoặc 49)",
                     "static": list(_EXPECTED_STATIC_FEATURES),
                     "edge": list(_EXPECTED_EDGE_FEATURES), "target": ["water_level_m"]},
        "tensor_shapes": {"X_dynamic": [288, 5, "artifact_dynamic_features"], "X_static": [5, 21],
                          "edge_index": [2, 8], "edge_attr": [8, 9], "Y": [96, 5]},
        "compatible_runtime": {"engine": "torch_gnn_lstm_v1", "input_window_steps": 288,
                                "forecast_horizon_steps": 96, "time_step_minutes": 15,
                                "dynamic_feature_counts": [35, 49], "neutral_fill": True},
        "notes": [
            "Mực nước được lấy từ quan trắc, giữ mặt nạ dữ liệu thiếu.",
            "Cao độ đáy = mực nước tham chiếu − độ sâu thiết kế; cùng hệ cao độ khi tính độ sâu khả dụng.",
            "Bốn nhánh và cạnh ngược là đồ thị giả định cho truyền thông điệp GNN, không phải khảo sát luồng.",
            "Các trường mưa, triều, khí tượng bị loại khỏi luồng và được điền trung tính + mask=0 khi mô phỏng.",
            "Graph giả lập được ánh xạ vào đúng 21 đặc trưng tĩnh và 9 đặc trưng cạnh của model đã train; không cần train lại.",
        ],
    }
    scenario["content_sha256"] = hashlib.sha256(json.dumps(scenario, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    return scenario


def graph_tensors(scenario: dict) -> dict[str, np.ndarray]:
    nodes, edges = scenario["nodes"], scenario["edges"]
    raw_static = np.array([[n["latitude"], n["longitude"], n["bottom_elevation_m"], n["width_m"]] for n in nodes], dtype=np.float32)
    raw_edge = np.array([[e[k] for k in CORE_EDGE_FEATURES] for e in edges], dtype=np.float32)
    return {
        "node_features_raw": raw_static,
        "node_features": (raw_static - STATIC_MEAN) / STATIC_SCALE,
        "edge_index": np.array([[e["source"], e["target"]] for e in edges], dtype=np.int64).T,
        "edge_attr_raw": raw_edge, "edge_attr": raw_edge / EDGE_SCALE,
    }


def _scaler_map(payload: dict | None, names: tuple[str, ...]) -> tuple[np.ndarray, np.ndarray]:
    entries = {str(item["name"]): item for item in (payload or {}).get("features", [])}
    means = np.array([float(entries.get(name, {}).get("mean", 0.0)) for name in names], dtype=np.float32)
    scales = np.array([max(float(entries.get(name, {}).get("scale", 1.0)), 1e-6) for name in names], dtype=np.float32)
    return means, scales


def legacy_graph_tensors(scenario: dict, runtime) -> dict[str, np.ndarray]:
    """Map designed geometry to the *existing* 21/9 graph tensor contract.

    Unavailable static covariates use the training scaler mean (zero after
    scaling); only coordinates, synthetic bottom/width and synthetic links are
    changed. This permits inference with an already trained artifact.
    """
    static_names = tuple(runtime.manifest["feature_names"]["static"])
    edge_names = tuple(runtime.manifest["feature_names"]["edge"])
    if static_names != tuple(_EXPECTED_STATIC_FEATURES) or edge_names != tuple(_EXPECTED_EDGE_FEATURES):
        raise ValueError("GNN artifact graph feature schema is not supported for simulation")
    static_mean, static_scale = _scaler_map(runtime.static_scaler, static_names)
    edge_mean, edge_scale = _scaler_map(runtime.edge_scaler, edge_names)
    static = np.broadcast_to(static_mean, (5, len(static_names))).copy()
    idx = {name: i for i, name in enumerate(static_names)}
    for node in scenario["nodes"]:
        i = int(node["index"])
        static[i, idx["latitude_deg"]] = float(node["latitude"])
        static[i, idx["longitude_deg"]] = float(node["longitude"])
        static[i, idx["copernicus_dem_elevation_m"]] = float(node["bottom_elevation_m"])
        static[i, idx["copernicus_dem_slope_deg"]] = 0.0
        static[i, idx["jrc_effective_water_width_proxy_m_500m_1984_2021"]] = float(node["width_m"])
        static[i, idx["jrc_permanent_water_fraction_500m_1984_2021"]] = 0.9
        static[i, idx["jrc_distance_to_permanent_water_m_1984_2021"]] = 0.0
    out_static = (static - static_mean) / static_scale

    edge = np.broadcast_to(edge_mean, (8, len(edge_names))).copy()
    eidx = {name: i for i, name in enumerate(edge_names)}
    for row, item in enumerate(scenario["edges"]):
        edge[row, eidx["length_km"]] = float(item["length_km"])
        edge[row, eidx["direction_flag"]] = float(item["direction_flag"])
        edge[row, eidx["reverse_direction_flag"]] = float(item["reverse_direction_flag"])
        edge[row, eidx["source_minus_target_dem_m"]] = float(item["bottom_difference_m"])
        edge[row, eidx["elevation_slope_m_per_km"]] = float(item["bottom_slope_m_per_km"])
        edge[row, eidx["branch_mainstem_indicator"]] = 1.0 if (item["source"], item["target"]) in ((0, 3), (1, 4)) else 0.0
        edge[row, eidx["hydrorivers_path_length_flag"]] = 0.0
    return {
        "node_features": ((static - static_mean) / static_scale).astype(np.float32),
        "edge_index": np.array([[e["source"], e["target"]] for e in scenario["edges"]], dtype=np.int64).T,
        "edge_attr": ((edge - edge_mean) / edge_scale).astype(np.float32),
        "node_features_raw": static.astype(np.float32),
        "edge_attr_raw": edge.astype(np.float32),
    }


def export_simulation_input_zip(scenario: dict, target: Path) -> Path:
    """Export the scenario graph and contract without creating training data."""
    tensors = graph_tensors(scenario)
    manifest = {
        "schema_version": "gnn-lstm-simulation-input-v1",
        "simulation_only": True,
        "engine": "torch_gnn_lstm_v1",
        "existing_model_compatible": True,
        "contract": scenario["compatible_runtime"],
        "water_level_source": "runtime observation history",
        "removed_sources": ["rainfall", "tide", "meteorology"],
        "synthetic_fields": ["bottom_elevation_m", "channel_width_m", "edge geometry"],
        "scenario_sha256": scenario["content_sha256"],
    }
    temporary = target.with_name(f".{target.name}-{uuid.uuid4().hex}.tmp")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            archive.writestr("scenario.json", json.dumps(scenario, ensure_ascii=False, indent=2))
            for name, array in tensors.items():
                buffer = io.BytesIO()
                np.save(buffer, array, allow_pickle=False)
                archive.writestr(f"graph/{name}.npy", buffer.getvalue())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def save_scenario(scenario: dict) -> dict:
    SCENARIO_DIR.mkdir(parents=True, exist_ok=True)
    saved = {**scenario, "id": uuid.uuid4().hex, "created_at": datetime.now(timezone.utc).isoformat()}
    target = SCENARIO_DIR / f"{saved['id']}.json"
    temporary = target.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(saved, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return saved


def load_scenario(scenario_id: uuid.UUID) -> dict:
    path = SCENARIO_DIR / f"{scenario_id.hex}.json"
    if not path.is_file():
        raise FileNotFoundError("Không tìm thấy kịch bản")
    scenario = json.loads(path.read_text(encoding="utf-8"))
    stations = [{"id": n["station_id"], "name": n["name"], "latitude": n["latitude"], "longitude": n["longitude"]} for n in scenario["nodes"]]
    regenerated = generate_scenario(ScenarioDesign.model_validate(scenario["design"]), stations)
    # Rebuild from the persisted design and coordinates. Older scenario files
    # used integer JSON literals for values declared as floats, so their raw
    # JSON checksum can differ even when the typed design is identical.
    if scenario["nodes"] != regenerated["nodes"] or scenario["edges"] != regenerated["edges"]:
        raise ValueError("Kịch bản lưu không còn khớp thiết kế/checksum")
    return {**regenerated, "id": scenario_id.hex, "created_at": scenario["created_at"]}
