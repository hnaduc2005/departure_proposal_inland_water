"""Prepare water and assumed route inputs for the Colab route-GNN notebook.

The source contract is the single long-format ``historical_water_level.csv``:
``timestamp, station_name, water_level``.  Rainfall, tide, meteorology,
``source`` and ``crawl_time`` are deliberately excluded.  The route profile is
an explicit research assumption and must be replaced with surveyed values
before operational use.

Run from the project root::

    python backend/scripts/prepare_notebook02_inputs.py

The output directory can be uploaded to ``02_route_gnn_colab.ipynb`` together
with the same Notebook 01 LSTM ZIP passed via ``--lstm-artifact``.  It contains
the paired LSTM data bundle, route config, route-unit table and a ZIP bundle.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

# Keep this script executable both as ``python -m ...`` and directly from the
# repository root.  Importing the application package would require the root
# to be on ``sys.path`` and is unnecessary for this data-preparation job.
PROJECT_DIR = Path(__file__).resolve().parents[2]


STATIONS = [
    {"id": "tc", "code": "TAN_CHAU", "raw_names": ("TanChau", "Tan Chau", "TAN_CHAU")},
    {"id": "cd", "code": "CHAU_DOC", "raw_names": ("ChauDoc", "Chau Doc", "CHAU_DOC")},
    {"id": "vn", "code": "VAM_NAO", "raw_names": ("VamNao", "Vam Nao", "VAM_NAO")},
    {"id": "mt", "code": "MY_THUAN", "raw_names": ("MyThuan", "My Thuan", "MY_THUAN")},
    {"id": "ct", "code": "CAN_THO", "raw_names": ("CanTho", "Can Tho", "CAN_THO")},
]
INPUT_STEPS = 288
FORECAST_STEPS = 96
INTERVAL_MINUTES = 15
MAX_INTERPOLATION_STEPS = 4
MIN_INPUT_OBSERVED = 0.95
MIN_TARGET_OBSERVED = 0.98
LEVEL_MIN_M = -20.0
LEVEL_MAX_M = 30.0

# A reproducible five-anchor research corridor. These values are assumptions,
# not surveyed bathymetry or a navigation notice.
ASSUMPTION_NOTE = (
    "Chainage, depth and width are configured assumptions for model training. "
    "Replace with a surveyed polyline/cross-section before operational use."
)
ASSUMED_ROUTE = {
    "schema_version": "route-profile-v2",
    "name": "Tuyen nghien cuu gia dinh 5 tram",
    "sampling_step_m": 1000.0,
    "reference_level_m": 0.0,
    "default_depth_m": 6.0,
    "default_width_m": 500.0,
    "default_bottom_slope_m_per_km": 0.0,
    "flow_direction": "downstream",
    "manning_n": 0.030,
    "uncertainty_m": 0.50,
    "vessel_draft_m": 2.50,
    "vessel_speed_kmh": 15.0,
    "under_keel_clearance_m": 0.30,
    "seed": 20260916,
    "data_version": "water-level-only-v1",
    "waypoints": [
        {"waypoint_id": "wp-tc", "chainage_m": 0.0, "latitude": 10.800620, "longitude": 105.248016, "station_id": "tc", "depth_m": 6.2, "width_m": 520.0, "parameter_source": "assumed", "uncertainty_m": 0.5},
        {"waypoint_id": "wp-cd", "chainage_m": 18000.0, "latitude": 10.705280, "longitude": 105.133507, "station_id": "cd", "depth_m": 6.0, "width_m": 500.0, "parameter_source": "assumed", "uncertainty_m": 0.5},
        {"waypoint_id": "wp-vn", "chainage_m": 38000.0, "latitude": 10.578650, "longitude": 105.363373, "station_id": "vn", "depth_m": 5.8, "width_m": 610.0, "parameter_source": "assumed", "uncertainty_m": 0.5},
        {"waypoint_id": "wp-mt", "chainage_m": 105000.0, "latitude": 10.275320, "longitude": 105.926323, "station_id": "mt", "depth_m": 5.6, "width_m": 560.0, "parameter_source": "assumed", "uncertainty_m": 0.5},
        {"waypoint_id": "wp-ct", "chainage_m": 118000.0, "latitude": 10.052889, "longitude": 105.787139, "station_id": "ct", "depth_m": 5.9, "width_m": 540.0, "parameter_source": "assumed", "uncertainty_m": 0.5},
    ],
}


def normalize(value: object) -> str:
    return str(value).strip().casefold().replace(" ", "").replace("_", "").replace("-", "")


def json_default(value: object) -> object:
    if isinstance(value, (np.integer, np.floating)):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_lstm_scaler(artifact: Path) -> tuple[np.ndarray, np.ndarray, dict]:
    """Read the exact LSTM normalization contract without loading TensorFlow."""
    try:
        with zipfile.ZipFile(artifact) as archive:
            scaler = json.loads(archive.read("scaler.json"))
    except (OSError, KeyError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        raise ValueError(f"Cannot read scaler.json from LSTM artifact: {artifact}") from exc
    expected_order = [station["code"] for station in STATIONS]
    if scaler.get("station_order") != expected_order:
        raise ValueError("LSTM artifact station order does not match the five-station contract")
    try:
        means = np.asarray([scaler["mean"][code] for code in expected_order], dtype=np.float32)
        scales = np.asarray([scaler["scale"][code] for code in expected_order], dtype=np.float32)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("LSTM artifact scaler.json has invalid mean/scale values") from exc
    if not np.isfinite(means).all() or not np.isfinite(scales).all() or np.any(scales <= 0):
        raise ValueError("LSTM artifact scaler.json contains invalid normalization values")
    return means, scales, {"path": str(artifact), "sha256": sha256(artifact)}


def prepare_water(
    source: Path, output: Path, lstm_artifact: Path | None = None
) -> tuple[Path, pd.DataFrame, dict]:
    raw = pd.read_csv(source, encoding="utf-8-sig", usecols=["timestamp", "station_name", "water_level"], low_memory=False)
    aliases = {normalize(alias): station["code"] for station in STATIONS for alias in station["raw_names"]}
    raw["station_code"] = raw["station_name"].map(lambda value: aliases.get(normalize(value)))
    unknown_station_rows = int(raw["station_code"].isna().sum())
    raw = raw[raw["station_code"].notna()].copy()
    raw["timestamp"] = pd.to_datetime(raw["timestamp"], errors="coerce", utc=True)
    raw["water_level"] = pd.to_numeric(raw["water_level"], errors="coerce")
    raw = raw.dropna(subset=["timestamp"])
    raw = raw.groupby(["station_code", "timestamp"], as_index=False)["water_level"].mean()

    station_series: dict[str, tuple[pd.Series, pd.Series]] = {}
    quality_rows: list[dict] = []
    for station in STATIONS:
        code = station["code"]
        frame = raw[raw["station_code"] == code].copy()
        if frame.empty:
            raise ValueError(f"No rows for station {code} in {source}")
        finite = frame["water_level"].notna() & frame["water_level"].between(LEVEL_MIN_M, LEVEL_MAX_M)
        rejected = int((~finite).sum())
        frame.loc[~finite, "water_level"] = np.nan
        grid = pd.date_range(
            frame["timestamp"].min().floor("15min"),
            frame["timestamp"].max().ceil("15min"),
            freq="15min",
            tz="UTC",
        )
        series = frame.set_index("timestamp")["water_level"].reindex(grid)
        observed = series.notna()
        filled = series.interpolate(limit=MAX_INTERPOLATION_STEPS, limit_area="inside")
        station_series[code] = (series.rename(code), observed.rename(f"{code}_observed"))
        quality_rows.append({
            "station_code": code,
            "raw_rows": int(len(frame)),
            "rejected_rows": rejected,
            "grid_rows": int(len(grid)),
            "observed_rows": int(observed.sum()),
            "completeness_pct": round(float(observed.mean() * 100), 3),
            "remaining_missing_after_short_gap_fill": int(filled.isna().sum()),
            "period_start_utc": grid[0].isoformat(),
            "period_end_utc": grid[-1].isoformat(),
        })

    start = max(series.index.min() for series, _ in station_series.values())
    end = min(series.index.max() for series, _ in station_series.values())
    timeline = pd.date_range(start.ceil("15min"), end.floor("15min"), freq="15min", tz="UTC")
    levels = np.column_stack([station_series[s["code"]][0].reindex(timeline).to_numpy() for s in STATIONS]).astype(np.float32)
    observed = np.column_stack([station_series[s["code"]][1].reindex(timeline).fillna(False).to_numpy() for s in STATIONS]).astype(bool)
    filled_levels = levels.copy()
    for index in range(len(STATIONS)):
        filled_levels[:, index] = pd.Series(filled_levels[:, index]).interpolate(
            limit=MAX_INTERPOLATION_STEPS, limit_area="inside"
        ).to_numpy()

    train_end = int(len(timeline) * 0.70)
    validation_end = int(len(timeline) * 0.85)
    computed_means = np.array([
        np.nanmean(levels[:train_end, i][observed[:train_end, i]]) for i in range(5)
    ], dtype=np.float32)
    computed_scales = np.array([
        max(float(np.nanstd(levels[:train_end, i][observed[:train_end, i]])), 1.0) for i in range(5)
    ], dtype=np.float32)
    if lstm_artifact is not None:
        means, scales, scaler_source = read_lstm_scaler(lstm_artifact)
    else:
        means, scales = computed_means, computed_scales
        scaler_source = {"path": None, "sha256": None, "mode": "computed_from_train_split"}
    bundle = output / "lstm_data_bundle.npz"
    np.savez_compressed(
        bundle,
        levels=filled_levels,
        observed=observed,
        timestamps_utc_ns=timeline.to_numpy(dtype="datetime64[ns]").astype(np.int64),
        means=means,
        scales=scales,
        train_end=np.int64(train_end),
        validation_end=np.int64(validation_end),
    )
    quality_rows.append({
        "station_code": "UNKNOWN",
        "unknown_station_rows": unknown_station_rows,
        "source_file": source.name,
    })
    quality = pd.DataFrame(quality_rows)
    quality.to_csv(output / "quality_report.csv", index=False)
    metadata = {
        "source_file": str(source),
        "source_sha256": sha256(source),
        "source_columns_used": ["timestamp", "station_name", "water_level"],
        "ignored_columns": ["source", "crawl_time"],
        "timestamp_interpretation": "naive values localized as UTC to match processed backend timelines",
        "station_order": [station["code"] for station in STATIONS],
        "timeline_start_utc": timeline[0].isoformat(),
        "timeline_end_utc": timeline[-1].isoformat(),
        "row_count": int(len(timeline)),
        "levels_shape": list(levels.shape),
        "train_end": train_end,
        "validation_end": validation_end,
        "input_steps": INPUT_STEPS,
        "forecast_steps": FORECAST_STEPS,
        "interval_minutes": INTERVAL_MINUTES,
        "minimum_input_observed_fraction": MIN_INPUT_OBSERVED,
        "minimum_target_observed_fraction": MIN_TARGET_OBSERVED,
        "scaler_source": scaler_source,
        "computed_train_means": computed_means.tolist(),
        "computed_train_scales": computed_scales.tolist(),
    }
    (output / "water_bundle_metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2, default=json_default), encoding="utf-8"
    )
    return bundle, quality, metadata


def prepare_route(output: Path) -> tuple[Path, Path, dict]:
    config = json.loads(json.dumps(ASSUMED_ROUTE))
    waypoints = sorted(config["waypoints"], key=lambda item: float(item["chainage_m"]))
    step_m = float(config["sampling_step_m"])
    total = float(waypoints[-1]["chainage_m"])
    chainage = np.arange(0.0, total + step_m * 0.5, step_m, dtype=np.float32)
    if chainage[-1] < total:
        chainage = np.r_[chainage, np.float32(total)]

    def interp(key: str) -> np.ndarray:
        x = np.array([float(item["chainage_m"]) for item in waypoints])
        y = np.array([float(item[key]) for item in waypoints])
        return np.interp(chainage, x, y).astype(np.float32)

    latitude, longitude = interp("latitude"), interp("longitude")
    depth, width = interp("depth_m"), interp("width_m")
    bottom = np.float32(config["reference_level_m"]) - depth
    slope = np.full_like(
        chainage, float(config.get("default_bottom_slope_m_per_km", 0.0)), dtype=np.float32
    )
    station_chainage = {
        next(station["code"] for station in STATIONS if station["id"] == item["station_id"]): float(item["chainage_m"])
        for item in waypoints
        if item.get("station_id")
    }
    anchor = np.zeros(len(chainage), dtype=np.float32)
    for value in station_chainage.values():
        anchor[int(np.argmin(np.abs(chainage - value)))] = 1.0
    units = pd.DataFrame({
        "unit_id": [f"u{index:05d}" for index in range(len(chainage))],
        "unit_index": np.arange(len(chainage), dtype=np.int64),
        "chainage_m": chainage,
        "latitude": latitude,
        "longitude": longitude,
        "depth_m": depth,
        "bottom_elevation_m": bottom,
        "width_m": width,
        "bottom_slope_m_per_km": slope,
        "bottom_slope": slope,
        "is_station_anchor": anchor.astype(bool),
        "station_anchor_id": [
            next((item["station_id"] for item in waypoints if item.get("station_id") and abs(float(item["chainage_m"]) - float(value)) < step_m * 0.01), None)
            for value in chainage
        ],
        "flow_direction": config["flow_direction"],
        "manning_n": config["manning_n"],
        "uncertainty_m": config["uncertainty_m"],
        "parameter_source": "assumed",
    })
    units_path = output / "route_units_assumed.csv"
    units.to_csv(units_path, index=False)

    edge_index = np.vstack([
        np.r_[np.arange(len(chainage) - 1), np.arange(1, len(chainage))],
        np.r_[np.arange(1, len(chainage)), np.arange(len(chainage) - 1)],
    ]).astype(np.int64)
    edge_attr = np.column_stack([
        np.full(edge_index.shape[1], step_m / 1000.0, dtype=np.float32),
        np.r_[np.ones(len(chainage) - 1), -np.ones(len(chainage) - 1)],
        np.r_[np.zeros(len(chainage) - 1), np.ones(len(chainage) - 1)],
        np.r_[bottom[:-1] - bottom[1:], bottom[1:] - bottom[:-1]],
    ]).astype(np.float32)
    static_raw = np.column_stack([
        latitude, longitude, chainage / 1000.0, depth, width, slope, anchor,
    ]).astype(np.float32)
    graph_path = output / "route_graph_assumed.npz"
    np.savez_compressed(
        graph_path,
        chainage_m=chainage,
        static_raw=static_raw,
        edge_index=edge_index,
        edge_attr_raw=edge_attr,
        station_chainage=json.dumps(station_chainage),
    )
    config_path = output / "route_config_assumed.json"
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    return config_path, units_path, {"node_count": len(chainage), "edge_count": int(edge_index.shape[1]), "step_m": step_m}


def package(output: Path, source: Path, metadata: dict, route_meta: dict) -> Path:
    manifest = {
        "schema_version": "notebook02-inputs-v1",
        "source_file": source.name,
        "source_sha256": metadata["source_sha256"],
        "water_bundle": "lstm_data_bundle.npz",
        "route_config": "route_config_assumed.json",
        "route_units": "route_units_assumed.csv",
        "route_graph": "route_graph_assumed.npz",
        "water_shape": metadata["levels_shape"],
        "route": route_meta,
        "lstm_scaler_source": metadata["scaler_source"],
        "external_sources_used": [],
        "assumption_note": ASSUMPTION_NOTE,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "README.md").write_text(
        "# Notebook 02 input bundle\n\n"
        "Bộ này chỉ lấy timestamp, station_name, water_level từ historical_water_level.csv; "
        "source và crawl_time không đi vào feature. Route profile v2 lấy mẫu 1 km, "
        "119 route units, 236 cạnh có hướng và 5 trạm neo. Mỗi unit có chainage, tọa độ, "
        "độ sâu, cao độ đáy, bề rộng, dốc, hướng dòng, Manning, độ không chắc chắn và "
        "parameter_source. Nút trung gian là pseudo-target, không phải quan trắc độc lập; "
        "thay bằng khảo sát thực địa trước khi vận hành.\n",
        encoding="utf-8",
    )
    target = output / "notebook02_inputs.zip"
    temporary = output / ".notebook02_inputs.zip.tmp"
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(output.iterdir()):
            if path.is_file() and path.name != temporary.name and path.name != target.name:
                archive.write(path, path.name)
    os.replace(temporary, target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=PROJECT_DIR / "historical_water_level.csv")
    parser.add_argument("--output", type=Path, default=PROJECT_DIR / "backend" / "data" / "notebook02_inputs")
    parser.add_argument(
        "--lstm-artifact",
        type=Path,
        default=PROJECT_DIR / "lstm_5stations_artifacts.zip",
        help="The LSTM ZIP paired with this bundle; use the output of Notebook 01.",
    )
    args = parser.parse_args()
    source = args.source.resolve()
    output = args.output.resolve()
    if not source.is_file():
        raise SystemExit(f"Source CSV not found: {source}")
    lstm_artifact = args.lstm_artifact.resolve() if args.lstm_artifact else None
    if lstm_artifact is not None and not lstm_artifact.is_file():
        raise SystemExit(
            f"LSTM artifact not found: {lstm_artifact}. Supply --lstm-artifact with the Notebook 01 ZIP."
        )
    output.mkdir(parents=True, exist_ok=True)
    bundle, quality, metadata = prepare_water(source, output, lstm_artifact)
    config_path, units_path, route_meta = prepare_route(output)
    archive = package(output, source, metadata, route_meta)
    print(json.dumps({
        "output": str(output), "bundle": str(bundle), "route_config": str(config_path),
        "route_units": str(units_path), "archive": str(archive),
        "water_shape": metadata["levels_shape"], "route": route_meta,
        "lstm_artifact": metadata["scaler_source"],
        "quality": quality.to_dict("records"),
    }, ensure_ascii=False, indent=2, default=json_default))


if __name__ == "__main__":
    main()
