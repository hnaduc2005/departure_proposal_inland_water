"""Constrained NumPy execution of the trained two-gauge network and route field.

The spatial layer is a 1D amplitude/phase/residual interpolation, not a hydraulic
solver. Its bands are research envelopes; interior coverage is uncalibrated.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import io
import json
from pathlib import Path
import zipfile

import h5py
import numpy as np
from pyproj import Transformer

from .lstm_runtime import _validate_archive_safety, _read_json, _sigmoid

ENGINE_NAME = "lstm2_tidal_route_v1"
STATION_IDS = ("cd", "ct")
STATION_CODES = ("CHAU_DOC", "CAN_THO")
INPUT_STEPS, FORECAST_STEPS, STEP_MINUTES = 288, 96, 15
MODEL_MEMBER = "best_lstm_2stations.keras"


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _array(value, shape, name):
    result = np.asarray(value, dtype=float)
    _check(result.shape == shape and np.isfinite(result).all(), f"Invalid {name}")
    return result


def _hash_members(archive, manifest):
    _check(len(set(archive.namelist())) == len(archive.namelist()), "Duplicate archive members")
    for name, entry in manifest.get("files", {}).items():
        content = archive.read(name)
        _check(hashlib.sha256(content).hexdigest() == entry["sha256"], f"Checksum mismatch: {name}")
        _check(len(content) == entry["bytes"], f"Size mismatch: {name}")


@dataclass
class TwoStationLstm:
    means: np.ndarray
    scales: np.ndarray
    weights: dict
    station_ids: tuple = STATION_IDS

    def predict_batch(self, history):
        history = np.asarray(history, dtype=np.float32)
        _check(history.ndim == 3 and history.shape[1:] == (288, 2)
               and np.isfinite(history).all(), "History must be finite [batch,288,2]")
        sequence = (history - self.means) / self.scales
        for name, units in (("lstm", 64), ("lstm_1", 32)):
            h = np.zeros((len(history), units), dtype=np.float32)
            c = np.zeros_like(h)
            outputs = []
            kernel, recurrent, bias = self.weights[name]
            # Input projections are independent of the recurrent state.
            projected = sequence @ kernel + bias
            for index in range(288):
                i, f, g, o = np.split(projected[:, index] + h @ recurrent, 4, axis=-1)
                c = _sigmoid(f) * c + _sigmoid(i) * np.tanh(g)
                h = _sigmoid(o) * np.tanh(c)
                if name == "lstm":
                    outputs.append(h)
            if name == "lstm":
                sequence = np.stack(outputs, axis=1)
        hidden = np.maximum(0, h @ self.weights["dense"][0] + self.weights["dense"][1])
        predicted = (hidden @ self.weights["dense_1"][0] + self.weights["dense_1"][1]).reshape(-1, 96, 2)
        predicted = predicted * self.scales + self.means
        _check(np.isfinite(predicted).all(), "Non-finite LSTM output")
        return predicted.astype(np.float32)

    def predict(self, history):
        _check(np.shape(history) == (288, 2), "History must have shape [288,2]")
        return self.predict_batch(np.asarray(history)[None])[0]


def load_temporal_bytes(content: bytes) -> TwoStationLstm:
    """Read tensors only; never deserialize or execute a supplied Keras graph."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        _validate_archive_safety(archive)
        manifest = _read_json(archive, "model_manifest.json")
        _check(manifest.get("schema_version") == "lstm2_model_v1", "Unsupported temporal schema")
        _check(manifest.get("station_order") == list(STATION_CODES), "Wrong station order")
        _check(manifest.get("input_shape") == [288, 2] and manifest.get("output_shape") == [96, 2]
               and manifest.get("step_minutes") == 15 and manifest.get("unit") == "m", "Wrong temporal contract")
        _check({MODEL_MEMBER, "scaler.json"}.issubset(manifest.get("files", {})), "Missing temporal checksums")
        _hash_members(archive, manifest)
        scaler = _read_json(archive, "scaler.json")
        _check(scaler.get("station_order") == list(STATION_CODES), "Wrong scaler station order")
        means = _array(scaler.get("mean_m"), (2,), "means").astype(np.float32)
        scales = _array(scaler.get("scale_m"), (2,), "scales").astype(np.float32)
        _check((scales > 0).all(), "Invalid scales")
        model_bytes = archive.read(MODEL_MEMBER)
    expected = ["InputLayer", "LSTM", "Dropout", "LSTM", "Dense", "Dropout", "Dense", "Reshape"]
    with zipfile.ZipFile(io.BytesIO(model_bytes)) as keras:
        _validate_archive_safety(keras)
        graph = _read_json(keras, "config.json")
        _check(graph.get("class_name") == "Sequential", "Only Sequential two-station architecture supported")
        layers = graph["config"]["layers"]
        _check([v["class_name"] for v in layers] == expected, "Unsupported layer sequence")
        _check(layers[0]["config"].get("batch_shape") == [None, 288, 2], "Wrong Keras input shape")
        for index, units, sequence in ((1, 64, True), (3, 32, False)):
            cfg = layers[index]["config"]
            _check(cfg.get("units") == units and cfg.get("return_sequences") is sequence
                   and cfg.get("activation") == "tanh" and cfg.get("recurrent_activation") == "sigmoid"
                   and cfg.get("use_bias") is True and not cfg.get("go_backwards")
                   and not cfg.get("stateful") and not cfg.get("return_state"), "Unsupported LSTM configuration")
        for index, units, activation in ((4, 64, "relu"), (6, 192, "linear")):
            cfg = layers[index]["config"]
            _check(cfg.get("units") == units and cfg.get("activation") == activation
                   and cfg.get("use_bias") is True, "Unsupported dense configuration")
        _check(layers[-1]["config"].get("target_shape") == [96, 2], "Wrong reshape")
        weights = {}
        with h5py.File(io.BytesIO(keras.read("model.weights.h5")), "r") as h:
            for name, shapes in {
                "lstm": [(2, 256), (64, 256), (256,)],
                "lstm_1": [(64, 128), (32, 128), (128,)],
                "dense": [(32, 64), (64,)], "dense_1": [(64, 192), (192,)],
            }.items():
                root = f"layers/{name}/" + ("cell/" if name.startswith("lstm") else "") + "vars/"
                weights[name] = tuple(_array(h[root + str(i)], shape, name).astype(np.float32)
                                      for i, shape in enumerate(shapes))
    return TwoStationLstm(means, scales, weights)


class RouteTidalField:
    def __init__(self, payload):
        self.payload = payload
        _check(payload.get("schema_version") == "route_tidal_v1" and payload.get("route_id") == "r1",
               "Unsupported route field")
        geometry = np.asarray(payload["geometry_latlon"], dtype=float)
        _check(geometry.ndim == 2 and geometry.shape[1] == 2 and 2 <= len(geometry) <= 20000
               and np.isfinite(geometry).all() and (abs(geometry[:, 0]) <= 90).all()
               and (abs(geometry[:, 1]) <= 180).all(), "Invalid route geometry")
        self.transform = Transformer.from_crs(4326, 32648, always_xy=True)
        self.xy = np.column_stack(self.transform.transform(geometry[:, 1], geometry[:, 0]))
        self.vectors = np.diff(self.xy, axis=0)
        self.lengths = np.linalg.norm(self.vectors, axis=1)
        _check((self.lengths > 0).all(), "Repeated route vertices")
        self.chainage = np.r_[0., np.cumsum(self.lengths)]
        self.length_km = self.chainage[-1] / 1000
        _check(1 <= self.length_km <= 500, "Invalid route length")
        self.omega = np.asarray(payload["omega_rad_hour"], dtype=float)
        _check(self.omega.ndim == 1 and 1 <= len(self.omega) <= 16
               and np.isfinite(self.omega).all() and (self.omega > 0).all(), "Invalid frequencies")
        self.amplitude = _array(payload["amplitude_m"], (2, len(self.omega)), "amplitude")
        self.phase = _array(payload["phase_rad"], (2, len(self.omega)), "phase")
        _check((self.amplitude >= 0).all(), "Negative amplitude")
        self.epoch = datetime.fromisoformat(payload["epoch_utc"])
        _check(self.epoch.tzinfo is not None, "Tidal epoch requires timezone")
        _check(datetime.fromisoformat(payload["fit_end_utc"]).tzinfo is not None, "Fit end requires timezone")

    def project(self, latitude, longitude):
        if not np.isfinite([latitude, longitude]).all():
            return None
        point = np.asarray(self.transform.transform(longitude, latitude))
        ratio = np.clip(np.sum((point - self.xy[:-1]) * self.vectors, axis=1) / self.lengths**2, 0, 1)
        distances = np.linalg.norm(point - (self.xy[:-1] + ratio[:, None] * self.vectors), axis=1)
        i = int(np.argmin(distances))
        if distances[i] > 2000:
            return None
        return float((self.chainage[i] + ratio[i] * self.lengths[i]) / 1000)

    def correction(self, chainage_km: float, at: datetime) -> float:
        _check(at.tzinfo is not None, "Field timestamps require timezone")
        _check(np.isfinite(chainage_km) and -1e-7 <= chainage_km <= self.length_km + 1e-7,
               "Position outside model route")
        x = float(np.clip(chainage_km / self.length_km, 0, 1))
        hours = (at - self.epoch).total_seconds() / 3600
        angle = np.remainder(hours * self.omega, 2 * np.pi)
        endpoint_tides = np.sum(self.amplitude * np.cos(angle + self.phase), axis=1)
        amplitude = (1-x) * self.amplitude[0] + x * self.amplitude[1]
        # Phases were unwrapped to the shortest branch in the causal fit.
        phase = (1-x) * self.phase[0] + x * self.phase[1]
        tide = float(np.sum(amplitude * np.cos(angle + phase)))
        return tide - float((1-x) * endpoint_tides[0] + x * endpoint_tides[1])

    def reading(self, chainage_km, at, left, right):
        x = float(np.clip(chainage_km / self.length_km, 0, 1))
        correction = self.correction(chainage_km, at)
        result = {}
        for index, key in enumerate(("predicted", "lower", "upper")):
            a, b = left[index], right[index]
            result[key] = None if a is None or b is None else float((1-x)*a + x*b + correction)
        # Include the distance-linear estimate in the research envelope. This
        # is sensitivity to the interpolation choice, not calibrated spatial CI.
        if result["lower"] is not None:
            result["lower"] -= abs(correction)
        if result["upper"] is not None:
            result["upper"] += abs(correction)
        return result


@dataclass
class HybridRuntime:
    temporal: TwoStationLstm
    field: RouteTidalField
    widths: np.ndarray
    manifest: dict
    station_ids: tuple = STATION_IDS

    def predict(self, history):
        return self.temporal.predict(history)

    def confidence_widths(self, steps):
        _check(1 <= steps <= 96, "Horizon outside 1..96")
        return self.widths[:steps]


def _inspect_hybrid_artifact(content: bytes):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        _validate_archive_safety(archive)
        manifest = _read_json(archive, "manifest.json")
        _check(manifest.get("engine") == ENGINE_NAME and manifest.get("kind") == "SPATIOTEMPORAL",
               "Unsupported hybrid engine/kind")
        _check(manifest.get("required_station_ids") == list(STATION_IDS)
               and manifest.get("input_window_steps") == 288 and manifest.get("forecast_horizon_steps") == 96
               and manifest.get("time_step_minutes") == 15, "Wrong hybrid contract")
        _check({"temporal.zip", "route_field.json", "uncertainty.json", "datum_evidence.json"}
               .issubset(manifest.get("files", {})), "Missing hybrid checksums")
        _hash_members(archive, manifest)
        temporal = load_temporal_bytes(archive.read("temporal.zip"))
        field = RouteTidalField(_read_json(archive, "route_field.json"))
        widths = _array(_read_json(archive, "uncertainty.json")["endpoint_absolute_error_q95_m"], (96, 2), "widths")
        _check((widths >= 0).all(), "Negative uncertainty width")
        datum = _read_json(archive, "datum_evidence.json")
        _check(datum.get("target_datum") == "Hon Dau mean sea level", "Wrong datum")
        refs = {s["internal_id"]: s for s in datum.get("stations", [])}
        _check(all(s in refs and refs[s].get("status") == "REFERENCE_SUPPORTED_IDENTITY"
                   and refs[s].get("offset_to_hon_dau_m") == 0 for s in STATION_IDS), "Missing datum reference")
        field_date = datetime.fromisoformat(field.payload["fit_end_utc"])
        _check(field_date < datetime.fromisoformat(manifest["calibration_start_utc"]), "Calibration leaks into harmonic fit")
    result = dict(manifest)
    result["integrity"] = {"status": "validated", "archive_sha256": hashlib.sha256(content).hexdigest()}
    return result, temporal, field, widths


def inspect_hybrid_artifact(content: bytes):
    try:
        return _inspect_hybrid_artifact(content)
    except (KeyError, TypeError, IndexError, zipfile.BadZipFile) as exc:
        raise ValueError(f"Malformed hybrid artifact: {type(exc).__name__}") from exc


@lru_cache(maxsize=4)
def _load(path, modified_ns, size):
    del modified_ns, size
    manifest, temporal, field, widths = inspect_hybrid_artifact(Path(path).read_bytes())
    return HybridRuntime(temporal, field, widths, manifest)


def load_hybrid_model(path):
    path = Path(path).resolve()
    stat = path.stat()
    return _load(str(path), stat.st_mtime_ns, stat.st_size)


def required_station_ids(model):
    # Legacy runtimes keep their original five-gauge contract.
    return STATION_IDS if model and model.engine == ENGINE_NAME else ("tc", "cd", "vn", "mt", "ct")
