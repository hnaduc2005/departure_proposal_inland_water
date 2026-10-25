from __future__ import annotations

import io
import json
import math
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from .config import DATA_DIR, RUNTIME_SUPPLEMENTAL_DIR, config
from .gnn_artifact import (
    CORE_DYNAMIC_FEATURES,
    EDGE_COUNT,
    EDGE_FEATURE_COUNT,
    ENGINE_NAME,
    FORECAST_STEPS,
    INPUT_STEPS,
    NODE_COUNT,
    STATIC_FEATURE_COUNT,
    STATION_CODES,
    TIME_STEP_MINUTES,
    GnnArtifactError,
    inspect_gnn_artifact,
)


DEFAULT_SUPPLEMENTAL_DIR = DATA_DIR / "gnn_supplemental" / "processed"


class GnnRuntimeError(ValueError):
    """Raised when a validated GNN-LSTM artifact cannot run safely."""


def _sigmoid(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.float32)
    output = np.empty_like(values)
    positive = values >= 0
    output[positive] = 1.0 / (1.0 + np.exp(-values[positive]))
    negative_exp = np.exp(values[~positive])
    output[~positive] = negative_exp / (1.0 + negative_exp)
    return output


def _gelu(values: np.ndarray) -> np.ndarray:
    """PyTorch GELU(approximate='none') without a SciPy runtime dependency."""

    values = np.asarray(values, dtype=np.float32)
    scaled = values.astype(np.float64, copy=False).reshape(-1) / math.sqrt(2.0)
    erf_values = np.fromiter(
        (math.erf(float(value)) for value in scaled),
        dtype=np.float64,
        count=scaled.size,
    ).reshape(values.shape)
    return (0.5 * values * (1.0 + erf_values)).astype(np.float32)


def _linear(
    values: np.ndarray,
    weight: np.ndarray,
    bias: np.ndarray | None = None,
) -> np.ndarray:
    output = np.asarray(values, dtype=np.float32) @ np.asarray(weight, dtype=np.float32).T
    if bias is not None:
        output = output + np.asarray(bias, dtype=np.float32)
    return np.asarray(output, dtype=np.float32)


def _layer_norm(
    values: np.ndarray,
    weight: np.ndarray,
    bias: np.ndarray,
    epsilon: float = 1.0e-5,
) -> np.ndarray:
    values = np.asarray(values, dtype=np.float32)
    mean = np.mean(values, axis=-1, keepdims=True, dtype=np.float32)
    centered = values - mean
    variance = np.mean(centered * centered, axis=-1, keepdims=True, dtype=np.float32)
    normalized = centered / np.sqrt(variance + np.float32(epsilon))
    return np.asarray(
        normalized * np.asarray(weight, dtype=np.float32)
        + np.asarray(bias, dtype=np.float32),
        dtype=np.float32,
    )


def _json_member(archive: zipfile.ZipFile, name: str) -> dict[str, Any]:
    try:
        payload = json.loads(archive.read(name))
    except (KeyError, json.JSONDecodeError) as exc:
        raise GnnRuntimeError(f"Invalid or missing runtime member {name!r}") from exc
    if not isinstance(payload, dict):
        raise GnnRuntimeError(f"Runtime member {name!r} must be a JSON object")
    return payload


def _npz_member(archive: zipfile.ZipFile, name: str) -> dict[str, np.ndarray]:
    try:
        raw = archive.read(name)
    except KeyError as exc:
        raise GnnRuntimeError(f"Missing runtime member {name!r}") from exc
    try:
        with np.load(io.BytesIO(raw), allow_pickle=False) as arrays:
            return {
                key: np.array(arrays[key], dtype=np.float32, copy=True)
                for key in arrays.files
            }
    except (OSError, ValueError) as exc:
        raise GnnRuntimeError(f"Invalid NumPy archive {name!r}") from exc


@dataclass(slots=True)
class GnnLstmRuntimeModel:
    manifest: dict[str, Any]
    architecture: dict[str, Any]
    dataset_metadata: dict[str, Any]
    dynamic_scaler: dict[str, Any]
    weights: dict[str, np.ndarray]
    node_features: np.ndarray
    edge_index: np.ndarray
    edge_attr: np.ndarray
    static_scaler: dict[str, Any] | None = None
    edge_scaler: dict[str, Any] | None = None

    @property
    def station_codes(self) -> tuple[str, ...]:
        return tuple(str(item) for item in self.manifest["station_order"])

    @property
    def station_ids(self) -> tuple[str, ...]:
        mapping = self.manifest["station_id_mapping"]
        return tuple(str(mapping[code]) for code in self.station_codes)

    @property
    def dynamic_feature_names(self) -> tuple[str, ...]:
        return tuple(str(item) for item in self.manifest["feature_names"]["dynamic"])

    @property
    def target_mean(self) -> float:
        return float(self.manifest["scaler"]["mean"])

    @property
    def target_scale(self) -> float:
        return float(self.manifest["scaler"]["scale"])

    def _temporal_encode(self, x_dynamic: np.ndarray) -> np.ndarray:
        # One shared PyTorch LSTM is evaluated for each of the five nodes.
        weight_ih = self.weights["temporal_encoder.weight_ih_l0"]
        weight_hh = self.weights["temporal_encoder.weight_hh_l0"]
        bias = (
            self.weights["temporal_encoder.bias_ih_l0"]
            + self.weights["temporal_encoder.bias_hh_l0"]
        )
        hidden_dim = int(self.architecture["temporal_hidden_dim"])
        hidden = np.zeros((NODE_COUNT, hidden_dim), dtype=np.float32)
        cell = np.zeros_like(hidden)
        # x_dynamic [L,N,F] -> loop through time with nodes as the batch axis.
        for step in range(INPUT_STEPS):
            gates = _linear(x_dynamic[step], weight_ih, bias) + _linear(
                hidden, weight_hh
            )
            input_gate, forget_gate, candidate, output_gate = np.split(gates, 4, axis=1)
            input_gate = _sigmoid(input_gate)
            forget_gate = _sigmoid(forget_gate)
            candidate = np.tanh(candidate).astype(np.float32)
            output_gate = _sigmoid(output_gate)
            cell = forget_gate * cell + input_gate * candidate
            hidden = output_gate * np.tanh(cell)
        return np.asarray(hidden, dtype=np.float32)

    def _graph_block(self, state: np.ndarray, block_index: int) -> np.ndarray:
        prefix = f"graph_blocks.{block_index}"
        source = self.edge_index[0]
        target = self.edge_index[1]
        source_state = state[source]
        gate = _sigmoid(
            _linear(
                self.edge_attr,
                self.weights[f"{prefix}.edge_gate.0.weight"],
                self.weights[f"{prefix}.edge_gate.0.bias"],
            )
        )
        edge_bias = _linear(
            self.edge_attr,
            self.weights[f"{prefix}.edge_bias.weight"],
        )
        messages = (
            _linear(source_state, self.weights[f"{prefix}.message_linear.weight"])
            * gate
            + edge_bias
        )
        aggregate = np.zeros_like(state)
        np.add.at(aggregate, target, messages)
        degree = np.bincount(target, minlength=NODE_COUNT).astype(np.float32)
        aggregate /= np.maximum(degree, 1.0)[:, None]
        update = _gelu(
            _linear(
                state,
                self.weights[f"{prefix}.self_linear.weight"],
                self.weights[f"{prefix}.self_linear.bias"],
            )
            + aggregate
        )
        return _layer_norm(
            state + update,
            self.weights[f"{prefix}.norm.weight"],
            self.weights[f"{prefix}.norm.bias"],
        )

    def predict_scaled(
        self,
        x_dynamic: np.ndarray,
        input_node_mask: np.ndarray | None = None,
    ) -> np.ndarray:
        x_dynamic = np.asarray(x_dynamic, dtype=np.float32)
        expected_shape = (
            INPUT_STEPS,
            NODE_COUNT,
            len(self.dynamic_feature_names),
        )
        if x_dynamic.shape != expected_shape:
            raise GnnRuntimeError(
                f"X_dynamic must have shape {expected_shape}, got {x_dynamic.shape}"
            )
        if not np.isfinite(x_dynamic).all():
            raise GnnRuntimeError("X_dynamic contains NaN/Inf after online preprocessing")
        if input_node_mask is None:
            input_node_mask = np.ones(NODE_COUNT, dtype=bool)
        input_node_mask = np.asarray(input_node_mask, dtype=bool)
        if input_node_mask.shape != (NODE_COUNT,):
            raise GnnRuntimeError(f"input_node_mask must have shape ({NODE_COUNT},)")

        temporal = self._temporal_encode(x_dynamic)
        static = _gelu(
            _linear(
                self.node_features,
                self.weights["static_encoder.0.weight"],
                self.weights["static_encoder.0.bias"],
            )
        )
        static = _layer_norm(
            static,
            self.weights["static_encoder.2.weight"],
            self.weights["static_encoder.2.bias"],
        )
        availability = input_node_mask.astype(np.float32)[:, None]
        fused = np.concatenate((temporal, static, availability), axis=1)
        state = _gelu(
            _linear(
                fused,
                self.weights["fusion.0.weight"],
                self.weights["fusion.0.bias"],
            )
        )
        state = _layer_norm(
            state,
            self.weights["fusion.2.weight"],
            self.weights["fusion.2.bias"],
        )
        for block_index in range(int(self.architecture["graph_layers"])):
            state = self._graph_block(state, block_index)

        hidden = _gelu(
            _linear(
                state,
                self.weights["forecast_head.0.weight"],
                self.weights["forecast_head.0.bias"],
            )
        )
        forecast_node_horizon = _linear(
            hidden,
            self.weights["forecast_head.3.weight"],
            self.weights["forecast_head.3.bias"],
        )
        if bool(self.architecture.get("residual_last_water_level", True)):
            water_index = int(self.architecture["water_level_feature_index"])
            observed_index = int(
                self.architecture["water_level_observed_mask_index"]
            )
            observed = x_dynamic[:, :, observed_index] > 0.5
            latest = np.full(NODE_COUNT, -1, dtype=np.int64)
            for node_index in range(NODE_COUNT):
                positions = np.flatnonzero(observed[:, node_index])
                if positions.size:
                    latest[node_index] = int(positions[-1])
            last_level = np.zeros(NODE_COUNT, dtype=np.float32)
            valid_nodes = latest >= 0
            node_indices = np.flatnonzero(valid_nodes)
            last_level[valid_nodes] = x_dynamic[
                latest[valid_nodes], node_indices, water_index
            ]
            forecast_node_horizon += last_level[:, None]
        output = forecast_node_horizon.T.astype(np.float32, copy=False)
        if output.shape != (FORECAST_STEPS, NODE_COUNT) or not np.isfinite(output).all():
            raise GnnRuntimeError("GNN-LSTM inference produced an invalid forecast tensor")
        return output

    def predict(
        self,
        x_dynamic: np.ndarray,
        input_node_mask: np.ndarray | None = None,
    ) -> np.ndarray:
        scaled = self.predict_scaled(x_dynamic, input_node_mask=input_node_mask)
        forecast = scaled * self.target_scale + self.target_mean
        if not np.isfinite(forecast).all():
            raise GnnRuntimeError("GNN-LSTM inverse scaling produced NaN/Inf")
        return forecast.astype(np.float32, copy=False)

    def confidence_widths(self, steps: int) -> np.ndarray:
        if not 1 <= steps <= FORECAST_STEPS:
            raise GnnRuntimeError(
                f"GNN-LSTM forecast steps must be between 1 and {FORECAST_STEPS}"
            )
        metrics = self.manifest.get("horizon_rmse_m", {})
        anchors = sorted(int(item) for item in metrics)
        if not anchors:
            raise GnnRuntimeError("Artifact does not contain horizon RMSE anchors")
        widths = np.empty((steps, NODE_COUNT), dtype=np.float32)
        for step_index in range(steps):
            horizon_hours = (step_index + 1) * TIME_STEP_MINUTES / 60
            anchor = next(
                (hour for hour in anchors if horizon_hours <= hour), anchors[-1]
            )
            station_metrics = metrics[str(anchor)]
            widths[step_index] = [
                1.96 * float(station_metrics[code]) for code in self.station_codes
            ]
        return widths


def _load_runtime(path: Path) -> GnnLstmRuntimeModel:
    try:
        manifest = inspect_gnn_artifact(path)
    except (GnnArtifactError, OSError, ValueError) as exc:
        raise GnnRuntimeError(f"GNN-LSTM artifact validation failed: {exc}") from exc
    if manifest.get("engine") != ENGINE_NAME:
        raise GnnRuntimeError(f"Unsupported GNN runtime engine: {manifest.get('engine')!r}")
    with zipfile.ZipFile(path) as archive:
        architecture = _json_member(archive, "architecture.json")
        dataset_metadata = _json_member(archive, "dataset_metadata.json")
        dynamic_scaler = _json_member(archive, "scalers/dynamic_scaler.json")
        graph_scalers = {"scalers/static_scaler.json", "scalers/edge_scaler.json"}
        present_graph_scalers = graph_scalers.intersection(archive.namelist())
        if present_graph_scalers == graph_scalers:
            static_scaler = _json_member(archive, "scalers/static_scaler.json")
            edge_scaler = _json_member(archive, "scalers/edge_scaler.json")
        elif not present_graph_scalers:
            # Older validated bundles may not carry graph scalers. Their graph
            # tensors remain usable as the neutral reference graph.
            static_scaler = None
            edge_scaler = None
        else:
            raise GnnRuntimeError("Artifact must include both graph scalers or neither")
        weights = _npz_member(archive, "model_weights.npz")
        try:
            edge_index_raw = archive.read("graph/edge_index.npy")
            edge_attr_raw = archive.read("graph/edge_attr.npy")
            node_features_raw = archive.read("graph/node_features.npy")
        except KeyError as exc:
            raise GnnRuntimeError("Artifact graph tensors are incomplete") from exc
    edge_index = np.load(io.BytesIO(edge_index_raw), allow_pickle=False).astype(
        np.int64, copy=True
    )
    edge_attr = np.load(io.BytesIO(edge_attr_raw), allow_pickle=False).astype(
        np.float32, copy=True
    )
    node_features = np.load(io.BytesIO(node_features_raw), allow_pickle=False).astype(
        np.float32, copy=True
    )
    if edge_index.shape != (2, EDGE_COUNT):
        raise GnnRuntimeError(f"Unexpected edge_index shape: {edge_index.shape}")
    if edge_attr.shape != (EDGE_COUNT, len(manifest["feature_names"]["edge"])):
        raise GnnRuntimeError(f"Unexpected edge_attr shape: {edge_attr.shape}")
    if node_features.shape != (NODE_COUNT, len(manifest["feature_names"]["static"])):
        raise GnnRuntimeError(f"Unexpected node feature shape: {node_features.shape}")
    if int(architecture.get("temporal_layers", 0)) != 1:
        raise GnnRuntimeError("NumPy runtime currently requires one temporal LSTM layer")
    return GnnLstmRuntimeModel(
        manifest=manifest,
        architecture=architecture,
        dataset_metadata=dataset_metadata,
        dynamic_scaler=dynamic_scaler,
        weights=weights,
        node_features=node_features,
        edge_index=edge_index,
        edge_attr=edge_attr,
        static_scaler=static_scaler,
        edge_scaler=edge_scaler,
    )


@lru_cache(maxsize=8)
def _load_cached(path_text: str, modified_ns: int, file_size: int) -> GnnLstmRuntimeModel:
    del modified_ns, file_size
    return _load_runtime(Path(path_text))


def load_gnn_lstm_model(path: str | Path) -> GnnLstmRuntimeModel:
    artifact = Path(path).expanduser().resolve()
    try:
        stat_result = artifact.stat()
    except OSError as exc:
        raise GnnRuntimeError(f"GNN-LSTM artifact is unavailable: {artifact}") from exc
    return _load_cached(
        str(artifact), int(stat_result.st_mtime_ns), int(stat_result.st_size)
    )


def _empty_features(timeline: pd.DatetimeIndex) -> np.ndarray:
    return np.full((len(timeline), NODE_COUNT), np.nan, dtype=np.float32)


def _load_source_npz(path: Path) -> dict[str, np.ndarray]:
    with np.load(path, allow_pickle=False) as source:
        return {key: np.array(source[key], copy=True) for key in source.files}


def _runtime_source_path(supplemental_dir: Path, filename: str) -> Path:
    """Prefer the atomically refreshed overlay for the production bundle only."""

    base = supplemental_dir.expanduser().resolve()
    if base == DEFAULT_SUPPLEMENTAL_DIR.resolve():
        live = RUNTIME_SUPPLEMENTAL_DIR / filename
        if live.is_file():
            return live
    return base / filename


def _station_order(source_ids: np.ndarray, wanted: tuple[str, ...]) -> np.ndarray:
    source = [str(item) for item in source_ids]
    if set(source) != set(wanted):
        raise GnnRuntimeError(
            f"Supplemental station mismatch: source={source}, expected={list(wanted)}"
        )
    return np.asarray([source.index(item) for item in wanted], dtype=np.int64)


def _align_hourly(frame: pd.DataFrame, timeline: pd.DatetimeIndex) -> np.ndarray:
    return frame.reindex(
        timeline,
        method="ffill",
        tolerance=pd.Timedelta(minutes=59),
    ).to_numpy(dtype=np.float32)


def _rain_features(
    runtime: GnnLstmRuntimeModel,
    timeline: pd.DatetimeIndex,
    supplemental_dir: Path,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    output: dict[str, np.ndarray] = {}
    diagnostics: dict[str, Any] = {}
    merra_path = _runtime_source_path(supplemental_dir, "rain_merra2_hourly.npz")
    imerg_path = _runtime_source_path(supplemental_dir, "rain_imerg_daily.npz")
    try:
        merra = _load_source_npz(merra_path)
        order = _station_order(merra["station_id"], runtime.station_ids)
        values = merra["precipitation_mm_hour"][:, order].astype(np.float32)
        valid = merra["valid_mask"][:, order].astype(bool)
        values[~valid] = np.nan
        index = pd.to_datetime(merra["timestamp_utc_s"], unit="s", utc=True)
        frame = pd.DataFrame(values, index=index, columns=runtime.station_ids)
        regular_index = pd.date_range(
            frame.index.min().floor("h"), frame.index.max().ceil("h"), freq="h", tz="UTC"
        )
        regular = frame.reindex(regular_index)
        output["merra_precip_lag1h_mm_hour"] = _align_hourly(
            regular.shift(1), timeline
        )
        for hours in (1, 3, 6, 12, 24):
            output[f"merra_antecedent_{hours}h_mm"] = _align_hourly(
                regular.rolling(hours, min_periods=hours).sum().shift(1), timeline
            )
        valid_rows = np.flatnonzero(np.any(valid, axis=1))
        diagnostics["merra_latest_valid_utc"] = (
            index[int(valid_rows[-1])].isoformat() if valid_rows.size else None
        )
    except (FileNotFoundError, KeyError, OSError, ValueError) as exc:
        for name in (
            "merra_precip_lag1h_mm_hour",
            "merra_antecedent_1h_mm",
            "merra_antecedent_3h_mm",
            "merra_antecedent_6h_mm",
            "merra_antecedent_12h_mm",
            "merra_antecedent_24h_mm",
        ):
            output[name] = _empty_features(timeline)
        diagnostics["merra_error"] = str(exc)

    try:
        imerg = _load_source_npz(imerg_path)
        order = _station_order(imerg["station_id"], runtime.station_ids)
        values = imerg["precipitation_mm_day"][:, order].astype(np.float32)
        valid = imerg["valid_mask"][:, order].astype(bool)
        values[~valid] = np.nan
        index = pd.to_datetime(imerg["timestamp_utc_s"], unit="s", utc=True)
        frame = pd.DataFrame(values, index=index, columns=runtime.station_ids)
        regular_index = pd.date_range(
            frame.index.min().floor("D"), frame.index.max().ceil("D"), freq="D", tz="UTC"
        )
        regular = frame.reindex(regular_index)
        for days in (1, 3, 7):
            completed = regular.rolling(days, min_periods=days).sum().shift(1)
            output[f"imerg_antecedent_{days}d_mm"] = completed.reindex(
                timeline, method="ffill"
            ).to_numpy(dtype=np.float32)
        valid_rows = np.flatnonzero(np.any(valid, axis=1))
        diagnostics["imerg_latest_valid_utc"] = (
            index[int(valid_rows[-1])].isoformat() if valid_rows.size else None
        )
    except (FileNotFoundError, KeyError, OSError, ValueError) as exc:
        for name in (
            "imerg_antecedent_1d_mm",
            "imerg_antecedent_3d_mm",
            "imerg_antecedent_7d_mm",
        ):
            output[name] = _empty_features(timeline)
        diagnostics["imerg_error"] = str(exc)
    return output, diagnostics


def _tide_features(
    runtime: GnnLstmRuntimeModel,
    timeline: pd.DatetimeIndex,
    supplemental_dir: Path,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    output: dict[str, np.ndarray] = {}
    diagnostics: dict[str, Any] = {}
    try:
        tide = _load_source_npz(
            _runtime_source_path(supplemental_dir, "tide_vung_tau_hourly.npz")
        )
        index = pd.to_datetime(tide["timestamp_utc_s"], unit="s", utc=True)
        sea_level = tide["sea_level_m"].astype(np.float32)
        sensors = tide["sensor_code"].astype(str)
        policy = runtime.dataset_metadata["causal_feature_policy"]["tide"]
        baselines = {
            str(key): float(value)
            for key, value in policy["baseline_by_sensor_m"].items()
        }
        fallback = float(policy["fallback_global_baseline_m"])
        anomaly = np.asarray(
            [
                value - baselines.get(sensor, fallback)
                for value, sensor in zip(sea_level, sensors, strict=True)
            ],
            dtype=np.float32,
        )
        source = pd.Series(anomaly, index=index).sort_index()
        regular_index = pd.date_range(
            timeline[0].floor("h") - pd.Timedelta(hours=24),
            timeline[-1].ceil("h"),
            freq="h",
            tz="UTC",
        )
        regular = source.reindex(regular_index)
        tolerance = int(policy.get("asof_tolerance_minutes", 59))
        for hours in (0, 3, 6, 12, 24):
            aligned = regular.shift(hours).reindex(
                timeline,
                method="ffill",
                tolerance=pd.Timedelta(minutes=tolerance),
            ).to_numpy(dtype=np.float32)
            output[f"vung_tau_tide_anomaly_lag_{hours}h_m"] = np.repeat(
                aligned[:, None], NODE_COUNT, axis=1
            )
        valid_rows = np.flatnonzero(np.isfinite(sea_level))
        diagnostics["tide_latest_valid_utc"] = (
            index[int(valid_rows[-1])].isoformat() if valid_rows.size else None
        )
    except (FileNotFoundError, KeyError, OSError, TypeError, ValueError) as exc:
        for hours in (0, 3, 6, 12, 24):
            output[f"vung_tau_tide_anomaly_lag_{hours}h_m"] = _empty_features(
                timeline
            )
        diagnostics["tide_error"] = str(exc)
    return output, diagnostics


def _meteorology_features(
    runtime: GnnLstmRuntimeModel,
    timeline: pd.DatetimeIndex,
    supplemental_dir: Path,
) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
    feature_names = (
        "power_air_temperature_lag1h_c",
        "power_relative_humidity_lag1h_pct",
        "power_surface_pressure_lag1h_kpa",
        "power_wind_speed_10m_lag1h_m_s",
        "power_wind_direction_10m_lag1h_sin",
        "power_wind_direction_10m_lag1h_cos",
        "power_surface_pressure_change_3h_kpa",
    )
    # Legacy v1.0 artifacts do not request these fields.  Avoid touching a new
    # source file so their deployment behaviour stays byte-for-byte compatible.
    if not any(name in runtime.dynamic_feature_names for name in feature_names):
        return {}, {}

    output: dict[str, np.ndarray] = {}
    diagnostics: dict[str, Any] = {}
    try:
        source = _load_source_npz(
            _runtime_source_path(
                supplemental_dir, "meteorology_power_hourly.npz"
            )
        )
        order = _station_order(source["station_id"], runtime.station_ids)
        index = pd.to_datetime(source["timestamp_utc_s"], unit="s", utc=True)
        regular_index = pd.date_range(
            index.min().floor("h"), index.max().ceil("h"), freq="h", tz="UTC"
        )

        def frame(name: str) -> pd.DataFrame:
            return pd.DataFrame(
                np.asarray(source[name], dtype=np.float32)[:, order],
                index=index,
                columns=runtime.station_ids,
            ).reindex(regular_index)

        temperature = frame("air_temperature_c")
        humidity = frame("relative_humidity_pct")
        pressure = frame("surface_pressure_kpa")
        wind_speed = frame("wind_speed_10m_m_s")
        wind_direction = np.deg2rad(frame("wind_direction_10m_deg"))
        raw_features = {
            "power_air_temperature_lag1h_c": temperature.shift(1),
            "power_relative_humidity_lag1h_pct": humidity.shift(1),
            "power_surface_pressure_lag1h_kpa": pressure.shift(1),
            "power_wind_speed_10m_lag1h_m_s": wind_speed.shift(1),
            "power_wind_direction_10m_lag1h_sin": np.sin(wind_direction).shift(1),
            "power_wind_direction_10m_lag1h_cos": np.cos(wind_direction).shift(1),
            "power_surface_pressure_change_3h_kpa": pressure.shift(1)
            - pressure.shift(4),
        }
        for name, values in raw_features.items():
            output[name] = values.reindex(
                timeline,
                method="ffill",
                tolerance=pd.Timedelta(minutes=59),
            ).to_numpy(dtype=np.float32)
        finite_rows = np.flatnonzero(
            np.isfinite(source["values"]).all(axis=(1, 2))
        )
        diagnostics["meteorology_latest_valid_utc"] = (
            index[int(finite_rows[-1])].isoformat() if finite_rows.size else None
        )
    except (FileNotFoundError, KeyError, OSError, TypeError, ValueError) as exc:
        output = {name: _empty_features(timeline) for name in feature_names}
        diagnostics["meteorology_error"] = str(exc)
    return output, diagnostics


def build_online_dynamic_features(
    runtime: GnnLstmRuntimeModel,
    timeline: pd.DatetimeIndex,
    water_level_m: np.ndarray,
    water_observed_mask: np.ndarray,
    supplemental_dir: str | Path = DEFAULT_SUPPLEMENTAL_DIR,
    *,
    simulation_mode: bool = False,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Build the exact causal feature tensor declared by the artifact."""

    core = runtime.dynamic_feature_names == CORE_DYNAMIC_FEATURES
    if config.core_data_only and not core and not simulation_mode:
        raise GnnRuntimeError("Legacy GNN inputs are excluded by the core-only data policy")

    timeline = pd.DatetimeIndex(timeline)
    if timeline.tz is None:
        raise GnnRuntimeError("Online feature timeline must be timezone-aware UTC")
    timeline = timeline.tz_convert("UTC")
    expected_water_shape = (INPUT_STEPS, NODE_COUNT)
    water_level_m = np.asarray(water_level_m, dtype=np.float32)
    # Historical replay may pass a read-only memmap; quality masking mutates
    # this array, so make the small boolean mask writable.
    observed = np.asarray(water_observed_mask, dtype=bool).copy()
    if water_level_m.shape != expected_water_shape or observed.shape != expected_water_shape:
        raise GnnRuntimeError(
            f"Water history/mask must have shape {expected_water_shape}"
        )
    observed &= np.isfinite(water_level_m)
    source_missing = ~observed
    continuous: dict[str, np.ndarray] = {
        "water_level_m": np.where(observed, water_level_m, np.nan).astype(np.float32)
    }
    if core:
        rain, tide, meteorology = {}, {}, {}
        rain_diagnostics = {"input_mode": "core_simulation", "external_sources_read": False}
        tide_diagnostics, meteorology_diagnostics = {}, {}
    elif simulation_mode:
        rain, tide, meteorology = {}, {}, {}
        rain_diagnostics = {
            "input_mode": "simulation_neutral_fill",
            "external_sources_read": False,
            "external_sources_archived": True,
        }
        tide_diagnostics, meteorology_diagnostics = {}, {}
    else:
        source_dir = Path(supplemental_dir).expanduser().resolve()
        rain, rain_diagnostics = _rain_features(runtime, timeline, source_dir)
        tide, tide_diagnostics = _tide_features(runtime, timeline, source_dir)
        meteorology, meteorology_diagnostics = _meteorology_features(runtime, timeline, source_dir)
    continuous.update(rain)
    continuous.update(tide)
    continuous.update(meteorology)

    minutes = timeline.hour.to_numpy() * 60 + timeline.minute.to_numpy()
    hour_phase = 2 * np.pi * minutes / (24 * 60)
    day = timeline.dayofyear.to_numpy()
    days_in_year = np.where(timeline.is_leap_year, 366.0, 365.0)
    day_phase = 2 * np.pi * (day - 1) / days_in_year
    for name, values in (
        ("hour_sin", np.sin(hour_phase)),
        ("hour_cos", np.cos(hour_phase)),
        ("day_of_year_sin", np.sin(day_phase)),
        ("day_of_year_cos", np.cos(day_phase)),
        ):
        continuous[name] = np.repeat(
            np.asarray(values, dtype=np.float32)[:, None], NODE_COUNT, axis=1
        )

    # In core-only simulation mode, every removed continuous source is a
    # neutral missing value. The trained scaler maps it to zero and the
    # corresponding valid mask remains zero, preserving the old tensor shape.
    calendar_names = {"hour_sin", "hour_cos", "day_of_year_sin", "day_of_year_cos"}
    source_names = [
        name for name in runtime.dynamic_feature_names
        if name not in calendar_names
        and name != "water_level_m"
        and not name.endswith("_mask")
    ]
    for name in source_names:
        continuous.setdefault(name, _empty_features(timeline))

    indicators: dict[str, np.ndarray] = {
        "water_level_observed_mask": observed.astype(np.float32),
        "water_level_source_missing_flag": source_missing.astype(np.float32),
    }
    for name in (*rain.keys(), *tide.keys(), *meteorology.keys()):
        indicators[f"{name}_valid_mask"] = np.isfinite(continuous[name]).astype(
            np.float32
        )
    for name in source_names:
        indicators.setdefault(
            f"{name}_valid_mask", np.isfinite(continuous[name]).astype(np.float32)
        )

    scaler_by_name = {
        str(item["name"]): item for item in runtime.dynamic_scaler["features"]
    }
    tensor = np.empty(
        (INPUT_STEPS, NODE_COUNT, len(runtime.dynamic_feature_names)),
        dtype=np.float32,
    )
    valid_fractions: dict[str, float] = {}
    for feature_index, name in enumerate(runtime.dynamic_feature_names):
        if name in indicators:
            tensor[:, :, feature_index] = indicators[name]
            continue
        if name not in continuous or name not in scaler_by_name:
            raise GnnRuntimeError(f"Cannot construct online dynamic feature {name!r}")
        raw = np.asarray(continuous[name], dtype=np.float32)
        valid = np.isfinite(raw)
        scaled = np.zeros_like(raw, dtype=np.float32)
        scaler = scaler_by_name[name]
        scale = float(scaler["scale"])
        if not math.isfinite(scale) or scale <= 0:
            raise GnnRuntimeError(f"Invalid dynamic scaler for {name!r}")
        scaled[valid] = (raw[valid] - float(scaler["mean"])) / scale
        tensor[:, :, feature_index] = scaled
        valid_fractions[name] = float(valid.mean())
    if not np.isfinite(tensor).all():
        raise GnnRuntimeError("Online preprocessing left NaN/Inf in X_dynamic")
    diagnostics = {
        **rain_diagnostics,
        **tide_diagnostics,
        **meteorology_diagnostics,
        "water_observed_fraction": float(observed.mean()),
        "simulation_mode": bool(simulation_mode),
        "feature_valid_fraction": valid_fractions,
        "input_start_utc": timeline[0].isoformat(),
        "input_end_utc": timeline[-1].isoformat(),
    }
    return tensor, diagnostics
