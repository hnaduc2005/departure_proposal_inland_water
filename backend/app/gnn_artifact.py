from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import math
import re
import stat
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping, Sequence

import numpy as np


ENGINE_NAME = "torch_gnn_lstm_v1"
ARTIFACT_FORMAT = "torch-state-dict-npz-v1"
MODEL_KIND = "SPATIOTEMPORAL"
STATION_CODES = ("TAN_CHAU", "CHAU_DOC", "VAM_NAO", "MY_THUAN", "CAN_THO")
STATION_IDS = ("tc", "cd", "vn", "mt", "ct")
STATION_ID_BY_CODE = dict(zip(STATION_CODES, STATION_IDS, strict=True))

INPUT_STEPS = 288
FORECAST_STEPS = 96
TIME_STEP_MINUTES = 15
NODE_COUNT = 5
EDGE_COUNT = 8
DYNAMIC_FEATURE_COUNT = 35
STATIC_FEATURE_COUNT = 21
EDGE_FEATURE_COUNT = 9

CORE_SCHEMA_VERSION = "gnn-lstm-core-simulation-v1"
CORE_DYNAMIC_FEATURES = (
    "water_level_m", "hour_sin", "hour_cos", "day_of_year_sin", "day_of_year_cos",
    "water_level_observed_mask", "water_level_source_missing_flag",
)
CORE_STATIC_FEATURES = ("latitude_deg", "longitude_deg", "bottom_elevation_m", "channel_width_m")
CORE_EDGE_FEATURES = (
    "length_km", "direction_flag", "reverse_direction_flag", "bottom_difference_m", "bottom_slope_m_per_km",
)

_EXPECTED_DYNAMIC_FEATURES = (
    "water_level_m",
    "merra_precip_lag1h_mm_hour",
    "merra_antecedent_1h_mm",
    "merra_antecedent_3h_mm",
    "merra_antecedent_6h_mm",
    "merra_antecedent_12h_mm",
    "merra_antecedent_24h_mm",
    "imerg_antecedent_1d_mm",
    "imerg_antecedent_3d_mm",
    "imerg_antecedent_7d_mm",
    "vung_tau_tide_anomaly_lag_0h_m",
    "vung_tau_tide_anomaly_lag_3h_m",
    "vung_tau_tide_anomaly_lag_6h_m",
    "vung_tau_tide_anomaly_lag_12h_m",
    "vung_tau_tide_anomaly_lag_24h_m",
    "hour_sin",
    "hour_cos",
    "day_of_year_sin",
    "day_of_year_cos",
    "water_level_observed_mask",
    "water_level_source_missing_flag",
    "merra_precip_lag1h_mm_hour_valid_mask",
    "merra_antecedent_1h_mm_valid_mask",
    "merra_antecedent_3h_mm_valid_mask",
    "merra_antecedent_6h_mm_valid_mask",
    "merra_antecedent_12h_mm_valid_mask",
    "merra_antecedent_24h_mm_valid_mask",
    "imerg_antecedent_1d_mm_valid_mask",
    "imerg_antecedent_3d_mm_valid_mask",
    "imerg_antecedent_7d_mm_valid_mask",
    "vung_tau_tide_anomaly_lag_0h_m_valid_mask",
    "vung_tau_tide_anomaly_lag_3h_m_valid_mask",
    "vung_tau_tide_anomaly_lag_6h_m_valid_mask",
    "vung_tau_tide_anomaly_lag_12h_m_valid_mask",
    "vung_tau_tide_anomaly_lag_24h_m_valid_mask",
)
_METEOROLOGY_CONTINUOUS_FEATURES = (
    "power_air_temperature_lag1h_c",
    "power_relative_humidity_lag1h_pct",
    "power_surface_pressure_lag1h_kpa",
    "power_wind_speed_10m_lag1h_m_s",
    "power_wind_direction_10m_lag1h_sin",
    "power_wind_direction_10m_lag1h_cos",
    "power_surface_pressure_change_3h_kpa",
)
_METEOROLOGY_VALID_MASK_FEATURES = tuple(
    f"{name}_valid_mask" for name in _METEOROLOGY_CONTINUOUS_FEATURES
)
_EXPECTED_DYNAMIC_FEATURES_V1_1 = (
    _EXPECTED_DYNAMIC_FEATURES[:19]
    + _METEOROLOGY_CONTINUOUS_FEATURES
    + _EXPECTED_DYNAMIC_FEATURES[19:]
    + _METEOROLOGY_VALID_MASK_FEATURES
)
_SUPPORTED_DYNAMIC_FEATURE_SCHEMAS = (
    _EXPECTED_DYNAMIC_FEATURES,
    _EXPECTED_DYNAMIC_FEATURES_V1_1,
)
_EXPECTED_STATIC_FEATURES = (
    "latitude_deg",
    "longitude_deg",
    "copernicus_dem_elevation_m",
    "copernicus_dem_slope_deg",
    "mrc_annual_rainfall_1985_2020",
    "mrc_annual_runoff_1985_2020",
    "jrc_permanent_water_fraction_500m_1984_2021",
    "jrc_distance_to_permanent_water_m_1984_2021",
    "jrc_effective_water_width_proxy_m_500m_1984_2021",
    "hydrorivers_reach_length_km",
    "hydrorivers_distance_downstream_km",
    "hydrorivers_distance_upstream_km",
    "hydrorivers_local_catchment_km2",
    "hydrorivers_upstream_area_km2",
    "hydrorivers_modelled_long_term_discharge_prior_m3s",
    "hydrorivers_strahler_order",
    "hydrorivers_flow_order",
    "hydrobasins_distance_to_sink_km",
    "hydrobasins_subbasin_area_km2",
    "hydrobasins_upstream_area_km2",
    "hydrobasins_network_order",
)
_EXPECTED_EDGE_FEATURES = (
    "length_km",
    "direction_flag",
    "reverse_direction_flag",
    "source_minus_target_dem_m",
    "elevation_slope_m_per_km",
    "hydrologic_source_stream_order",
    "hydrologic_source_upstream_area_km2",
    "branch_mainstem_indicator",
    "hydrorivers_path_length_flag",
)

_EXPECTED_DIRECTED_EDGES = {
    (0, 2),
    (2, 0),
    (0, 3),
    (3, 0),
    (1, 4),
    (4, 1),
    (2, 4),
    (4, 2),
}
_EXPECTED_FORWARD_EDGES = {(0, 2), (0, 3), (1, 4), (2, 4)}
_REQUIRED_HORIZONS_HOURS = (1, 6, 12, 24)

_REQUIRED_MEMBERS = {
    "manifest.json",
    "architecture.json",
    "model_weights.npz",
    "feature_schema.json",
    "station_mapping.json",
    "dataset_metadata.json",
    "scalers/target_scaler.json",
    "graph/edge_index.npy",
    "graph/edge_attr.npy",
    "graph/node_features.npy",
    "test_metrics.csv",
    "horizon_metrics.csv",
    "checksums.sha256",
}

_MAX_ARCHIVE_MEMBERS = 96
_MAX_UNCOMPRESSED_SIZE = 256 * 1024 * 1024
_MAX_JSON_SIZE = 2 * 1024 * 1024
_MAX_CSV_SIZE = 8 * 1024 * 1024
_MAX_CHECKSUM_SIZE = 256 * 1024
_MAX_NPZ_MEMBERS = 512
_MAX_NPZ_UNCOMPRESSED_SIZE = 128 * 1024 * 1024
_MAX_PARAMETER_COUNT = _MAX_NPZ_UNCOMPRESSED_SIZE // np.dtype(np.float32).itemsize
_CHECKSUM_LINE = re.compile(r"^([0-9a-fA-F]{64})[ \t]+\*?(.+?)\s*$")


class GnnArtifactError(ValueError):
    """Raised when a GNN-LSTM ZIP does not satisfy the supported contract."""


def _safe_member_name(name: str) -> str:
    normalized = name.replace("\\", "/")
    canonical = normalized[:-1] if normalized.endswith("/") else normalized
    path = PurePosixPath(canonical)
    if (
        not canonical
        or "\x00" in normalized
        or path.is_absolute()
        or ".." in path.parts
        or canonical != path.as_posix()
        or (path.parts and ":" in path.parts[0])
    ):
        raise GnnArtifactError(f"Unsafe path in GNN model ZIP: {name}")
    return normalized


def _validate_archive_safety(archive: zipfile.ZipFile) -> set[str]:
    members = archive.infolist()
    if len(members) > _MAX_ARCHIVE_MEMBERS:
        raise GnnArtifactError("GNN model ZIP contains too many members")

    seen: set[str] = set()
    seen_casefold: set[str] = set()
    regular_files: set[str] = set()
    total_size = 0
    for info in members:
        normalized = _safe_member_name(info.filename)
        folded = normalized.casefold()
        if normalized in seen or folded in seen_casefold:
            raise GnnArtifactError(f"Duplicate member in GNN model ZIP: {normalized}")
        seen.add(normalized)
        seen_casefold.add(folded)

        if info.flag_bits & 0x1:
            raise GnnArtifactError("Encrypted GNN model ZIP members are not supported")
        unix_mode = info.external_attr >> 16
        if unix_mode and stat.S_ISLNK(unix_mode):
            raise GnnArtifactError("Symbolic links are not allowed in GNN model ZIPs")
        if info.is_dir():
            continue
        regular_files.add(normalized)
        total_size += info.file_size
        if total_size > _MAX_UNCOMPRESSED_SIZE:
            raise GnnArtifactError(
                "GNN model ZIP expands beyond the 256 MB safety limit"
            )
    return regular_files


def _get_info(archive: zipfile.ZipFile, name: str) -> zipfile.ZipInfo:
    try:
        info = archive.getinfo(name)
    except KeyError as exc:
        raise GnnArtifactError(f"GNN model package is missing {name}") from exc
    if info.is_dir():
        raise GnnArtifactError(f"GNN model package member {name} must be a file")
    return info


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for key, value in pairs:
        if key in output:
            raise GnnArtifactError(f"JSON object contains duplicate key {key!r}")
        output[key] = value
    return output


def _reject_json_constant(value: str) -> None:
    raise GnnArtifactError(f"JSON contains non-finite numeric constant {value}")


def _read_json(archive: zipfile.ZipFile, name: str) -> dict[str, Any]:
    info = _get_info(archive, name)
    if info.file_size > _MAX_JSON_SIZE:
        raise GnnArtifactError(f"{name} exceeds 2 MB")
    try:
        value = json.loads(
            archive.read(info),
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GnnArtifactError(f"{name} is not valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise GnnArtifactError(f"{name} must contain a JSON object")
    return value


def _read_csv(
    archive: zipfile.ZipFile, name: str
) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    info = _get_info(archive, name)
    if info.file_size > _MAX_CSV_SIZE:
        raise GnnArtifactError(f"{name} exceeds 8 MB")
    try:
        content = archive.read(info).decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise GnnArtifactError(f"{name} is not valid UTF-8 CSV") from exc
    try:
        reader = csv.DictReader(io.StringIO(content, newline=""))
        if not reader.fieldnames:
            raise GnnArtifactError(f"{name} does not contain a CSV header")
        fields = tuple(reader.fieldnames)
        if any(not field or field.strip() != field for field in fields):
            raise GnnArtifactError(f"{name} contains an invalid CSV column name")
        if len(set(fields)) != len(fields):
            raise GnnArtifactError(f"{name} contains duplicate CSV columns")
        rows = [row for row in reader if any(str(value or "").strip() for value in row.values())]
    except csv.Error as exc:
        raise GnnArtifactError(f"{name} is not valid CSV") from exc
    if not rows:
        raise GnnArtifactError(f"{name} does not contain data rows")
    if len(rows) > 100_000:
        raise GnnArtifactError(f"{name} contains too many data rows")
    if any(None in row for row in rows):
        raise GnnArtifactError(f"{name} contains rows wider than its header")
    return fields, rows


def _validate_checksums(
    archive: zipfile.ZipFile, regular_files: set[str]
) -> dict[str, str]:
    info = _get_info(archive, "checksums.sha256")
    if info.file_size > _MAX_CHECKSUM_SIZE:
        raise GnnArtifactError("checksums.sha256 exceeds 256 KB")
    try:
        content = archive.read(info).decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise GnnArtifactError("checksums.sha256 is not valid UTF-8") from exc

    expected: dict[str, str] = {}
    for line_number, raw_line in enumerate(content.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        match = _CHECKSUM_LINE.fullmatch(line)
        if match is None:
            raise GnnArtifactError(
                f"checksums.sha256 has an invalid line at {line_number}"
            )
        digest, raw_name = match.groups()
        name = _safe_member_name(raw_name)
        if name == "checksums.sha256":
            raise GnnArtifactError("checksums.sha256 cannot checksum itself")
        if name in expected:
            raise GnnArtifactError(f"checksums.sha256 repeats {name}")
        if name not in regular_files:
            raise GnnArtifactError(f"checksums.sha256 references missing member {name}")
        expected[name] = digest.lower()

    protected_files = regular_files - {"checksums.sha256"}
    missing = sorted(protected_files - set(expected))
    extra = sorted(set(expected) - protected_files)
    if missing or extra:
        details: list[str] = []
        if missing:
            details.append("missing hashes for " + ", ".join(missing))
        if extra:
            details.append("unexpected hashes for " + ", ".join(extra))
        raise GnnArtifactError("Incomplete checksums.sha256: " + "; ".join(details))

    for name, expected_digest in expected.items():
        actual_digest = hashlib.sha256(archive.read(name)).hexdigest()
        if not hmac.compare_digest(actual_digest, expected_digest):
            raise GnnArtifactError(f"SHA-256 mismatch for {name}")
    return expected


def _require_equal(actual: Any, expected: Any, label: str) -> None:
    if actual != expected:
        raise GnnArtifactError(
            f"Unsupported {label}: expected {expected!r}, received {actual!r}"
        )


def _strict_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise GnnArtifactError(f"{label} must be an integer")
    return int(value)


def _require_int_field(
    value: Mapping[str, Any], names: Sequence[str], expected: int, label: str
) -> int:
    present = [(name, value[name]) for name in names if name in value]
    if not present:
        raise GnnArtifactError(f"Missing {label}")
    parsed = [_strict_int(item, f"{label} ({name})") for name, item in present]
    if len(set(parsed)) != 1:
        raise GnnArtifactError(f"Conflicting aliases for {label}")
    _require_equal(parsed[0], expected, label)
    return parsed[0]


def _feature_list(value: Mapping[str, Any], name: str) -> list[str]:
    candidate = value.get(name)
    if candidate is None and isinstance(value.get("features"), dict):
        candidate = value["features"].get(name)
    if not isinstance(candidate, list) or not candidate:
        raise GnnArtifactError(f"feature_schema.json must define a non-empty {name} list")
    if any(not isinstance(item, str) or not item.strip() for item in candidate):
        raise GnnArtifactError(f"feature_schema.json {name} contains an invalid name")
    if len(set(candidate)) != len(candidate):
        raise GnnArtifactError(f"feature_schema.json {name} contains duplicate names")
    return list(candidate)


def _validate_feature_schema(schema: Mapping[str, Any]) -> dict[str, list[str]]:
    features = {
        "dynamic": _feature_list(schema, "dynamic"),
        "static": _feature_list(schema, "static"),
        "edge": _feature_list(schema, "edge"),
        "target": _feature_list(schema, "target"),
    }
    dynamic_tuple = tuple(features["dynamic"])
    if dynamic_tuple == CORE_DYNAMIC_FEATURES:
        _require_equal(features["static"], list(CORE_STATIC_FEATURES), "core static features")
        _require_equal(features["edge"], list(CORE_EDGE_FEATURES), "core edge features")
        _require_equal(features["target"], ["water_level_m"], "core target features")
        return features
    if dynamic_tuple not in _SUPPORTED_DYNAMIC_FEATURE_SCHEMAS:
        raise GnnArtifactError(
            "ordered dynamic feature schema must match supported v1.0 or v1.1 schema"
        )
    _require_equal(len(features["static"]), STATIC_FEATURE_COUNT, "static feature count")
    _require_equal(len(features["edge"]), EDGE_FEATURE_COUNT, "edge feature count")
    _require_equal(
        features["static"], list(_EXPECTED_STATIC_FEATURES),
        "ordered static feature schema",
    )
    _require_equal(
        features["edge"], list(_EXPECTED_EDGE_FEATURES),
        "ordered edge feature schema",
    )
    _require_equal(features["target"], ["water_level_m"], "target feature list")
    if "water_level_m" not in features["dynamic"]:
        raise GnnArtifactError("Dynamic features must include water_level_m")
    required_edge_features = {"direction_flag", "reverse_direction_flag"}
    if not required_edge_features.issubset(features["edge"]):
        raise GnnArtifactError(
            "Edge features must include direction_flag and reverse_direction_flag"
        )
    return features


def _metadata_station_order(metadata: Mapping[str, Any]) -> list[str]:
    direct = metadata.get("station_order")
    if isinstance(direct, list):
        return list(direct)
    stations = metadata.get("stations")
    if not isinstance(stations, list) or len(stations) != NODE_COUNT:
        raise GnnArtifactError("dataset_metadata.json is missing the five station records")
    if any(not isinstance(station, dict) for station in stations):
        raise GnnArtifactError("dataset_metadata.json contains an invalid station record")
    try:
        node_indices = [
            _strict_int(station["node_index"], "station node_index")
            for station in stations
        ]
        _require_equal(sorted(node_indices), list(range(NODE_COUNT)), "station node indices")
        ordered = [station for _, station in sorted(zip(node_indices, stations, strict=True))]
        return [str(station["code"]) for station in ordered]
    except KeyError as exc:
        raise GnnArtifactError(
            "dataset_metadata.json station records require code and node_index"
        ) from exc


def _validate_dataset_metadata(
    metadata: Mapping[str, Any], features: Mapping[str, list[str]]
) -> None:
    _require_equal(_metadata_station_order(metadata), list(STATION_CODES), "dataset station order")

    sequence = metadata.get("sequence")
    if not isinstance(sequence, dict):
        sequence = metadata
    _require_int_field(sequence, ("L", "input_window_steps"), INPUT_STEPS, "dataset input steps")
    _require_int_field(sequence, ("H", "forecast_horizon_steps"), FORECAST_STEPS, "dataset forecast steps")
    _require_int_field(
        sequence, ("timestep_minutes", "time_step_minutes", "interval_minutes"),
        TIME_STEP_MINUTES, "dataset timestep minutes"
    )

    metadata_features = metadata.get("features")
    if not isinstance(metadata_features, dict):
        raise GnnArtifactError("dataset_metadata.json must contain feature definitions")
    for name in ("dynamic", "static", "edge", "target"):
        metadata_value = metadata_features.get(name)
        if name == "target" and isinstance(metadata_value, str):
            metadata_value = [metadata_value]
        _require_equal(metadata_value, features[name], f"dataset {name} features")

    graph = metadata.get("graph")
    if not isinstance(graph, dict):
        raise GnnArtifactError("dataset_metadata.json must contain graph metadata")
    _require_int_field(graph, ("node_count", "num_nodes"), NODE_COUNT, "dataset graph node count")
    _require_int_field(
        graph, ("edge_count_with_reverse_message_edges", "edge_count", "num_edges"),
        EDGE_COUNT, "dataset graph edge count"
    )

    leakage = metadata.get("leakage_audit")
    if not isinstance(leakage, dict) or leakage.get("status") != "PASS":
        raise GnnArtifactError("dataset_metadata.json must report a PASS leakage audit")
    if leakage.get("failed_checks") not in (None, []):
        raise GnnArtifactError("dataset_metadata.json reports failed leakage checks")
    detected = leakage.get("features_with_detected_leakage")
    if detected not in (None, []):
        raise GnnArtifactError("dataset_metadata.json reports features with leakage")


def _load_npy(
    archive: zipfile.ZipFile,
    name: str,
    *,
    dtype: np.dtype[Any],
    shape: tuple[int, ...],
) -> np.ndarray:
    data = archive.read(_get_info(archive, name))
    buffer = io.BytesIO(data)
    try:
        value = np.load(buffer, allow_pickle=False)
    except (OSError, ValueError, EOFError) as exc:
        raise GnnArtifactError(f"{name} is not a valid NPY array") from exc
    if not isinstance(value, np.ndarray):
        raise GnnArtifactError(f"{name} must contain one NPY array")
    if buffer.tell() != len(data):
        raise GnnArtifactError(f"{name} contains trailing data")
    _require_equal(value.dtype, np.dtype(dtype), f"{name} dtype")
    _require_equal(value.shape, shape, f"{name} shape")
    return value


def _validate_graph(
    edge_index: np.ndarray,
    edge_attr: np.ndarray,
    node_features: np.ndarray,
    feature_schema: Mapping[str, list[str]],
) -> None:
    if not np.isfinite(edge_attr).all():
        raise GnnArtifactError("graph/edge_attr.npy contains non-finite values")
    if not np.isfinite(node_features).all():
        raise GnnArtifactError("graph/node_features.npy contains non-finite values")
    if np.any(edge_index < 0) or np.any(edge_index >= NODE_COUNT):
        raise GnnArtifactError("graph/edge_index.npy contains an out-of-range node index")

    edges = [tuple(int(item) for item in edge_index[:, index]) for index in range(EDGE_COUNT)]
    if len(set(edges)) != EDGE_COUNT:
        raise GnnArtifactError("graph/edge_index.npy contains duplicate edges")
    if any(source == target for source, target in edges):
        raise GnnArtifactError("graph/edge_index.npy contains a self edge")
    _require_equal(set(edges), _EXPECTED_DIRECTED_EDGES, "five-station river topology")

    edge_features = feature_schema["edge"]
    direction_index = edge_features.index("direction_flag")
    reverse_index = edge_features.index("reverse_direction_flag")
    for index, edge in enumerate(edges):
        direction = float(edge_attr[index, direction_index])
        reverse = float(edge_attr[index, reverse_index])
        expected_direction = 1.0 if edge in _EXPECTED_FORWARD_EDGES else -1.0
        expected_reverse = 0.0 if edge in _EXPECTED_FORWARD_EDGES else 1.0
        if not math.isclose(direction, expected_direction, abs_tol=1e-6):
            raise GnnArtifactError(f"Incorrect direction_flag for graph edge {edge}")
        if not math.isclose(reverse, expected_reverse, abs_tol=1e-6):
            raise GnnArtifactError(f"Incorrect reverse_direction_flag for graph edge {edge}")


def _parameter_shapes(architecture: Mapping[str, Any]) -> dict[str, tuple[int, ...]]:
    raw = architecture.get("parameter_shapes")
    if not isinstance(raw, dict) or not raw:
        raise GnnArtifactError("architecture.json must contain parameter_shapes")
    if len(raw) > _MAX_NPZ_MEMBERS:
        raise GnnArtifactError("architecture.json declares too many parameters")

    output: dict[str, tuple[int, ...]] = {}
    total = 0
    for name, raw_shape in raw.items():
        if (
            not isinstance(name, str)
            or not name
            or len(name) > 240
            or "\x00" in name
            or name.startswith("__")
        ):
            raise GnnArtifactError("architecture.json contains an invalid parameter name")
        if not isinstance(raw_shape, list) or not 1 <= len(raw_shape) <= 8:
            raise GnnArtifactError(f"Invalid declared shape for parameter {name}")
        shape = tuple(_strict_int(size, f"parameter shape {name}") for size in raw_shape)
        if any(size <= 0 for size in shape):
            raise GnnArtifactError(f"Parameter {name} has a non-positive dimension")
        elements = math.prod(shape)
        total += elements
        if total > _MAX_PARAMETER_COUNT:
            raise GnnArtifactError("Declared GNN parameters exceed the 128 MB safety limit")
        output[name] = shape

    if "parameter_count" in architecture:
        declared_count = _strict_int(architecture["parameter_count"], "parameter_count")
        _require_equal(declared_count, total, "architecture parameter count")
    return output


def _validate_inner_npz_safety(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if len(members) > _MAX_NPZ_MEMBERS:
                raise GnnArtifactError("model_weights.npz contains too many arrays")
            total = 0
            names: set[str] = set()
            for info in members:
                name = _safe_member_name(info.filename)
                if info.is_dir() or not name.endswith(".npy"):
                    raise GnnArtifactError("model_weights.npz may only contain NPY arrays")
                if name in names:
                    raise GnnArtifactError(f"model_weights.npz repeats member {name}")
                names.add(name)
                total += info.file_size
                if total > _MAX_NPZ_UNCOMPRESSED_SIZE:
                    raise GnnArtifactError(
                        "model_weights.npz expands beyond the 128 MB safety limit"
                    )
    except zipfile.BadZipFile as exc:
        raise GnnArtifactError("model_weights.npz is not a valid NPZ archive") from exc


def _inspect_weights(
    archive: zipfile.ZipFile, declared_shapes: Mapping[str, tuple[int, ...]]
) -> dict[str, list[int]]:
    data = archive.read(_get_info(archive, "model_weights.npz"))
    _validate_inner_npz_safety(data)
    try:
        with np.load(io.BytesIO(data), allow_pickle=False) as weights:
            names = set(weights.files)
            _require_equal(names, set(declared_shapes), "model weight keys")
            output: dict[str, list[int]] = {}
            for name, expected_shape in declared_shapes.items():
                value = weights[name]
                if not isinstance(value, np.ndarray):
                    raise GnnArtifactError(f"Model weight {name} is not an array")
                _require_equal(value.dtype, np.dtype(np.float32), f"model weight {name} dtype")
                _require_equal(value.shape, expected_shape, f"model weight {name} shape")
                if not np.isfinite(value).all():
                    raise GnnArtifactError(f"Model weight {name} contains non-finite values")
                output[name] = list(value.shape)
    except (OSError, ValueError, EOFError, KeyError) as exc:
        if isinstance(exc, GnnArtifactError):
            raise
        raise GnnArtifactError("model_weights.npz contains invalid arrays") from exc
    return output


def _validate_manifest(manifest: Mapping[str, Any], dynamic_feature_count: int) -> None:
    core = dynamic_feature_count == len(CORE_DYNAMIC_FEATURES)
    _require_equal(manifest.get("engine"), ENGINE_NAME, "GNN engine")
    _require_equal(manifest.get("artifact_format"), ARTIFACT_FORMAT, "GNN artifact format")
    _require_equal(manifest.get("kind"), MODEL_KIND, "GNN-LSTM model kind")
    _require_equal(manifest.get("station_order"), list(STATION_CODES), "manifest station order")
    _require_int_field(
        manifest, ("input_window_steps", "L"), INPUT_STEPS, "manifest input steps"
    )
    _require_int_field(
        manifest, ("forecast_horizon_steps", "H"), FORECAST_STEPS,
        "manifest forecast steps"
    )
    _require_int_field(
        manifest, ("time_step_minutes", "timestep_minutes"), TIME_STEP_MINUTES,
        "manifest timestep minutes"
    )
    _require_int_field(manifest, ("node_count", "num_nodes"), NODE_COUNT, "manifest node count")
    _require_int_field(manifest, ("edge_count", "num_edges"), EDGE_COUNT, "manifest edge count")
    _require_int_field(
        manifest, ("dynamic_feature_count", "num_dynamic_features"),
        dynamic_feature_count, "manifest dynamic feature count"
    )
    _require_int_field(
        manifest, ("static_feature_count", "num_static_features"),
        len(CORE_STATIC_FEATURES) if core else STATIC_FEATURE_COUNT, "manifest static feature count"
    )
    _require_int_field(
        manifest, ("edge_feature_count", "num_edge_features"),
        len(CORE_EDGE_FEATURES) if core else EDGE_FEATURE_COUNT, "manifest edge feature count"
    )
    dataset_version = manifest.get("dataset_version")
    if not isinstance(dataset_version, str) or not dataset_version.strip() or len(dataset_version) > 160:
        raise GnnArtifactError("manifest.dataset_version must be a non-empty string")
    version = manifest.get("version")
    if version is not None and (
        not isinstance(version, str) or not version.strip() or len(version) > 64
    ):
        raise GnnArtifactError("manifest.version must be a non-empty string")


def _validate_architecture(
    architecture: Mapping[str, Any], dynamic_features: Sequence[str]
) -> dict[str, tuple[int, ...]]:
    core = tuple(dynamic_features) == CORE_DYNAMIC_FEATURES
    static_count = len(CORE_STATIC_FEATURES) if core else STATIC_FEATURE_COUNT
    edge_count = len(CORE_EDGE_FEATURES) if core else EDGE_FEATURE_COUNT
    if architecture.get("engine") is not None:
        _require_equal(architecture.get("engine"), ENGINE_NAME, "architecture engine")
    _require_equal(
        architecture.get("model_class"),
        "SharedTemporalGNN",
        "architecture model_class",
    )

    config = architecture.get("config")
    dimension_source: Mapping[str, Any]
    if isinstance(config, dict):
        dimension_source = {**architecture, **config}
    else:
        dimension_source = architecture
    _require_int_field(
        dimension_source, ("input_window_steps", "L"), INPUT_STEPS,
        "architecture input steps"
    )
    _require_int_field(
        dimension_source, ("forecast_horizon_steps", "H"), FORECAST_STEPS,
        "architecture forecast steps"
    )
    _require_int_field(
        dimension_source, ("dynamic_feature_count", "num_dynamic_features", "dynamic_features"),
        len(dynamic_features), "architecture dynamic feature count"
    )
    _require_int_field(
        dimension_source, ("static_feature_count", "num_static_features", "static_features"),
        static_count, "architecture static feature count"
    )
    _require_int_field(
        dimension_source, ("edge_feature_count", "num_edge_features", "edge_features"),
        edge_count, "architecture edge feature count"
    )
    _require_int_field(
        dimension_source, ("node_count", "num_nodes"), NODE_COUNT,
        "architecture node count"
    )

    def positive_dimension(name: str, *, maximum: int) -> int:
        value = _strict_int(dimension_source.get(name), f"architecture {name}")
        if not 1 <= value <= maximum:
            raise GnnArtifactError(
                f"architecture {name} must be between 1 and {maximum}"
            )
        return value

    temporal_hidden = positive_dimension("temporal_hidden_dim", maximum=1024)
    temporal_layers = positive_dimension("temporal_layers", maximum=4)
    static_hidden = positive_dimension("static_hidden_dim", maximum=1024)
    graph_hidden = positive_dimension("graph_hidden_dim", maximum=2048)
    graph_layers = positive_dimension("graph_layers", maximum=8)
    forecast_hidden = positive_dimension("forecast_hidden_dim", maximum=2048)
    raw_dropout = dimension_source.get("dropout")
    if isinstance(raw_dropout, bool):
        raise GnnArtifactError("architecture dropout must be numeric")
    try:
        dropout = float(raw_dropout)
    except (TypeError, ValueError) as exc:
        raise GnnArtifactError("architecture dropout must be numeric") from exc
    if not math.isfinite(dropout) or not 0.0 <= dropout < 1.0:
        raise GnnArtifactError("architecture dropout must be in [0, 1)")
    _require_int_field(
        dimension_source,
        ("water_level_feature_index",),
        dynamic_features.index("water_level_m"),
        "architecture water-level feature index",
    )
    _require_int_field(
        dimension_source,
        ("water_level_observed_mask_index",),
        dynamic_features.index("water_level_observed_mask"),
        "architecture water-level observed-mask index",
    )
    _require_equal(
        dimension_source.get("residual_last_water_level"),
        True,
        "architecture residual policy",
    )

    expected: dict[str, tuple[int, ...]] = {}
    for layer in range(temporal_layers):
        layer_input = len(dynamic_features) if layer == 0 else temporal_hidden
        prefix = f"temporal_encoder"
        expected[f"{prefix}.weight_ih_l{layer}"] = (4 * temporal_hidden, layer_input)
        expected[f"{prefix}.weight_hh_l{layer}"] = (4 * temporal_hidden, temporal_hidden)
        expected[f"{prefix}.bias_ih_l{layer}"] = (4 * temporal_hidden,)
        expected[f"{prefix}.bias_hh_l{layer}"] = (4 * temporal_hidden,)

    expected.update(
        {
            "static_encoder.0.weight": (static_hidden, static_count),
            "static_encoder.0.bias": (static_hidden,),
            "static_encoder.2.weight": (static_hidden,),
            "static_encoder.2.bias": (static_hidden,),
            "fusion.0.weight": (
                graph_hidden,
                temporal_hidden + static_hidden + 1,
            ),
            "fusion.0.bias": (graph_hidden,),
            "fusion.2.weight": (graph_hidden,),
            "fusion.2.bias": (graph_hidden,),
        }
    )
    for layer in range(graph_layers):
        prefix = f"graph_blocks.{layer}"
        expected.update(
            {
                f"{prefix}.message_linear.weight": (graph_hidden, graph_hidden),
                f"{prefix}.edge_gate.0.weight": (graph_hidden, edge_count),
                f"{prefix}.edge_gate.0.bias": (graph_hidden,),
                f"{prefix}.edge_bias.weight": (graph_hidden, edge_count),
                f"{prefix}.self_linear.weight": (graph_hidden, graph_hidden),
                f"{prefix}.self_linear.bias": (graph_hidden,),
                f"{prefix}.norm.weight": (graph_hidden,),
                f"{prefix}.norm.bias": (graph_hidden,),
            }
        )
    expected.update(
        {
            "forecast_head.0.weight": (forecast_hidden, graph_hidden),
            "forecast_head.0.bias": (forecast_hidden,),
            "forecast_head.3.weight": (FORECAST_STEPS, forecast_hidden),
            "forecast_head.3.bias": (FORECAST_STEPS,),
        }
    )
    declared = _parameter_shapes(architecture)
    _require_equal(declared, expected, "SharedTemporalGNN parameter shapes")
    return declared


def _validate_station_mapping(mapping: Mapping[str, Any]) -> None:
    expected = {code: index for index, code in enumerate(STATION_CODES)}
    _require_equal(mapping, expected, "station mapping")


def _validate_target_scaler(scaler: Mapping[str, Any]) -> dict[str, float]:
    try:
        mean = float(scaler["mean"])
        scale = float(scaler["scale"])
    except (KeyError, TypeError, ValueError) as exc:
        raise GnnArtifactError(
            "scalers/target_scaler.json must contain scalar mean and scale"
        ) from exc
    if not math.isfinite(mean) or not math.isfinite(scale):
        raise GnnArtifactError("Target scaler contains non-finite values")
    if scale <= 0:
        raise GnnArtifactError("Target scaler scale must be positive")
    fit_description = str(scaler.get("fit_label") or scaler.get("fit_scope") or "")
    if "train" not in fit_description.casefold():
        raise GnnArtifactError("Target scaler must explicitly declare TRAIN-only fitting")
    version = scaler.get("version")
    if not isinstance(version, str) or not version.strip():
        raise GnnArtifactError("Target scaler must declare its version")
    return {"mean": mean, "scale": scale}


def _float_metric(row: Mapping[str, str], column: str, source: str) -> float:
    try:
        value = float(row[column])
    except (KeyError, TypeError, ValueError) as exc:
        raise GnnArtifactError(f"{source} contains invalid {column}") from exc
    if not math.isfinite(value):
        raise GnnArtifactError(f"{source} contains non-finite {column}")
    return value


def _sample_count(row: Mapping[str, str], source: str) -> int:
    try:
        text = row["n_values"]
        value = int(text)
    except (KeyError, TypeError, ValueError) as exc:
        raise GnnArtifactError(f"{source} contains invalid n_values") from exc
    if value <= 0:
        raise GnnArtifactError(f"{source} n_values must be positive")
    return value


def _method_token(value: str | None) -> str:
    return "".join(character for character in str(value or "").upper() if character.isalnum())


def _is_gnn_lstm_method(value: str | None) -> bool:
    return _method_token(value) in {"GNNLSTM", "LSTMGNN"}


def _benchmark_metrics(
    fields: Iterable[str], rows: Sequence[Mapping[str, str]]
) -> dict[str, Any]:
    required_fields = {"method", "split", "station", "MAE_m", "RMSE_m", "R2", "n_values"}
    missing_fields = sorted(required_fields - set(fields))
    if missing_fields:
        raise GnnArtifactError(
            "test_metrics.csv is missing columns: " + ", ".join(missing_fields)
        )

    selected = [
        row
        for row in rows
        if _is_gnn_lstm_method(row.get("method")) and row.get("split", "").casefold() == "test"
    ]
    output: dict[str, Any] = {"overall": None, "by_station": {}}
    seen: set[str] = set()
    for row in selected:
        station = str(row.get("station") or "")
        if station not in {"ALL", *STATION_CODES}:
            continue
        if station in seen:
            raise GnnArtifactError(f"test_metrics.csv repeats GNN-LSTM row for {station}")
        seen.add(station)
        metric: dict[str, Any] = {
            "mae_m": _float_metric(row, "MAE_m", "test_metrics.csv"),
            "rmse_m": _float_metric(row, "RMSE_m", "test_metrics.csv"),
            "r2": _float_metric(row, "R2", "test_metrics.csv"),
            "sample_values": _sample_count(row, "test_metrics.csv"),
        }
        if metric["mae_m"] < 0 or metric["rmse_m"] < 0:
            raise GnnArtifactError("test_metrics.csv contains a negative error metric")
        for csv_name, normalized_name in (("NSE", "nse"), ("KGE", "kge")):
            if csv_name in fields and str(row.get(csv_name) or "").strip():
                metric[normalized_name] = _float_metric(row, csv_name, "test_metrics.csv")
        if station == "ALL":
            output["overall"] = metric
        else:
            output["by_station"][station] = metric

    if output["overall"] is None or set(output["by_station"]) != set(STATION_CODES):
        raise GnnArtifactError(
            "test_metrics.csv requires test GNN-LSTM rows for ALL and all five stations"
        )
    return output


def _horizon_metrics(
    fields: Iterable[str], rows: Sequence[Mapping[str, str]]
) -> dict[str, dict[str, float]]:
    required_fields = {"method", "horizon_hours", "station", "RMSE_m"}
    missing_fields = sorted(required_fields - set(fields))
    if missing_fields:
        raise GnnArtifactError(
            "horizon_metrics.csv is missing columns: " + ", ".join(missing_fields)
        )

    output: dict[str, dict[str, float]] = {
        str(hour): {} for hour in _REQUIRED_HORIZONS_HOURS
    }
    seen: set[tuple[int, str]] = set()
    for row in rows:
        if not _is_gnn_lstm_method(row.get("method")):
            continue
        station = str(row.get("station") or "")
        if station not in STATION_CODES:
            continue
        try:
            hour_value = float(row["horizon_hours"])
        except (KeyError, TypeError, ValueError) as exc:
            raise GnnArtifactError(
                "horizon_metrics.csv contains invalid horizon_hours"
            ) from exc
        matching_hour = next(
            (hour for hour in _REQUIRED_HORIZONS_HOURS if math.isclose(hour_value, hour)),
            None,
        )
        if matching_hour is None:
            continue
        key = (matching_hour, station)
        if key in seen:
            raise GnnArtifactError(
                f"horizon_metrics.csv repeats {matching_hour}h/{station}"
            )
        seen.add(key)
        rmse = _float_metric(row, "RMSE_m", "horizon_metrics.csv")
        if rmse < 0:
            raise GnnArtifactError("horizon_metrics.csv contains negative RMSE")
        output[str(matching_hour)][station] = rmse

    if any(set(station_values) != set(STATION_CODES) for station_values in output.values()):
        raise GnnArtifactError(
            "horizon_metrics.csv requires 1, 6, 12 and 24 hour RMSE for all five stations"
        )
    return output


def inspect_gnn_artifact(source: bytes | Path) -> dict[str, Any]:
    """Strictly validate a five-station Torch GNN-LSTM training bundle.

    The returned object is a normalized manifest suitable for model registration.
    Validation does not claim that a runtime adapter is installed; it proves that
    the package is safe, internally consistent, reproducible, and matches the
    ``torch_gnn_lstm_v1`` artifact contract.
    """

    try:
        artifact_bytes = source if isinstance(source, bytes) else source.read_bytes()
    except OSError as exc:
        raise GnnArtifactError("Unable to read GNN model artifact") from exc

    try:
        with zipfile.ZipFile(io.BytesIO(artifact_bytes)) as archive:
            regular_files = _validate_archive_safety(archive)
            missing = sorted(_REQUIRED_MEMBERS - regular_files)
            if missing:
                raise GnnArtifactError(
                    "GNN model package is missing required files: " + ", ".join(missing)
                )
            checksums = _validate_checksums(archive, regular_files)

            manifest = _read_json(archive, "manifest.json")
            architecture = _read_json(archive, "architecture.json")
            feature_schema_json = _read_json(archive, "feature_schema.json")
            station_mapping = _read_json(archive, "station_mapping.json")
            dataset_metadata = _read_json(archive, "dataset_metadata.json")
            target_scaler_json = _read_json(archive, "scalers/target_scaler.json")

            features = _validate_feature_schema(feature_schema_json)
            _validate_manifest(manifest, len(features["dynamic"]))
            _validate_station_mapping(station_mapping)
            _validate_dataset_metadata(dataset_metadata, features)
            target_scaler = _validate_target_scaler(target_scaler_json)

            declared_shapes = _validate_architecture(
                architecture, features["dynamic"]
            )
            weight_shapes = _inspect_weights(archive, declared_shapes)

            edge_index = _load_npy(
                archive,
                "graph/edge_index.npy",
                dtype=np.dtype(np.int64),
                shape=(2, EDGE_COUNT),
            )
            edge_attr = _load_npy(
                archive,
                "graph/edge_attr.npy",
                dtype=np.dtype(np.float32),
                shape=(EDGE_COUNT, len(features["edge"])),
            )
            node_features = _load_npy(
                archive,
                "graph/node_features.npy",
                dtype=np.dtype(np.float32),
                shape=(NODE_COUNT, len(features["static"])),
            )
            _validate_graph(edge_index, edge_attr, node_features, features)

            test_fields, test_rows = _read_csv(archive, "test_metrics.csv")
            horizon_fields, horizon_rows = _read_csv(archive, "horizon_metrics.csv")
            benchmark = _benchmark_metrics(test_fields, test_rows)
            horizon_rmse = _horizon_metrics(horizon_fields, horizon_rows)
    except zipfile.BadZipFile as exc:
        raise GnnArtifactError("Uploaded file is not a valid ZIP archive") from exc
    except GnnArtifactError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise GnnArtifactError("GNN model artifact contains invalid data") from exc

    training = manifest.get("training")
    if not isinstance(training, dict):
        training = {}
    return {
        "engine": ENGINE_NAME,
        "kind": MODEL_KIND,
        "artifact_format": ARTIFACT_FORMAT,
        # The artifact version is authoritative for a strictly validated
        # package. Keeping it in the normalized manifest prevents a generic
        # form default from mislabelling a trained model in the registry.
        "version": manifest.get("version"),
        "dataset_version": manifest["dataset_version"],
        "input_window_steps": INPUT_STEPS,
        "forecast_horizon_steps": FORECAST_STEPS,
        "time_step_minutes": TIME_STEP_MINUTES,
        "station_order": list(STATION_CODES),
        "station_id_mapping": STATION_ID_BY_CODE,
        "node_count": NODE_COUNT,
        "edge_count": EDGE_COUNT,
        "feature_names": features,
        "simulation_only": tuple(features["dynamic"]) == CORE_DYNAMIC_FEATURES,
        "scaler": target_scaler,
        "architecture": {
            "model_class": architecture["model_class"],
            "parameter_count": sum(math.prod(shape) for shape in declared_shapes.values()),
            "weight_shapes": weight_shapes,
            "config": architecture.get("config", {}),
        },
        "graph": {
            "node_count": NODE_COUNT,
            "edge_count": EDGE_COUNT,
            "dynamic_feature_count": len(features["dynamic"]),
            "static_feature_count": len(features["static"]),
            "edge_feature_count": len(features["edge"]),
            "topology": "five_station_coarsened_river_graph_bidirectional",
        },
        "benchmark_test": benchmark,
        "horizon_rmse_m": horizon_rmse,
        "training": training,
        "integrity": {
            "archive_sha256": hashlib.sha256(artifact_bytes).hexdigest(),
            "member_sha256": checksums,
            "status": "validated",
            "runtime_adapter": "not_asserted_by_artifact_validation",
        },
    }


__all__ = [
    "ARTIFACT_FORMAT",
    "ENGINE_NAME",
    "GnnArtifactError",
    "MODEL_KIND",
    "inspect_gnn_artifact",
]
