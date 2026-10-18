"""Strict validation for the variable-node ``route_gnn_v2`` artifact."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import numpy as np


ENGINE_NAME = "route_gnn_v2"
ARTIFACT_FORMAT = "route-gnn-numpy-v2"
REQUIRED_MEMBERS = {
    "manifest.json",
    "route_config.json",
    "route_gnn_weights.npz",
    "route_graph.npz",
    "route_scalers.json",
    "metrics.json",
}


class RouteGnnArtifactError(ValueError):
    pass


def _read_payload(payload: bytes | str | Path) -> bytes:
    return payload if isinstance(payload, bytes) else Path(payload).read_bytes()


def _json(archive: zipfile.ZipFile, name: str) -> dict[str, Any]:
    try:
        value = json.loads(archive.read(name))
    except (KeyError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RouteGnnArtifactError(f"Invalid JSON member {name!r}") from exc
    if not isinstance(value, dict):
        raise RouteGnnArtifactError(f"{name} must contain an object")
    return value


def _npz(archive: zipfile.ZipFile, name: str) -> dict[str, np.ndarray]:
    try:
        with np.load(io.BytesIO(archive.read(name)), allow_pickle=False) as data:
            return {key: np.array(data[key], copy=True) for key in data.files}
    except (KeyError, OSError, ValueError) as exc:
        raise RouteGnnArtifactError(f"Invalid NumPy member {name!r}") from exc


def _weight_shapes(hidden: int, static_dim: int, dynamic_dim: int, edge_dim: int) -> dict[str, tuple[int, ...]]:
    shapes = {
        "static_encoder.0.weight": (hidden, static_dim),
        "static_encoder.0.bias": (hidden,),
        "static_encoder.2.weight": (hidden,),
        "static_encoder.2.bias": (hidden,),
        "dynamic_encoder.0.weight": (hidden, dynamic_dim),
        "dynamic_encoder.0.bias": (hidden,),
        "dynamic_encoder.2.weight": (hidden,),
        "dynamic_encoder.2.bias": (hidden,),
        "head.0.weight": (hidden // 2, hidden),
        "head.0.bias": (hidden // 2,),
        "head.2.weight": (1, hidden // 2),
        "head.2.bias": (1,),
    }
    for block in range(2):
        prefix = f"blocks.{block}"
        shapes.update({
            f"{prefix}.message.0.weight": (hidden, hidden + edge_dim),
            f"{prefix}.message.0.bias": (hidden,),
            f"{prefix}.message.2.weight": (hidden, hidden),
            f"{prefix}.message.2.bias": (hidden,),
            f"{prefix}.update.0.weight": (hidden, hidden * 2),
            f"{prefix}.update.0.bias": (hidden,),
            f"{prefix}.update.2.weight": (hidden,),
            f"{prefix}.update.2.bias": (hidden,),
        })
    return shapes


def inspect_route_gnn_artifact(payload: bytes | str | Path) -> dict[str, Any]:
    raw = _read_payload(payload)
    if len(raw) > 100 * 1024 * 1024:
        raise RouteGnnArtifactError("route_gnn_v2 artifact exceeds 100 MB")
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise RouteGnnArtifactError("route_gnn_v2 artifact is not a valid ZIP") from exc
    with archive:
        names = set(archive.namelist())
        missing = sorted(REQUIRED_MEMBERS - names)
        if missing:
            raise RouteGnnArtifactError(f"route_gnn_v2 artifact missing: {', '.join(missing)}")
        if any(info.file_size > 80 * 1024 * 1024 for info in archive.infolist()):
            raise RouteGnnArtifactError("route_gnn_v2 contains an oversized member")
        manifest = _json(archive, "manifest.json")
        route = _json(archive, "route_config.json")
        scalers = _json(archive, "route_scalers.json")
        metrics = _json(archive, "metrics.json")
        weights = _npz(archive, "route_gnn_weights.npz")
        graph = _npz(archive, "route_graph.npz")

        if manifest.get("engine") != ENGINE_NAME:
            raise RouteGnnArtifactError(f"Expected engine {ENGINE_NAME!r}")
        if manifest.get("artifact_format") != ARTIFACT_FORMAT:
            raise RouteGnnArtifactError(f"Expected artifact_format {ARTIFACT_FORMAT!r}")
        if (
            int(manifest.get("input_window_steps", 0)) != 288
            or int(manifest.get("forecast_horizon_steps", 0)) != 96
            or int(manifest.get("time_step_minutes", 0)) != 15
        ):
            raise RouteGnnArtifactError("route_gnn_v2 must use the 288 -> 96, 15-minute contract")
        node_count, edge_count = int(manifest.get("node_count", 0)), int(manifest.get("edge_count", 0))
        if node_count < 2 or edge_count != (node_count - 1) * 2:
            raise RouteGnnArtifactError("route graph must be a connected bidirectional chain")
        if len(route.get("waypoints", [])) < 2:
            raise RouteGnnArtifactError("route_config requires at least two waypoints")

        architecture = manifest.get("architecture") or {}
        hidden = int(architecture.get("hidden", 0))
        static_dim = int(architecture.get("static_dim", 0))
        dynamic_dim = int(architecture.get("dynamic_dim", 0))
        edge_dim = int(architecture.get("edge_dim", 0))
        if (hidden, static_dim, dynamic_dim, edge_dim) != (64, 7, 3, 4):
            raise RouteGnnArtifactError("Unsupported route_gnn_v2 architecture")
        if architecture.get("gelu_approximation") != "tanh":
            raise RouteGnnArtifactError("route_gnn_v2 must export tanh-approximate GELU weights")
        expected_weights = _weight_shapes(hidden, static_dim, dynamic_dim, edge_dim)
        if set(weights) != set(expected_weights):
            raise RouteGnnArtifactError("route GNN weight names do not match the v2 contract")
        for key, expected in expected_weights.items():
            if weights[key].shape != expected or weights[key].dtype != np.float32 or not np.isfinite(weights[key]).all():
                raise RouteGnnArtifactError(f"Invalid tensor {key!r}; expected float32 {expected}")

        required_graph = {"chainage_m", "static_raw", "edge_index", "edge_attr_raw", "anchor_mask"}
        if not required_graph.issubset(graph):
            raise RouteGnnArtifactError("route_graph.npz is missing required arrays")
        if graph["chainage_m"].shape != (node_count,) or graph["static_raw"].shape != (node_count, 7):
            raise RouteGnnArtifactError("Invalid route node tensor shapes")
        if graph["edge_index"].shape != (2, edge_count) or graph["edge_attr_raw"].shape != (edge_count, 4):
            raise RouteGnnArtifactError("Invalid route edge tensor shapes")
        edge_index = graph["edge_index"]
        if not np.issubdtype(edge_index.dtype, np.integer) or edge_index.min() < 0 or edge_index.max() >= node_count:
            raise RouteGnnArtifactError("edge_index contains invalid node indices")
        expected_edges = {
            (index, index + 1) for index in range(node_count - 1)
        } | {
            (index + 1, index) for index in range(node_count - 1)
        }
        actual_edges = {(int(source), int(target)) for source, target in edge_index.T}
        if actual_edges != expected_edges or len(actual_edges) != edge_count:
            raise RouteGnnArtifactError("route edge_index must be the bidirectional chain for chainage order")
        if graph["anchor_mask"].shape != (node_count,):
            raise RouteGnnArtifactError("anchor_mask shape does not match node_count")
        for key in ("chainage_m", "static_raw", "edge_attr_raw", "anchor_mask"):
            if not np.issubdtype(graph[key].dtype, np.number) or not np.isfinite(graph[key]).all():
                raise RouteGnnArtifactError(f"route graph array {key!r} is not finite numeric data")
        chainage = graph["chainage_m"]
        if abs(float(chainage[0])) > 1e-4 or np.any(np.diff(chainage) <= 0):
            raise RouteGnnArtifactError("route chainage must start at zero and increase strictly")
        if not np.isin(graph["anchor_mask"], [0, 1]).all() or int(np.count_nonzero(graph["anchor_mask"])) < 2:
            raise RouteGnnArtifactError("route graph requires at least two binary station anchors")
        for key in ("static_mean", "static_scale", "edge_mean", "edge_scale"):
            if key not in scalers:
                raise RouteGnnArtifactError(f"route_scalers.json missing {key}")
            expected_size = 7 if key.startswith("static") else 4
            vector = np.asarray(scalers[key], dtype=np.float64)
            if vector.shape != (expected_size,) or not np.isfinite(vector).all():
                raise RouteGnnArtifactError(f"Invalid scaler vector {key!r}")
            if key.endswith("scale") and np.any(vector <= 0):
                raise RouteGnnArtifactError(f"Scaler {key!r} must be positive")
        try:
            anchor_rmse = float(metrics["test"]["anchor_rmse_m"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RouteGnnArtifactError("metrics.json is missing test.anchor_rmse_m") from exc
        if not np.isfinite(anchor_rmse) or anchor_rmse < 0:
            raise RouteGnnArtifactError("test.anchor_rmse_m must be a finite non-negative value")
        member_hashes = manifest.get("member_sha256") or {}
        hashed_required = REQUIRED_MEMBERS - {"manifest.json"}
        if not hashed_required.issubset(member_hashes):
            raise RouteGnnArtifactError("manifest.member_sha256 does not cover every runtime member")
        for name, expected in member_hashes.items():
            if name in names and hashlib.sha256(archive.read(name)).hexdigest() != expected:
                raise RouteGnnArtifactError(f"Checksum mismatch for {name}")

    return {
        **manifest,
        "engine": ENGINE_NAME,
        "artifact_format": ARTIFACT_FORMAT,
        "node_count": node_count,
        "edge_count": edge_count,
        "route_config": route,
        "metrics": metrics,
        "integrity": {
            "status": "validated",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "checked_members": sorted(REQUIRED_MEMBERS),
        },
        "runtime_status": "numpy_runtime_available",
    }
