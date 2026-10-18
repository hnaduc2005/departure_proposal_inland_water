from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import stat
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any

import h5py
import numpy as np


ENGINE_NAME = "keras_lstm_numpy"
MODEL_MEMBER = "best_lstm_5stations.keras"
STATION_CODES = ("TAN_CHAU", "CHAU_DOC", "VAM_NAO", "MY_THUAN", "CAN_THO")
STATION_IDS = ("tc", "cd", "vn", "mt", "ct")
STATION_ID_BY_CODE = dict(zip(STATION_CODES, STATION_IDS, strict=True))
INPUT_STEPS = 288
FORECAST_STEPS = 96
TIME_STEP_MINUTES = 15
LSTM_UNITS = 128

_MAX_ARCHIVE_MEMBERS = 64
_MAX_UNCOMPRESSED_SIZE = 256 * 1024 * 1024
_MAX_JSON_SIZE = 1024 * 1024
_EXPECTED_LAYERS = ("InputLayer", "LSTM", "Dropout", "Dense", "Reshape")
_SUPPORTED_MODEL_CLASSES = ("Functional", "Sequential")
_WEIGHT_PATHS = {
    "dense_kernel": ("layers/dense/vars/0", (128, 480)),
    "dense_bias": ("layers/dense/vars/1", (480,)),
    "lstm_kernel": ("layers/lstm/cell/vars/0", (5, 512)),
    "lstm_recurrent_kernel": ("layers/lstm/cell/vars/1", (128, 512)),
    "lstm_bias": ("layers/lstm/cell/vars/2", (512,)),
}


class LstmArtifactError(ValueError):
    """Raised when an uploaded LSTM artifact does not match the supported contract."""


def _validate_archive_safety(archive: zipfile.ZipFile) -> None:
    members = archive.infolist()
    if len(members) > _MAX_ARCHIVE_MEMBERS:
        raise LstmArtifactError("Model ZIP contains too many files")
    total_size = 0
    for info in members:
        normalized_name = info.filename.replace("\\", "/")
        path = PurePosixPath(normalized_name)
        if path.is_absolute() or ".." in path.parts:
            raise LstmArtifactError(f"Unsafe path in model ZIP: {info.filename}")
        if info.flag_bits & 0x1:
            raise LstmArtifactError("Encrypted model ZIP members are not supported")
        unix_mode = info.external_attr >> 16
        if unix_mode and stat.S_ISLNK(unix_mode):
            raise LstmArtifactError("Symbolic links are not allowed in model ZIPs")
        total_size += info.file_size
        if total_size > _MAX_UNCOMPRESSED_SIZE:
            raise LstmArtifactError("Model ZIP expands beyond the 256 MB safety limit")


def _read_json(archive: zipfile.ZipFile, name: str) -> dict[str, Any]:
    try:
        info = archive.getinfo(name)
    except KeyError as exc:
        raise LstmArtifactError(f"Model package is missing {name}") from exc
    if info.file_size > _MAX_JSON_SIZE:
        raise LstmArtifactError(f"{name} exceeds 1 MB")
    try:
        value = json.loads(archive.read(info))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LstmArtifactError(f"{name} is not valid JSON") from exc
    if not isinstance(value, dict):
        raise LstmArtifactError(f"{name} must contain a JSON object")
    return value


def _require_equal(actual: Any, expected: Any, label: str) -> None:
    if actual != expected:
        raise LstmArtifactError(
            f"Unsupported {label}: expected {expected!r}, received {actual!r}"
        )


def _inspect_keras_model(model_bytes: bytes) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(io.BytesIO(model_bytes)) as keras_archive:
            _validate_archive_safety(keras_archive)
            metadata = _read_json(keras_archive, "metadata.json")
            config = _read_json(keras_archive, "config.json")
            weights_info = keras_archive.getinfo("model.weights.h5")
            if weights_info.file_size > 64 * 1024 * 1024:
                raise LstmArtifactError("Keras weights exceed the 64 MB safety limit")
            weights_bytes = keras_archive.read(weights_info)
    except (zipfile.BadZipFile, KeyError) as exc:
        raise LstmArtifactError("The selected .keras member is not a valid Keras v3 file") from exc

    # Notebook 01 has exported the same constrained five-layer network as
    # either a Functional or Sequential Keras model.  The NumPy runtime below
    # never executes arbitrary Keras graphs: it uses only the layer order and
    # exact tensors validated here.  Both serializations are therefore safe to
    # support while every architectural and weight check remains strict.
    model_class = config.get("class_name")
    if model_class not in _SUPPORTED_MODEL_CLASSES:
        raise LstmArtifactError(
            "Unsupported Keras model class: expected one of "
            f"{_SUPPORTED_MODEL_CLASSES!r}, received {model_class!r}"
        )
    model_config = config.get("config")
    if not isinstance(model_config, dict):
        raise LstmArtifactError("Keras config does not contain a model configuration")
    layers = model_config.get("layers")
    if not isinstance(layers, list):
        raise LstmArtifactError("Keras config does not contain a layer list")
    _require_equal(
        tuple(layer.get("class_name") for layer in layers),
        _EXPECTED_LAYERS,
        "Keras layer sequence",
    )
    for layer in layers:
        _require_equal(layer.get("module"), "keras.layers", "Keras layer module")

    input_config = layers[0].get("config", {})
    lstm_config = layers[1].get("config", {})
    dropout_config = layers[2].get("config", {})
    dense_config = layers[3].get("config", {})
    reshape_config = layers[4].get("config", {})
    _require_equal(input_config.get("batch_shape"), [None, 288, 5], "input shape")
    _require_equal(input_config.get("dtype"), "float32", "input dtype")
    _require_equal(lstm_config.get("units"), LSTM_UNITS, "LSTM units")
    _require_equal(lstm_config.get("activation"), "tanh", "LSTM activation")
    _require_equal(
        lstm_config.get("recurrent_activation"), "sigmoid", "LSTM recurrent activation"
    )
    _require_equal(lstm_config.get("return_sequences"), False, "return_sequences")
    _require_equal(lstm_config.get("go_backwards"), False, "go_backwards")
    _require_equal(lstm_config.get("stateful"), False, "stateful")
    _require_equal(lstm_config.get("dropout"), 0.0, "LSTM internal dropout")
    _require_equal(
        lstm_config.get("recurrent_dropout"), 0.0, "LSTM recurrent dropout"
    )
    _require_equal(dropout_config.get("rate"), 0.2, "dropout rate")
    _require_equal(dense_config.get("units"), 480, "dense output units")
    _require_equal(dense_config.get("activation"), "linear", "dense activation")
    _require_equal(reshape_config.get("target_shape"), [96, 5], "forecast shape")

    weight_shapes: dict[str, list[int]] = {}
    try:
        with h5py.File(io.BytesIO(weights_bytes), "r") as weights:
            for key, (dataset_path, expected_shape) in _WEIGHT_PATHS.items():
                if dataset_path not in weights:
                    raise LstmArtifactError(f"Keras weights are missing {dataset_path}")
                dataset = weights[dataset_path]
                if not isinstance(dataset, h5py.Dataset):
                    raise LstmArtifactError(f"Keras weight {dataset_path} is not a dataset")
                _require_equal(dataset.shape, expected_shape, f"weight shape {dataset_path}")
                _require_equal(dataset.dtype.name, "float32", f"weight dtype {dataset_path}")
                weight_shapes[key] = list(dataset.shape)
    except OSError as exc:
        raise LstmArtifactError("model.weights.h5 is not a valid HDF5 file") from exc

    return {
        "keras_version": metadata.get("keras_version"),
        "model_class": model_class,
        "model_name": model_config.get("name"),
        "layers": list(_EXPECTED_LAYERS),
        "weight_shapes": weight_shapes,
    }


def _parse_csv(archive: zipfile.ZipFile, name: str) -> list[dict[str, str]]:
    try:
        info = archive.getinfo(name)
    except KeyError as exc:
        raise LstmArtifactError(f"Model package is missing {name}") from exc
    if info.file_size > _MAX_JSON_SIZE:
        raise LstmArtifactError(f"{name} exceeds 1 MB")
    try:
        content = archive.read(info).decode("utf-8-sig")
        return list(csv.DictReader(io.StringIO(content)))
    except UnicodeDecodeError as exc:
        raise LstmArtifactError(f"{name} is not valid UTF-8 CSV") from exc


def _benchmark_metrics(rows: list[dict[str, str]]) -> dict[str, Any]:
    output: dict[str, Any] = {"overall": None, "by_station": {}}
    for row in rows:
        if row.get("method") != "LSTM" or row.get("split") != "test":
            continue
        try:
            metric = {
                "mae_m": float(row["MAE_m"]),
                "rmse_m": float(row["RMSE_m"]),
                "r2": float(row["R2"]),
                "sample_values": int(row["n_values"]),
            }
        except (KeyError, TypeError, ValueError) as exc:
            raise LstmArtifactError("test_metrics.csv has invalid LSTM metrics") from exc
        station = row.get("station")
        if station == "ALL":
            output["overall"] = metric
        elif station in STATION_CODES:
            output["by_station"][station] = metric
    if output["overall"] is None or set(output["by_station"]) != set(STATION_CODES):
        raise LstmArtifactError("test_metrics.csv is missing LSTM benchmark rows")
    return output


def _horizon_metrics(rows: list[dict[str, str]]) -> dict[str, dict[str, float]]:
    output: dict[str, dict[str, float]] = {}
    for row in rows:
        if row.get("method") != "LSTM" or row.get("station") not in STATION_CODES:
            continue
        try:
            hour = str(int(row["horizon_hours"]))
            rmse = float(row["RMSE_m"])
        except (KeyError, TypeError, ValueError) as exc:
            raise LstmArtifactError("horizon_metrics.csv has invalid LSTM metrics") from exc
        output.setdefault(hour, {})[str(row["station"])] = rmse
    if set(output) != {"1", "6", "12", "24"}:
        raise LstmArtifactError("horizon_metrics.csv must contain 1, 6, 12 and 24 hour rows")
    if any(set(values) != set(STATION_CODES) for values in output.values()):
        raise LstmArtifactError("horizon_metrics.csv is missing station RMSE values")
    return output


def inspect_lstm_artifact(source: bytes | Path) -> dict[str, Any]:
    """Validate the known five-station Keras bundle and return a normalized manifest."""
    artifact_bytes = source if isinstance(source, bytes) else source.read_bytes()
    try:
        with zipfile.ZipFile(io.BytesIO(artifact_bytes)) as archive:
            _validate_archive_safety(archive)
            required = {
                MODEL_MEMBER,
                "experiment_config.json",
                "station_mapping.json",
                "dataset_metadata.json",
                "scaler.json",
                "test_metrics.csv",
                "horizon_metrics.csv",
            }
            missing = sorted(required.difference(archive.namelist()))
            if missing:
                raise LstmArtifactError(
                    "LSTM package is missing required files: " + ", ".join(missing)
                )

            experiment = _read_json(archive, "experiment_config.json")
            station_mapping = _read_json(archive, "station_mapping.json")
            dataset = _read_json(archive, "dataset_metadata.json")
            scaler = _read_json(archive, "scaler.json")
            model_bytes = archive.read(MODEL_MEMBER)
            keras_summary = _inspect_keras_model(model_bytes)
            benchmark = _benchmark_metrics(_parse_csv(archive, "test_metrics.csv"))
            horizon_rmse = _horizon_metrics(_parse_csv(archive, "horizon_metrics.csv"))

            model_hashes = {
                name: hashlib.sha256(archive.read(name)).hexdigest()
                for name in (MODEL_MEMBER, "lstm_5stations_final.keras")
                if name in archive.namelist()
            }
    except zipfile.BadZipFile as exc:
        raise LstmArtifactError("Uploaded file is not a valid ZIP archive") from exc

    expected_station_order = list(STATION_CODES)
    _require_equal(experiment.get("input_shape"), [288, 5], "experiment input shape")
    _require_equal(experiment.get("output_shape"), [96, 5], "experiment output shape")
    _require_equal(experiment.get("station_order"), expected_station_order, "station order")
    _require_equal(experiment.get("lstm_units"), LSTM_UNITS, "experiment LSTM units")
    _require_equal(dataset.get("station_order"), expected_station_order, "dataset station order")
    _require_equal(dataset.get("interval_minutes"), TIME_STEP_MINUTES, "dataset interval")
    _require_equal(dataset.get("input_steps"), INPUT_STEPS, "dataset input steps")
    _require_equal(dataset.get("forecast_steps"), FORECAST_STEPS, "dataset forecast steps")
    _require_equal(
        station_mapping,
        {code: index for index, code in enumerate(STATION_CODES)},
        "station mapping",
    )
    _require_equal(scaler.get("station_order"), expected_station_order, "scaler station order")
    _require_equal(scaler.get("type"), "per-station standardization", "scaler type")

    try:
        means = [float(scaler["mean"][code]) for code in STATION_CODES]
        scales = [float(scaler["scale"][code]) for code in STATION_CODES]
    except (KeyError, TypeError, ValueError) as exc:
        raise LstmArtifactError("scaler.json is missing numeric mean/scale values") from exc
    if not all(math.isfinite(value) for value in means + scales):
        raise LstmArtifactError("scaler.json contains non-finite values")
    if any(value <= 0 for value in scales):
        raise LstmArtifactError("scaler.json contains a non-positive scale")

    return {
        "engine": ENGINE_NAME,
        "artifact_format": "keras-v3-zip",
        "dataset_version": str(dataset.get("dataset_version") or "unknown"),
        "input_window_steps": INPUT_STEPS,
        "forecast_horizon_steps": FORECAST_STEPS,
        "time_step_minutes": TIME_STEP_MINUTES,
        "station_order": expected_station_order,
        "station_id_mapping": STATION_ID_BY_CODE,
        "selected_model_member": MODEL_MEMBER,
        "scaler": {"mean": means, "scale": scales},
        "architecture": keras_summary,
        "benchmark_test": benchmark,
        "horizon_rmse_m": horizon_rmse,
        "training": {
            "tensorflow_version": experiment.get("tensorflow_version"),
            "epochs_trained": experiment.get("epochs_trained"),
            "loss": experiment.get("loss"),
            "optimizer": experiment.get("optimizer"),
        },
        "integrity": {
            "archive_sha256": hashlib.sha256(artifact_bytes).hexdigest(),
            "model_sha256": model_hashes,
            "status": "validated",
            "note": (
                "The supplied manifest.sha256 references upstream training artifacts; "
                "runtime hashes were computed directly from this package."
            ),
        },
    }


def _read_weights(artifact_bytes: bytes) -> dict[str, np.ndarray]:
    with zipfile.ZipFile(io.BytesIO(artifact_bytes)) as archive:
        model_bytes = archive.read(MODEL_MEMBER)
    with zipfile.ZipFile(io.BytesIO(model_bytes)) as keras_archive:
        weights_bytes = keras_archive.read("model.weights.h5")
    output: dict[str, np.ndarray] = {}
    with h5py.File(io.BytesIO(weights_bytes), "r") as weights:
        for key, (dataset_path, _shape) in _WEIGHT_PATHS.items():
            output[key] = np.asarray(weights[dataset_path], dtype=np.float32)
    return output


@dataclass(frozen=True)
class LstmRuntimeModel:
    station_codes: tuple[str, ...]
    station_ids: tuple[str, ...]
    means: np.ndarray
    scales: np.ndarray
    lstm_kernel: np.ndarray
    lstm_recurrent_kernel: np.ndarray
    lstm_bias: np.ndarray
    dense_kernel: np.ndarray
    dense_bias: np.ndarray
    horizon_rmse_m: dict[int, np.ndarray]

    def predict(self, history_m: np.ndarray) -> np.ndarray:
        history = np.asarray(history_m, dtype=np.float32)
        expected_shape = (INPUT_STEPS, len(self.station_codes))
        if history.shape != expected_shape:
            raise ValueError(
                f"LSTM history must have shape {expected_shape}, received {history.shape}"
            )
        if not np.isfinite(history).all():
            raise ValueError("LSTM history contains missing or non-finite values")

        standardized = (history - self.means) / self.scales
        hidden = np.zeros(LSTM_UNITS, dtype=np.float32)
        cell = np.zeros(LSTM_UNITS, dtype=np.float32)
        for sample in standardized:
            gates = (
                sample @ self.lstm_kernel
                + hidden @ self.lstm_recurrent_kernel
                + self.lstm_bias
            )
            input_gate, forget_gate, candidate, output_gate = np.split(gates, 4)
            input_gate = _sigmoid(input_gate)
            forget_gate = _sigmoid(forget_gate)
            candidate = np.tanh(candidate)
            output_gate = _sigmoid(output_gate)
            cell = forget_gate * cell + input_gate * candidate
            hidden = output_gate * np.tanh(cell)

        standardized_forecast = (hidden @ self.dense_kernel + self.dense_bias).reshape(
            FORECAST_STEPS, len(self.station_codes)
        )
        forecast = standardized_forecast * self.scales + self.means
        if not np.isfinite(forecast).all():
            raise ValueError("LSTM inference produced non-finite forecast values")
        return forecast.astype(np.float32, copy=False)

    def confidence_widths(self, steps: int) -> np.ndarray:
        if not 1 <= steps <= FORECAST_STEPS:
            raise ValueError(f"LSTM forecast steps must be between 1 and {FORECAST_STEPS}")
        widths = np.empty((steps, len(self.station_codes)), dtype=np.float32)
        anchors = sorted(self.horizon_rmse_m)
        for index in range(steps):
            horizon_hours = (index + 1) * TIME_STEP_MINUTES / 60
            anchor = next((hour for hour in anchors if horizon_hours <= hour), anchors[-1])
            widths[index] = 1.96 * self.horizon_rmse_m[anchor]
        return widths


def _sigmoid(values: np.ndarray) -> np.ndarray:
    clipped = np.clip(values, -60.0, 60.0)
    return 1.0 / (1.0 + np.exp(-clipped))


@lru_cache(maxsize=4)
def _load_lstm_model_cached(
    artifact_path: str, modified_ns: int, size_bytes: int
) -> LstmRuntimeModel:
    del modified_ns, size_bytes
    path = Path(artifact_path)
    artifact_bytes = path.read_bytes()
    manifest = inspect_lstm_artifact(artifact_bytes)
    weights = _read_weights(artifact_bytes)
    scaler = manifest["scaler"]
    horizon = {
        int(hour): np.asarray(
            [station_values[code] for code in STATION_CODES], dtype=np.float32
        )
        for hour, station_values in manifest["horizon_rmse_m"].items()
    }
    return LstmRuntimeModel(
        station_codes=STATION_CODES,
        station_ids=STATION_IDS,
        means=np.asarray(scaler["mean"], dtype=np.float32),
        scales=np.asarray(scaler["scale"], dtype=np.float32),
        lstm_kernel=weights["lstm_kernel"],
        lstm_recurrent_kernel=weights["lstm_recurrent_kernel"],
        lstm_bias=weights["lstm_bias"],
        dense_kernel=weights["dense_kernel"],
        dense_bias=weights["dense_bias"],
        horizon_rmse_m=horizon,
    )


def load_lstm_model(artifact_path: str | Path) -> LstmRuntimeModel:
    path = Path(artifact_path).resolve()
    if not path.is_file():
        raise LstmArtifactError(f"LSTM artifact does not exist: {path.name}")
    file_stat = path.stat()
    return _load_lstm_model_cached(str(path), file_stat.st_mtime_ns, file_stat.st_size)
