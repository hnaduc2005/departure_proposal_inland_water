"""NumPy inference adapter for validated ``route_gnn_v2`` artifacts."""
from __future__ import annotations

import io
import json
import math
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from .route_gnn_artifact import RouteGnnArtifactError, inspect_route_gnn_artifact


class RouteGnnRuntimeError(ValueError):
    """Raised when a route artifact cannot be executed safely."""


def _linear(values: np.ndarray, weights: dict[str, np.ndarray], prefix: str) -> np.ndarray:
    return values @ weights[f"{prefix}.weight"].T + weights[f"{prefix}.bias"]


def _gelu(values: np.ndarray) -> np.ndarray:
    """PyTorch GELU with ``approximate='tanh'`` used by Notebook 02."""
    return 0.5 * values * (
        1.0
        + np.tanh(
            math.sqrt(2.0 / math.pi)
            * (values + 0.044715 * np.power(values, 3))
        )
    )


def _layer_norm(
    values: np.ndarray, weights: dict[str, np.ndarray], prefix: str
) -> np.ndarray:
    mean = values.mean(axis=-1, keepdims=True)
    variance = values.var(axis=-1, keepdims=True)
    normalized = (values - mean) / np.sqrt(variance + 1e-5)
    return normalized * weights[f"{prefix}.weight"] + weights[f"{prefix}.bias"]


@dataclass(frozen=True)
class RouteGnnRuntimeModel:
    manifest: dict[str, Any]
    route_config: dict[str, Any]
    metrics: dict[str, Any]
    weights: dict[str, np.ndarray]
    chainage_m: np.ndarray
    static_raw: np.ndarray
    edge_index: np.ndarray
    edge_attr_raw: np.ndarray
    anchor_mask: np.ndarray
    static_mean: np.ndarray
    static_scale: np.ndarray
    edge_mean: np.ndarray
    edge_scale: np.ndarray

    @property
    def node_count(self) -> int:
        return int(self.chainage_m.size)

    @property
    def forecast_horizon_steps(self) -> int:
        return int(self.manifest.get("forecast_horizon_steps", 96))

    def predict(self, dynamic: np.ndarray) -> np.ndarray:
        """Predict water level for ``[horizon, node, 3]`` route features."""
        values = np.asarray(dynamic, dtype=np.float32)
        expected = (self.forecast_horizon_steps, self.node_count, 3)
        if values.shape != expected:
            raise RouteGnnRuntimeError(
                f"route dynamic input must have shape {expected}, received {values.shape}"
            )
        if not np.isfinite(values).all():
            raise RouteGnnRuntimeError("route dynamic input contains non-finite values")

        static = (self.static_raw - self.static_mean) / self.static_scale
        edge_attr = (self.edge_attr_raw - self.edge_mean) / self.edge_scale
        static_state = _linear(static, self.weights, "static_encoder.0")
        static_state = _gelu(static_state)
        static_state = _layer_norm(static_state, self.weights, "static_encoder.2")
        source, target = self.edge_index
        degree = np.maximum(
            np.bincount(target, minlength=self.node_count).astype(np.float32), 1.0
        )[:, None]

        output = np.empty(
            (self.forecast_horizon_steps, self.node_count), dtype=np.float32
        )
        for horizon in range(self.forecast_horizon_steps):
            state = _linear(values[horizon], self.weights, "dynamic_encoder.0")
            state = _gelu(state)
            state = _layer_norm(state, self.weights, "dynamic_encoder.2")
            state = state + static_state
            for block in range(2):
                prefix = f"blocks.{block}"
                message_input = np.concatenate([state[source], edge_attr], axis=-1)
                messages = _linear(
                    message_input, self.weights, f"{prefix}.message.0"
                )
                messages = _gelu(messages)
                messages = _linear(messages, self.weights, f"{prefix}.message.2")
                aggregate = np.zeros_like(state)
                np.add.at(aggregate, target, messages)
                update_input = np.concatenate([state, aggregate / degree], axis=-1)
                state = _linear(update_input, self.weights, f"{prefix}.update.0")
                state = _gelu(state)
                state = _layer_norm(state, self.weights, f"{prefix}.update.2")
            head = _linear(state, self.weights, "head.0")
            head = _gelu(head)
            output[horizon] = _linear(head, self.weights, "head.2")[:, 0]

        if not np.isfinite(output).all():
            raise RouteGnnRuntimeError("route GNN produced non-finite predictions")
        return output

    def confidence_width_m(self) -> float:
        """Return the reported 95% anchor error width used by journey screening."""
        try:
            rmse = float(self.metrics["test"]["anchor_rmse_m"])
        except (KeyError, TypeError, ValueError):
            rmse = 0.5
        if not math.isfinite(rmse) or rmse < 0:
            rmse = 0.5
        return 1.96 * rmse


def _load_npz(archive: zipfile.ZipFile, member: str) -> dict[str, np.ndarray]:
    with np.load(io.BytesIO(archive.read(member)), allow_pickle=False) as values:
        return {key: np.asarray(values[key]) for key in values.files}


@lru_cache(maxsize=4)
def _load_cached(path_value: str, modified_ns: int, size_bytes: int) -> RouteGnnRuntimeModel:
    del modified_ns, size_bytes
    path = Path(path_value)
    artifact = path.read_bytes()
    manifest = inspect_route_gnn_artifact(artifact)
    try:
        with zipfile.ZipFile(io.BytesIO(artifact)) as archive:
            route = json.loads(archive.read("route_config.json"))
            scalers = json.loads(archive.read("route_scalers.json"))
            metrics = json.loads(archive.read("metrics.json"))
            weights = _load_npz(archive, "route_gnn_weights.npz")
            graph = _load_npz(archive, "route_graph.npz")
    except (zipfile.BadZipFile, KeyError, ValueError, json.JSONDecodeError) as exc:
        raise RouteGnnRuntimeError("Unable to load validated route GNN members") from exc

    def vector(name: str, size: int) -> np.ndarray:
        value = np.asarray(scalers[name], dtype=np.float32)
        if value.shape != (size,) or not np.isfinite(value).all():
            raise RouteGnnRuntimeError(f"Invalid scaler vector {name!r}")
        if name.endswith("scale") and np.any(value <= 0):
            raise RouteGnnRuntimeError(f"Scaler {name!r} must be positive")
        return value

    return RouteGnnRuntimeModel(
        manifest=manifest,
        route_config=route,
        metrics=metrics,
        weights={key: np.asarray(value, dtype=np.float32) for key, value in weights.items()},
        chainage_m=np.asarray(graph["chainage_m"], dtype=np.float32),
        static_raw=np.asarray(graph["static_raw"], dtype=np.float32),
        edge_index=np.asarray(graph["edge_index"], dtype=np.int64),
        edge_attr_raw=np.asarray(graph["edge_attr_raw"], dtype=np.float32),
        anchor_mask=np.asarray(graph["anchor_mask"], dtype=np.float32),
        static_mean=vector("static_mean", 7),
        static_scale=vector("static_scale", 7),
        edge_mean=vector("edge_mean", 4),
        edge_scale=vector("edge_scale", 4),
    )


def load_route_gnn_model(path: str | Path) -> RouteGnnRuntimeModel:
    artifact_path = Path(path).resolve()
    if not artifact_path.is_file():
        raise RouteGnnArtifactError(
            f"route_gnn_v2 artifact does not exist: {artifact_path.name}"
        )
    stat = artifact_path.stat()
    return _load_cached(str(artifact_path), stat.st_mtime_ns, stat.st_size)
