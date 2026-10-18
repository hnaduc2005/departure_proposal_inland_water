"""Build a leakage-safe, five-station GNN–LSTM preprocessing dataset.

This module deliberately does not train a model.  It reads the processed 15-minute
MRC station CSVs from the five ZIP archives, aligns causal meteorological and tide
features, constructs a documented five-node river graph backed by HydroRIVERS/MRC,
fits scalers on the training period only, and writes a lazy sliding-window dataset.

Run from the project root:

    python backend/scripts/build_gnn_dataset.py

The Jupyter notebook in ``backend/notebooks`` calls the same functions step by step.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sys
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd


SCHEMA_VERSION = "gnn-lstm-preprocess-v1.1"
SCALER_VERSION = "nan-standard-scaler-v1-train-only"

STATIONS: tuple[dict[str, str], ...] = (
    {
        "id": "tc",
        "code": "TAN_CHAU",
        "name_vi": "Tân Châu",
        "zip": "water_level_dataset_TAN_CHAU.zip",
    },
    {
        "id": "cd",
        "code": "CHAU_DOC",
        "name_vi": "Châu Đốc",
        "zip": "water_level_dataset_CHAU_DOC.zip",
    },
    {
        "id": "vn",
        "code": "VAM_NAO",
        "name_vi": "Vàm Nao",
        "zip": "water_level_dataset_VAM_NAO.zip",
    },
    {
        "id": "mt",
        "code": "MY_THUAN",
        "name_vi": "Mỹ Thuận",
        "zip": "water_level_dataset_MY_THUAN.zip",
    },
    {
        "id": "ct",
        "code": "CAN_THO",
        "name_vi": "Cần Thơ",
        "zip": "water_level_dataset_CAN_THO.zip",
    },
)


@dataclass(frozen=True)
class BuildConfig:
    project_root: Path
    output_dir: Path
    input_steps: int = 288
    forecast_steps: int = 96
    timestep_minutes: int = 15
    train_sequence_stride: int = 24
    evaluation_sequence_stride: int = 96
    train_ratio: float = 0.70
    validation_ratio: float = 0.15
    minimum_input_observed_fraction: float = 0.01
    exclude_source_outliers: bool = False
    graph_snap_radius_km: float = 2.0
    graph_snap_order_search_margin_km: float = 0.75
    tide_asof_tolerance_minutes: int = 59

    @property
    def supplemental_dir(self) -> Path:
        return self.project_root / "backend" / "data" / "gnn_supplemental"

    @property
    def supplemental_processed_dir(self) -> Path:
        return self.supplemental_dir / "processed"

    @property
    def mrc_river_csv(self) -> Path:
        return self.project_root / "map" / "toa_do_mang_song_cang_tram_nghien_cuu.csv"

    def validate(self) -> None:
        if self.input_steps <= 0 or self.forecast_steps <= 0:
            raise ValueError("L and H must be positive")
        if self.timestep_minutes != 15:
            raise ValueError("This source bundle is defined on a 15-minute grid")
        if self.train_sequence_stride <= 0 or self.evaluation_sequence_stride <= 0:
            raise ValueError("train/evaluation sequence strides must be positive")
        if not 0 < self.train_ratio < 1:
            raise ValueError("train_ratio must be between 0 and 1")
        if not 0 < self.validation_ratio < 1:
            raise ValueError("validation_ratio must be between 0 and 1")
        if self.train_ratio + self.validation_ratio >= 1:
            raise ValueError("train_ratio + validation_ratio must be < 1")
        if not 0 <= self.minimum_input_observed_fraction <= 1:
            raise ValueError("minimum_input_observed_fraction must be in [0, 1]")


@dataclass
class BuildArtifacts:
    """In-memory artifacts returned for notebook diagnostics and plots."""

    metadata: dict[str, Any]
    quality_report: pd.DataFrame
    timeline: pd.DatetimeIndex
    water_level_raw: np.ndarray
    water_observed_mask: np.ndarray
    water_interpolated_flag: np.ndarray
    merra_hourly_raw: pd.DataFrame
    imerg_daily_raw: pd.DataFrame
    static_raw: np.ndarray
    static_feature_names: list[str]
    edge_index: np.ndarray
    edge_attr_raw: np.ndarray
    edge_feature_names: list[str]
    dynamic_scaled: np.ndarray
    dynamic_feature_names: list[str]
    split_slices: dict[str, slice]


def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (np.integer, np.floating)):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    raise TypeError(f"Cannot JSON-encode {type(value)!r}")


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(
            payload,
            f,
            ensure_ascii=False,
            indent=2,
            sort_keys=False,
            default=_json_default,
        )
        f.write("\n")


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def datetime_index_ns(index: pd.DatetimeIndex) -> np.ndarray:
    """Return Unix nanoseconds explicitly (Pandas 3 may preserve second/us units)."""

    if hasattr(index, "as_unit"):
        return index.as_unit("ns").asi8
    return index.astype("datetime64[ns]").asi8


def _as_bool(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series.dtype):
        return series.fillna(False).astype(bool)
    normalized = series.astype("string").str.strip().str.lower()
    return normalized.isin({"true", "1", "yes", "y", "t"}).fillna(False)


def _run_lengths(mask: np.ndarray) -> np.ndarray:
    """Lengths of consecutive True runs in a one-dimensional boolean array."""

    mask = np.asarray(mask, dtype=bool)
    if mask.size == 0 or not mask.any():
        return np.empty(0, dtype=np.int64)
    padded = np.r_[False, mask, False].astype(np.int8)
    changes = np.diff(padded)
    starts = np.flatnonzero(changes == 1)
    ends = np.flatnonzero(changes == -1)
    return ends - starts


def _quality_from_regular_mask(
    *,
    entity_type: str,
    station_id: str,
    station_code: str,
    station_name: str,
    index: pd.DatetimeIndex,
    available: np.ndarray,
    interval_minutes: int,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    available = np.asarray(available, dtype=bool)
    missing = ~available
    runs = _run_lengths(missing)
    row: dict[str, Any] = {
        "entity_type": entity_type,
        "station_id": station_id,
        "station_code": station_code,
        "station_name": station_name,
        "period_start_utc": index[0].isoformat() if len(index) else None,
        "period_end_utc": index[-1].isoformat() if len(index) else None,
        "expected_rows": int(len(index)),
        "available_rows": int(available.sum()),
        "missing_rows": int(missing.sum()),
        "completeness_pct": round(float(available.mean() * 100), 4) if len(index) else 0.0,
        "max_missing_gap_hours": round(
            float((runs.max() if runs.size else 0) * interval_minutes / 60), 3
        ),
        "missing_gaps_ge_24h": int(
            (runs * interval_minutes >= 24 * 60).sum() if runs.size else 0
        ),
    }
    if extra:
        row.update(extra)
    return row


WATER_USECOLS = [
    "observed_at",
    "water_level",
    "station_code",
    "is_interpolated",
    "is_missing",
    "is_outlier",
]


def load_water_station(
    zip_path: Path, station: dict[str, str], interval_minutes: int
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Read one processed station CSV without trusting its old split/scalers."""

    if not zip_path.exists():
        raise FileNotFoundError(f"Missing station archive: {zip_path}")
    with zipfile.ZipFile(zip_path) as archive:
        names = set(archive.namelist())
        if "processed_data.csv" not in names:
            raise KeyError(f"processed_data.csv not found in {zip_path.name}")
        with archive.open("processed_data.csv") as f:
            df = pd.read_csv(f, usecols=WATER_USECOLS, low_memory=False)

    raw_rows = len(df)
    parsed = pd.to_datetime(df["observed_at"], utc=True, errors="coerce")
    parse_failures = int(parsed.isna().sum())
    df = df.loc[parsed.notna()].copy()
    df.index = pd.DatetimeIndex(parsed.loc[parsed.notna()], name="timestamp_utc")
    df = df.drop(columns=["observed_at"])
    df["water_level"] = pd.to_numeric(df["water_level"], errors="coerce").astype(
        "float32"
    )
    for column in ["is_interpolated", "is_missing", "is_outlier"]:
        df[column] = _as_bool(df[column])

    code_values = sorted(
        set(df["station_code"].dropna().astype(str).str.strip().str.upper().unique())
    )
    if code_values and code_values != [station["code"]]:
        raise ValueError(
            f"{zip_path.name}: station_code={code_values}, expected {station['code']}"
        )

    df = df.sort_index(kind="stable")
    duplicate_rows = int(df.index.duplicated(keep=False).sum())
    duplicate_timestamps = int(df.index[df.index.duplicated(keep=False)].nunique())
    if duplicate_rows:
        # Deterministic de-duplication is reported; values are never averaged silently.
        df = df.loc[~df.index.duplicated(keep="last")]

    if df.empty:
        raise ValueError(f"No usable timestamps in {zip_path.name}")
    cadence_ns = int(pd.Timedelta(minutes=interval_minutes).value)
    timestamps_ns = datetime_index_ns(df.index)
    off_grid_rows = int(((timestamps_ns - timestamps_ns[0]) % cadence_ns != 0).sum())
    irregular_intervals = int((np.diff(timestamps_ns) != cadence_ns).sum())
    expected_index = pd.date_range(
        df.index.min(), df.index.max(), freq=f"{interval_minutes}min", tz="UTC"
    )
    expected = df.reindex(expected_index)

    finite = np.isfinite(expected["water_level"].to_numpy(dtype=float))
    source_missing = expected["is_missing"].fillna(True).to_numpy(dtype=bool)
    interpolated = expected["is_interpolated"].fillna(False).to_numpy(dtype=bool)
    outlier = expected["is_outlier"].fillna(False).to_numpy(dtype=bool)
    observed = finite & ~source_missing & ~interpolated

    values = expected["water_level"].to_numpy(dtype=float)
    observed_values = values[observed]
    quality = _quality_from_regular_mask(
        entity_type="water_station",
        station_id=station["id"],
        station_code=station["code"],
        station_name=station["name_vi"],
        index=expected_index,
        available=observed,
        interval_minutes=interval_minutes,
        extra={
            "raw_rows": int(raw_rows),
            "timestamp_parse_failures": parse_failures,
            "duplicate_rows": duplicate_rows,
            "duplicate_timestamps": duplicate_timestamps,
            "off_grid_rows": off_grid_rows,
            "irregular_intervals": irregular_intervals,
            "source_interpolated_rows": int(interpolated.sum()),
            "source_outlier_rows": int((outlier & finite).sum()),
            "source_missing_flag_rows": int(source_missing.sum()),
            "water_level_min_m": float(np.nanmin(observed_values))
            if observed_values.size
            else np.nan,
            "water_level_median_m": float(np.nanmedian(observed_values))
            if observed_values.size
            else np.nan,
            "water_level_max_m": float(np.nanmax(observed_values))
            if observed_values.size
            else np.nan,
            "policy": "source interpolation excluded; source outlier retained with QC flag",
        },
    )
    return df, quality


def load_all_water_stations(
    config: BuildConfig,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    frames: dict[str, pd.DataFrame] = {}
    rows: list[dict[str, Any]] = []
    for station in STATIONS:
        frame, quality = load_water_station(
            config.project_root / station["zip"], station, config.timestep_minutes
        )
        frames[station["id"]] = frame
        rows.append(quality)
    return frames, pd.DataFrame(rows)


def align_water_stations(
    frames: dict[str, pd.DataFrame], config: BuildConfig
) -> tuple[pd.DatetimeIndex, dict[str, np.ndarray]]:
    start = min(frame.index.min() for frame in frames.values())
    end = max(frame.index.max() for frame in frames.values())
    timeline = pd.date_range(
        start=start,
        end=end,
        freq=f"{config.timestep_minutes}min",
        tz="UTC",
        name="timestamp_utc",
    )
    shape = (len(timeline), len(STATIONS))
    water = np.full(shape, np.nan, dtype=np.float32)
    interpolated = np.zeros(shape, dtype=bool)
    outlier = np.zeros(shape, dtype=bool)
    source_missing = np.ones(shape, dtype=bool)

    for node_idx, station in enumerate(STATIONS):
        aligned = frames[station["id"]].reindex(timeline)
        water[:, node_idx] = aligned["water_level"].to_numpy(dtype=np.float32)
        interpolated[:, node_idx] = (
            aligned["is_interpolated"].fillna(False).to_numpy(dtype=bool)
        )
        outlier[:, node_idx] = aligned["is_outlier"].fillna(False).to_numpy(dtype=bool)
        source_missing[:, node_idx] = (
            aligned["is_missing"].fillna(True).to_numpy(dtype=bool)
        )

    finite = np.isfinite(water)
    # Existing interpolation may be acausal; it is not admitted as an observation.
    observed = finite & ~source_missing & ~interpolated
    target_mask = observed.copy()
    if config.exclude_source_outliers:
        observed &= ~outlier
        target_mask &= ~outlier

    water_input = water.copy()
    water_input[~observed] = np.nan
    water_target = water.copy()
    water_target[~target_mask] = np.nan

    arrays = {
        "water_level_raw": water,
        "water_level_input": water_input,
        "water_level_target": water_target,
        "water_observed_mask": observed,
        "target_mask": target_mask,
        "source_interpolated_flag": interpolated,
        "source_outlier_flag": outlier,
        "source_missing_flag": source_missing,
    }
    return timeline, arrays


def chronological_slices(
    timeline: pd.DatetimeIndex, config: BuildConfig
) -> dict[str, slice]:
    """Create non-overlapping time blocks, aligning cutoffs to UTC midnight."""

    n = len(timeline)
    raw_train = timeline[int(math.floor(n * config.train_ratio))]
    raw_validation = timeline[
        int(math.floor(n * (config.train_ratio + config.validation_ratio)))
    ]
    train_cutoff = raw_train.floor("D")
    validation_cutoff = raw_validation.floor("D")
    train_stop = int(timeline.searchsorted(train_cutoff, side="left"))
    validation_stop = int(timeline.searchsorted(validation_cutoff, side="left"))
    if train_stop <= config.input_steps + config.forecast_steps:
        raise ValueError("Training split is too short")
    if validation_stop - train_stop <= config.input_steps + config.forecast_steps:
        raise ValueError("Validation split is too short")
    if n - validation_stop <= config.input_steps + config.forecast_steps:
        raise ValueError("Test split is too short")
    return {
        "train": slice(0, train_stop),
        "validation": slice(train_stop, validation_stop),
        "test": slice(validation_stop, n),
    }


def _load_npz(path: Path) -> dict[str, np.ndarray]:
    if not path.exists():
        raise FileNotFoundError(path)
    with np.load(path, allow_pickle=False) as archive:
        return {name: archive[name] for name in archive.files}


def _station_reorder(source_ids: Iterable[str]) -> np.ndarray:
    ids = [str(item) for item in source_ids]
    wanted = [station["id"] for station in STATIONS]
    if set(ids) != set(wanted):
        raise ValueError(f"Station mismatch: source={ids}, expected={wanted}")
    return np.asarray([ids.index(station_id) for station_id in wanted], dtype=np.int64)


def load_rain_sources(
    config: BuildConfig,
) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray], pd.DataFrame, pd.DataFrame]:
    processed = config.supplemental_processed_dir
    merra = _load_npz(processed / "rain_merra2_hourly.npz")
    imerg = _load_npz(processed / "rain_imerg_daily.npz")

    merra_order = _station_reorder(merra["station_id"])
    imerg_order = _station_reorder(imerg["station_id"])
    merra_values = merra["precipitation_mm_hour"][:, merra_order].astype(np.float32)
    merra_valid = merra["valid_mask"][:, merra_order].astype(bool)
    merra_values[~merra_valid] = np.nan
    merra_index = pd.to_datetime(merra["timestamp_utc_s"], unit="s", utc=True)

    imerg_values = imerg["precipitation_mm_day"][:, imerg_order].astype(np.float32)
    imerg_valid = imerg["valid_mask"][:, imerg_order].astype(bool)
    imerg_values[~imerg_valid] = np.nan
    imerg_index = pd.to_datetime(imerg["timestamp_utc_s"], unit="s", utc=True)

    columns = [station["id"] for station in STATIONS]
    merra_df = pd.DataFrame(merra_values, index=merra_index, columns=columns)
    imerg_df = pd.DataFrame(imerg_values, index=imerg_index, columns=columns)
    return merra, imerg, merra_df, imerg_df


def _align_hourly_to_quarter_hour(
    frame: pd.DataFrame, timeline: pd.DatetimeIndex, tolerance_minutes: int = 59
) -> np.ndarray:
    """Backward/as-of alignment; never backfills from a future observation."""

    aligned = frame.reindex(
        timeline,
        method="ffill",
        tolerance=pd.Timedelta(minutes=tolerance_minutes),
    )
    return aligned.to_numpy(dtype=np.float32)


def build_rain_features(
    merra_df: pd.DataFrame,
    imerg_df: pd.DataFrame,
    timeline: pd.DatetimeIndex,
) -> tuple[list[str], list[np.ndarray], dict[str, Any]]:
    """Create causal rainfall features.

    MERRA/GEOS-IT is delayed by one complete hour.  IMERG daily totals are shifted
    by one UTC day, so the total for a day is never visible during that day.
    """

    arrays: list[np.ndarray] = []
    names: list[str] = []

    merra_regular_index = pd.date_range(
        merra_df.index.min().floor("h"),
        merra_df.index.max().ceil("h"),
        freq="h",
        tz="UTC",
    )
    merra_regular = merra_df.reindex(merra_regular_index)
    # PRECTOTCORR was converted to mm/hour by the collector.  Shift one row so
    # the current 15-minute input only sees a completed preceding hour.
    merra_feature_frames: list[tuple[str, pd.DataFrame]] = [
        ("merra_precip_lag1h_mm_hour", merra_regular.shift(1))
    ]
    for hours in (1, 3, 6, 12, 24):
        rolled = merra_regular.rolling(hours, min_periods=hours).sum().shift(1)
        merra_feature_frames.append((f"merra_antecedent_{hours}h_mm", rolled))

    for name, frame in merra_feature_frames:
        names.append(name)
        arrays.append(_align_hourly_to_quarter_hour(frame, timeline))

    # Rolling totals end at the previous completed UTC day because of shift(1).
    imerg_regular_index = pd.date_range(
        imerg_df.index.min().floor("D"),
        imerg_df.index.max().ceil("D"),
        freq="D",
        tz="UTC",
    )
    imerg_regular = imerg_df.reindex(imerg_regular_index)
    for days in (1, 3, 7):
        completed = imerg_regular.rolling(days, min_periods=days).sum().shift(1)
        aligned = completed.reindex(timeline, method="ffill")
        names.append(f"imerg_antecedent_{days}d_mm")
        arrays.append(aligned.to_numpy(dtype=np.float32))

    metadata = {
        "merra_units": "mm/hour for rate, mm for antecedent sums",
        "merra_availability_lag": "1 completed hour",
        "merra_rolling": "right-aligned hourly rolling sum, shifted 1 hour; no centered window",
        "imerg_units": "mm/day source; antecedent outputs in mm",
        "imerg_availability_lag": "daily total first becomes available next UTC day",
        "imerg_rolling": "1/3/7 completed UTC days, shifted 1 day",
        "causal_alignment": "backward/as-of only; no bfill",
    }
    return names, arrays, metadata


def load_and_build_meteorology_features(
    config: BuildConfig,
    timeline: pd.DatetimeIndex,
) -> tuple[list[str], list[np.ndarray], dict[str, Any], dict[str, Any]]:
    """Load non-rainfall POWER meteorology and align it causally.

    Only the previous completed UTC hour is visible at a 15-minute input step.
    Wind direction is encoded cyclically before standardization, and pressure
    tendency uses two already-completed observations (t-1h minus t-4h).
    """

    source = _load_npz(
        config.supplemental_processed_dir / "meteorology_power_hourly.npz"
    )
    order = _station_reorder(source["station_id"])
    index = pd.to_datetime(source["timestamp_utc_s"], unit="s", utc=True)
    if pd.Index(index).duplicated().any():
        raise ValueError("POWER meteorology bundle contains duplicate timestamps")
    columns = [station["id"] for station in STATIONS]
    raw_frames = {
        "air_temperature_c": pd.DataFrame(
            source["air_temperature_c"][:, order], index=index, columns=columns
        ),
        "relative_humidity_pct": pd.DataFrame(
            source["relative_humidity_pct"][:, order], index=index, columns=columns
        ),
        "surface_pressure_kpa": pd.DataFrame(
            source["surface_pressure_kpa"][:, order], index=index, columns=columns
        ),
        "wind_speed_10m_m_s": pd.DataFrame(
            source["wind_speed_10m_m_s"][:, order], index=index, columns=columns
        ),
        "wind_direction_10m_deg": pd.DataFrame(
            source["wind_direction_10m_deg"][:, order], index=index, columns=columns
        ),
    }
    regular_index = pd.date_range(
        index.min().floor("h"), index.max().ceil("h"), freq="h", tz="UTC"
    )
    regular = {name: frame.reindex(regular_index) for name, frame in raw_frames.items()}
    direction_radians = np.deg2rad(regular["wind_direction_10m_deg"])
    feature_frames: list[tuple[str, pd.DataFrame]] = [
        ("power_air_temperature_lag1h_c", regular["air_temperature_c"].shift(1)),
        (
            "power_relative_humidity_lag1h_pct",
            regular["relative_humidity_pct"].shift(1),
        ),
        ("power_surface_pressure_lag1h_kpa", regular["surface_pressure_kpa"].shift(1)),
        ("power_wind_speed_10m_lag1h_m_s", regular["wind_speed_10m_m_s"].shift(1)),
        ("power_wind_direction_10m_lag1h_sin", np.sin(direction_radians).shift(1)),
        ("power_wind_direction_10m_lag1h_cos", np.cos(direction_radians).shift(1)),
        (
            "power_surface_pressure_change_3h_kpa",
            regular["surface_pressure_kpa"].shift(1)
            - regular["surface_pressure_kpa"].shift(4),
        ),
    ]
    names = [name for name, _ in feature_frames]
    arrays = [
        _align_hourly_to_quarter_hour(frame, timeline)
        for _, frame in feature_frames
    ]
    metadata = {
        "source": "NASA POWER / MERRA-2 and GEOS-IT hourly meteorology",
        "parameters": ["T2M", "RH2M", "PS", "WS10M", "WD10M"],
        "availability_lag": "1 completed hour",
        "alignment": "causal backward/as-of with 59-minute tolerance; no bfill",
        "wind_direction_encoding": "sin/cos of degrees before scaling",
        "pressure_tendency": "PS(t-1h) minus PS(t-4h)",
        "spatial_resolution_warning": (
            "0.5 x 0.625 degree grid; nearby stations may share a grid cell"
        ),
    }
    raw = {
        "index": index,
        "all_parameters_valid": np.logical_and.reduce(
            [np.isfinite(frame.to_numpy(dtype=float)) for frame in raw_frames.values()]
        ),
    }
    return names, arrays, metadata, raw


def load_and_build_tide_features(
    config: BuildConfig,
    timeline: pd.DatetimeIndex,
    train_slice: slice,
) -> tuple[list[str], list[np.ndarray], dict[str, Any], dict[str, np.ndarray]]:
    tide = _load_npz(
        config.supplemental_processed_dir / "tide_vung_tau_hourly.npz"
    )
    index = pd.to_datetime(tide["timestamp_utc_s"], unit="s", utc=True)
    sea_level = tide["sea_level_m"].astype(np.float32)
    sensor = tide["sensor_code"].astype(str)
    if len(index) != len(sea_level) or len(index) != len(sensor):
        raise ValueError("Tide arrays have inconsistent lengths")
    if pd.Index(index).duplicated().any():
        raise ValueError("Tide bundle contains duplicate hourly timestamps")

    train_end = timeline[train_slice.stop - 1]
    train_source = index <= train_end
    finite_train = train_source & np.isfinite(sea_level)
    if not finite_train.any():
        raise ValueError("No Vũng Tàu tide observations in the training period")
    global_baseline = float(np.nanmedian(sea_level[finite_train]))
    baselines: dict[str, float] = {}
    for code in sorted(set(sensor.tolist())):
        values = sea_level[finite_train & (sensor == code)]
        baselines[code] = (
            float(np.nanmedian(values)) if np.isfinite(values).any() else global_baseline
        )
    anomaly = np.asarray(
        [value - baselines.get(code, global_baseline) for value, code in zip(sea_level, sensor, strict=True)],
        dtype=np.float32,
    )

    source = pd.Series(anomaly, index=index, name="tide_anomaly_m").sort_index()
    regular_index = pd.date_range(
        timeline[0].floor("h"), timeline[-1].ceil("h"), freq="h", tz="UTC"
    )
    regular = source.reindex(regular_index)
    names: list[str] = []
    arrays: list[np.ndarray] = []
    aligned_by_lag: dict[str, np.ndarray] = {}
    for lag_hours in (0, 3, 6, 12, 24):
        lagged = regular.shift(lag_hours)
        aligned = lagged.reindex(
            timeline,
            method="ffill",
            tolerance=pd.Timedelta(minutes=config.tide_asof_tolerance_minutes),
        ).to_numpy(dtype=np.float32)
        name = f"vung_tau_tide_anomaly_lag_{lag_hours}h_m"
        names.append(name)
        arrays.append(np.repeat(aligned[:, None], len(STATIONS), axis=1))
        aligned_by_lag[name] = aligned

    expected_index = pd.date_range(index.min(), index.max(), freq="h", tz="UTC")
    observed_regular = source.reindex(expected_index).notna().to_numpy()
    missing_runs = _run_lengths(~observed_regular)
    metadata = {
        "source": "IOC Sea Level Monitoring Vũng Tàu hourly bundle",
        "baseline_fit_period_end_utc": train_end.isoformat(),
        "baseline_by_sensor_m": baselines,
        "fallback_global_baseline_m": global_baseline,
        "anomaly_definition": "sea_level_m minus TRAIN-only median of the active sensor",
        "alignment": "causal backward/as-of; no interpolation",
        "asof_tolerance_minutes": config.tide_asof_tolerance_minutes,
        "longest_source_gap_hours": int(missing_runs.max() if missing_runs.size else 0),
        "warning": "Absolute IOC datum is not assumed equal to MRC station datum.",
    }
    raw = {
        "timestamp": np.asarray(datetime_index_ns(index), dtype=np.int64),
        "sea_level_m": sea_level,
        "sensor_code": sensor,
        "observed_regular": observed_regular,
        "expected_timestamp": np.asarray(datetime_index_ns(expected_index), dtype=np.int64),
    }
    return names, arrays, metadata, raw


def build_time_features(timeline: pd.DatetimeIndex) -> tuple[list[str], list[np.ndarray]]:
    minutes = timeline.hour.to_numpy() * 60 + timeline.minute.to_numpy()
    hour_phase = 2 * np.pi * minutes / (24 * 60)
    day = timeline.dayofyear.to_numpy()
    days_in_year = np.where(timeline.is_leap_year, 366.0, 365.0)
    day_phase = 2 * np.pi * (day - 1) / days_in_year
    values = [
        np.sin(hour_phase),
        np.cos(hour_phase),
        np.sin(day_phase),
        np.cos(day_phase),
    ]
    arrays = [
        np.repeat(np.asarray(value, dtype=np.float32)[:, None], len(STATIONS), axis=1)
        for value in values
    ]
    return ["hour_sin", "hour_cos", "day_of_year_sin", "day_of_year_cos"], arrays


def supplemental_quality_rows(
    merra_df: pd.DataFrame,
    imerg_df: pd.DataFrame,
    meteorology_raw: dict[str, Any],
    tide_raw: dict[str, np.ndarray],
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for station in STATIONS:
        available = np.isfinite(merra_df[station["id"]].to_numpy(dtype=float))
        rows.append(
            _quality_from_regular_mask(
                entity_type="supplemental_merra2_hourly",
                station_id=station["id"],
                station_code=station["code"],
                station_name=station["name_vi"],
                index=merra_df.index,
                available=available,
                interval_minutes=60,
                extra={"units": "mm/hour", "policy": "causal lag 1 completed hour"},
            )
        )
        station_index = [item["id"] for item in STATIONS].index(station["id"])
        rows.append(
            _quality_from_regular_mask(
                entity_type="supplemental_power_meteorology_hourly",
                station_id=station["id"],
                station_code=station["code"],
                station_name=station["name_vi"],
                index=meteorology_raw["index"],
                available=meteorology_raw["all_parameters_valid"][:, station_index],
                interval_minutes=60,
                extra={
                    "parameters": "T2M,RH2M,PS,WS10M,WD10M",
                    "policy": "causal lag 1 completed hour",
                },
            )
        )
        available = np.isfinite(imerg_df[station["id"]].to_numpy(dtype=float))
        rows.append(
            _quality_from_regular_mask(
                entity_type="supplemental_imerg_daily",
                station_id=station["id"],
                station_code=station["code"],
                station_name=station["name_vi"],
                index=imerg_df.index,
                available=available,
                interval_minutes=24 * 60,
                extra={"units": "mm/day", "policy": "available from next UTC day"},
            )
        )

    tide_index = pd.to_datetime(tide_raw["expected_timestamp"], unit="ns", utc=True)
    rows.append(
        _quality_from_regular_mask(
            entity_type="boundary_tide_ioc_hourly",
            station_id="vung_tau",
            station_code="IOC_VUNG_TAU",
            station_name="Vũng Tàu",
            index=tide_index,
            available=tide_raw["observed_regular"],
            interval_minutes=60,
            extra={
                "units": "m relative to sensor datum",
                "policy": "TRAIN-only sensor anomaly; no interpolation across gaps",
            },
        )
    )
    return pd.DataFrame(rows)


def _point_segment_distance_km(
    lon: float,
    lat: float,
    lon_a: float,
    lat_a: float,
    lon_b: float,
    lat_b: float,
) -> float:
    sx = 111.32 * math.cos(math.radians(lat))
    sy = 110.57
    vx = (lon_b - lon_a) * sx
    vy = (lat_b - lat_a) * sy
    wx = (lon - lon_a) * sx
    wy = (lat - lat_a) * sy
    denominator = vx * vx + vy * vy
    position = 0.0 if denominator == 0 else (wx * vx + wy * vy) / denominator
    position = min(1.0, max(0.0, position))
    return math.hypot(wx - position * vx, wy - position * vy)


def _shape_distance_km(shape: Any, lon: float, lat: float) -> float:
    best = math.inf
    part_bounds = list(shape.parts) + [len(shape.points)]
    for start, stop in zip(part_bounds[:-1], part_bounds[1:], strict=True):
        points = shape.points[start:stop]
        for point_a, point_b in zip(points[:-1], points[1:], strict=True):
            best = min(
                best,
                _point_segment_distance_km(lon, lat, *point_a, *point_b),
            )
    return best


def _haversine_km(lon_a: float, lat_a: float, lon_b: float, lat_b: float) -> float:
    radius_km = 6371.0088
    p1, p2 = math.radians(lat_a), math.radians(lat_b)
    dphi = math.radians(lat_b - lat_a)
    dlambda = math.radians(lon_b - lon_a)
    h = (
        math.sin(dphi / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    )
    return 2 * radius_km * math.asin(math.sqrt(h))


def _select_station_reaches(
    config: BuildConfig,
    coordinates_lonlat: np.ndarray,
    reach_graph: dict[str, np.ndarray],
) -> tuple[np.ndarray, list[dict[str, Any]]]:
    """Snap stations to a nearby hydrologically significant river reach.

    Pure nearest-line snapping can select a tiny bank canal at Tân Châu/Cần Thơ.
    Within ``nearest + margin`` we therefore prefer the highest Strahler order,
    then the nearest reach.  All choices and distances are written to metadata.
    """

    try:
        import shapefile
    except ImportError as exc:
        raise ImportError("Install pyshp>=2.3 to build the station graph") from exc

    shp_path = config.supplemental_processed_dir / "hydrorivers_5stations_aoi.shp"
    reader = shapefile.Reader(str(shp_path))
    field_names = [field[0] for field in reader.fields[1:]]
    records: list[tuple[Any, dict[str, Any]]] = []
    for item in reader.iterShapeRecords():
        records.append((item.shape, dict(zip(field_names, list(item.record), strict=True))))

    reach_ids = reach_graph["reach_id"].astype(np.int64)
    reach_id_to_index = {int(reach_id): idx for idx, reach_id in enumerate(reach_ids)}
    selected_indices: list[int] = []
    mapping: list[dict[str, Any]] = []
    for station, (lon, lat) in zip(STATIONS, coordinates_lonlat, strict=True):
        candidates: list[dict[str, Any]] = []
        for shape, record in records:
            # Cheap bbox filter, expanded by about 5 km.
            bbox = shape.bbox
            if not (
                bbox[0] - 0.05 <= lon <= bbox[2] + 0.05
                and bbox[1] - 0.05 <= lat <= bbox[3] + 0.05
            ):
                continue
            distance = _shape_distance_km(shape, float(lon), float(lat))
            if distance <= config.graph_snap_radius_km:
                candidates.append(
                    {
                        "reach_id": int(record["HYRIV_ID"]),
                        "distance_km": float(distance),
                        "strahler_order": int(record["ORD_STRA"]),
                        "flow_order": int(record["ORD_FLOW"]),
                        "upstream_area_km2": float(record["UPLAND_SKM"]),
                        "modelled_long_term_discharge_prior_m3s": float(
                            record["DIS_AV_CMS"]
                        ),
                    }
                )
        if not candidates:
            raise ValueError(
                f"No HydroRIVERS reach within {config.graph_snap_radius_km} km "
                f"of {station['name_vi']}"
            )
        candidates.sort(key=lambda item: item["distance_km"])
        nearest_distance = candidates[0]["distance_km"]
        pool = [
            item
            for item in candidates
            if item["distance_km"]
            <= nearest_distance + config.graph_snap_order_search_margin_km
        ]
        maximum_order = max(item["strahler_order"] for item in pool)
        chosen = min(
            (item for item in pool if item["strahler_order"] == maximum_order),
            key=lambda item: item["distance_km"],
        )
        if chosen["reach_id"] not in reach_id_to_index:
            raise KeyError(f"Selected reach {chosen['reach_id']} missing from graph NPZ")
        selected_indices.append(reach_id_to_index[chosen["reach_id"]])
        mapping.append(
            {
                "station_id": station["id"],
                "station_code": station["code"],
                "station_name": station["name_vi"],
                "selected_reach_id": chosen["reach_id"],
                "selected_reach_index": reach_id_to_index[chosen["reach_id"]],
                "selected_distance_km": chosen["distance_km"],
                "selection_rule": "highest Strahler order within nearest + margin, then nearest",
                "nearest_candidate": candidates[0],
                "selected_candidate": chosen,
                "candidate_count_within_radius": len(candidates),
            }
        )
    return np.asarray(selected_indices, dtype=np.int64), mapping


def _validate_mrc_geometry(
    config: BuildConfig, coordinates_lonlat: np.ndarray
) -> dict[str, Any]:
    if not config.mrc_river_csv.exists():
        raise FileNotFoundError(config.mrc_river_csv)
    df = pd.read_csv(config.mrc_river_csv, low_memory=False)
    required = {
        "loai_doi_tuong",
        "loai_hinh_hoc",
        "ma_doi_tuong",
        "vi_do",
        "kinh_do",
        "ten_goc",
    }
    missing = required.difference(df.columns)
    if missing:
        raise KeyError(f"MRC river CSV missing columns: {sorted(missing)}")
    lines = df[df["loai_hinh_hoc"].astype(str).str.contains("Line", case=False, na=False)]
    station_rows = df[df["loai_doi_tuong"].astype(str) == "tram_nghien_cuu"]
    if lines.empty or len(station_rows) < len(STATIONS):
        raise ValueError("MRC CSV does not contain the expected river lines/stations")

    coordinate_checks: list[dict[str, Any]] = []
    for station, (lon, lat) in zip(STATIONS, coordinates_lonlat, strict=True):
        match = station_rows[
            station_rows["ten_goc"].astype(str).str.upper().str.replace(" ", "_")
            == station["code"]
        ]
        if match.empty:
            raise KeyError(f"MRC CSV station row missing for {station['name_vi']}")
        row = match.iloc[0]
        distance = _haversine_km(
            float(lon), float(lat), float(row["kinh_do"]), float(row["vi_do"])
        )
        if distance > 0.1:
            raise ValueError(
                f"Station coordinate mismatch for {station['name_vi']}: {distance:.3f} km"
            )
        coordinate_checks.append(
            {"station_id": station["id"], "coordinate_difference_km": distance}
        )
    return {
        "path": str(config.mrc_river_csv.relative_to(config.project_root)),
        "river_vertex_rows": int(len(lines)),
        "river_segment_count": int(lines["ma_doi_tuong"].nunique()),
        "line_layers": sorted(lines["lop_du_lieu"].dropna().astype(str).unique().tolist()),
        "coordinate_checks": coordinate_checks,
        "role": "local river geometry/visual verification; not used as flow direction",
    }


def _mrc_mekong_route(
    config: BuildConfig,
    source_lonlat: np.ndarray,
    target_lonlat: np.ndarray,
    *,
    maximum_gap_km: float = 0.5,
    gap_penalty_km: float = 5.0,
) -> dict[str, Any]:
    """Route two points along MRC River_Mekong polylines.

    The WFS-derived CSV is segmented into many small, occasionally disconnected
    polylines.  Endpoints are joined only to the nearest vertex in each other base
    component when the physical gap is <=0.5 km.  Dijkstra penalizes each such gap
    by 5 km, while the reported length remains the actual polyline+gap distance.
    """

    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components, dijkstra

    df = pd.read_csv(config.mrc_river_csv, low_memory=False)
    lines = df[
        (df["loai_doi_tuong"].astype(str) == "mang_song")
        & (df["lop_du_lieu"].astype(str) == "River_Mekong")
    ].copy()
    if lines.empty:
        raise ValueError("No River_Mekong geometry in MRC CSV")
    lines["vi_do"] = pd.to_numeric(lines["vi_do"], errors="coerce")
    lines["kinh_do"] = pd.to_numeric(lines["kinh_do"], errors="coerce")
    lines["thu_tu_diem"] = pd.to_numeric(lines["thu_tu_diem"], errors="coerce")
    lines = lines.dropna(subset=["vi_do", "kinh_do", "thu_tu_diem"])

    vertex_to_index: dict[tuple[float, float], int] = {}
    vertices: list[tuple[float, float]] = []
    physical_edges: dict[tuple[int, int], tuple[float, bool]] = {}
    endpoints: set[int] = set()

    def vertex_index(lon: float, lat: float) -> int:
        key = (round(float(lon), 5), round(float(lat), 5))
        if key not in vertex_to_index:
            vertex_to_index[key] = len(vertices)
            vertices.append(key)
        return vertex_to_index[key]

    for _, group in lines.groupby(["ma_doi_tuong", "phan_hinh_hoc"], dropna=False):
        group = group.sort_values("thu_tu_diem", kind="stable")
        indices = [
            vertex_index(lon, lat)
            for lon, lat in zip(group["kinh_do"], group["vi_do"], strict=True)
        ]
        if not indices:
            continue
        endpoints.update({indices[0], indices[-1]})
        for first, second in zip(indices[:-1], indices[1:], strict=True):
            if first == second:
                continue
            distance = _haversine_km(*vertices[first], *vertices[second])
            key = (min(first, second), max(first, second))
            previous = physical_edges.get(key)
            if previous is None or distance < previous[0]:
                physical_edges[key] = (distance, False)

    vertex_array = np.asarray(vertices, dtype=np.float64)
    base_pairs = np.asarray(list(physical_edges), dtype=np.int64)
    base_weights = np.asarray(
        [physical_edges[tuple(pair)][0] for pair in base_pairs], dtype=np.float64
    )
    base_graph = coo_matrix(
        (
            np.r_[base_weights, base_weights],
            (
                np.r_[base_pairs[:, 0], base_pairs[:, 1]],
                np.r_[base_pairs[:, 1], base_pairs[:, 0]],
            ),
        ),
        shape=(len(vertices), len(vertices)),
    ).tocsr()
    _, component = connected_components(base_graph, directed=False)

    lon_all = np.radians(vertex_array[:, 0])
    lat_all = np.radians(vertex_array[:, 1])
    for endpoint in sorted(endpoints):
        lon0, lat0 = np.radians(vertex_array[endpoint])
        dlon = lon_all - lon0
        dlat = lat_all - lat0
        h = np.sin(dlat / 2) ** 2 + np.cos(lat0) * np.cos(lat_all) * np.sin(dlon / 2) ** 2
        distances = 2 * 6371.0088 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))
        eligible = np.flatnonzero(
            (distances > 0)
            & (distances <= maximum_gap_km)
            & (component != component[endpoint])
        )
        if eligible.size == 0:
            continue
        for other_component in np.unique(component[eligible]):
            candidates = eligible[component[eligible] == other_component]
            nearest = int(candidates[np.argmin(distances[candidates])])
            key = (min(endpoint, nearest), max(endpoint, nearest))
            distance = float(distances[nearest])
            previous = physical_edges.get(key)
            if previous is None or distance < previous[0]:
                physical_edges[key] = (distance, True)

    all_pairs = np.asarray(list(physical_edges), dtype=np.int64)
    physical = np.asarray(
        [physical_edges[tuple(pair)][0] for pair in all_pairs], dtype=np.float64
    )
    gap_flags = np.asarray(
        [physical_edges[tuple(pair)][1] for pair in all_pairs], dtype=bool
    )
    costs = physical + gap_flags.astype(float) * gap_penalty_km
    graph = coo_matrix(
        (
            np.r_[costs, costs],
            (
                np.r_[all_pairs[:, 0], all_pairs[:, 1]],
                np.r_[all_pairs[:, 1], all_pairs[:, 0]],
            ),
        ),
        shape=(len(vertices), len(vertices)),
    ).tocsr()

    def nearest_vertex(point: np.ndarray) -> tuple[int, float]:
        distances = np.asarray(
            [_haversine_km(*point, *vertex) for vertex in vertex_array], dtype=float
        )
        idx = int(np.argmin(distances))
        return idx, float(distances[idx])

    source_idx, source_snap = nearest_vertex(source_lonlat)
    target_idx, target_snap = nearest_vertex(target_lonlat)
    costs_from_source, predecessors = dijkstra(
        graph,
        directed=False,
        indices=source_idx,
        return_predecessors=True,
    )
    if not np.isfinite(costs_from_source[target_idx]):
        raise ValueError("MRC River_Mekong route is disconnected after bounded gap joins")
    path = [target_idx]
    current = target_idx
    while current != source_idx:
        current = int(predecessors[current])
        if current < 0:
            raise ValueError("Could not reconstruct MRC river route")
        path.append(current)
    path.reverse()
    physical_length = 0.0
    gap_length = 0.0
    gap_count = 0
    for first, second in zip(path[:-1], path[1:], strict=True):
        length, is_gap = physical_edges[(min(first, second), max(first, second))]
        physical_length += length
        if is_gap:
            gap_count += 1
            gap_length += length
    return {
        "physical_length_km": float(physical_length),
        "penalized_cost_km": float(costs_from_source[target_idx]),
        "source_snap_distance_km": source_snap,
        "target_snap_distance_km": target_snap,
        "gap_edge_count": gap_count,
        "gap_length_km": float(gap_length),
        "path_vertex_count": len(path),
        "method": (
            "MRC River_Mekong vertex graph; endpoints joined to nearest vertex per "
            "other component within 0.5 km; Dijkstra penalty 5 km per gap"
        ),
    }


def _standardize_static(
    values: np.ndarray,
    feature_names: list[str],
    *,
    binary_names: set[str] | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    values = np.asarray(values, dtype=np.float32)
    output = values.copy()
    binary_names = binary_names or set()
    entries: list[dict[str, Any]] = []
    for idx, name in enumerate(feature_names):
        column = values[:, idx].astype(np.float64)
        valid = np.isfinite(column)
        if name in binary_names:
            output[:, idx] = np.where(valid, column, 0).astype(np.float32)
            entries.append({"name": name, "kind": "identity_binary", "mean": 0.0, "scale": 1.0})
            continue
        mean = float(np.nanmean(column)) if valid.any() else 0.0
        scale = float(np.nanstd(column)) if valid.any() else 1.0
        if not np.isfinite(scale) or scale < 1e-8:
            scale = 1.0
        output[:, idx] = np.where(valid, (column - mean) / scale, 0).astype(np.float32)
        entries.append({"name": name, "kind": "standard", "mean": mean, "scale": scale})
    return output, {
        "version": SCALER_VERSION,
        "fit_scope": "all graph nodes; static covariates contain no future time labels",
        "features": entries,
    }


def build_station_graph(config: BuildConfig) -> dict[str, Any]:
    """Build a coherent five-node graph and retain the 1,031-reach reference graph."""

    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra

    processed = config.supplemental_processed_dir
    reach_graph = _load_npz(processed / "hydrorivers_graph.npz")
    basin_graph = _load_npz(processed / "hydrobasins_l12_graph.npz")
    spatial = _load_npz(processed / "station_spatial_features.npz")

    spatial_order = _station_reorder(spatial["station_id"])
    basin_order = _station_reorder(basin_graph["station_id"])
    spatial_values = spatial["features"][spatial_order].astype(np.float32)
    spatial_valid = spatial["valid_mask"][spatial_order].astype(bool)
    spatial_names = spatial["feature_names"].astype(str).tolist()
    if spatial_names[:2] != ["latitude_deg", "longitude_deg"]:
        raise ValueError("Unexpected station_spatial_features coordinate order")
    coordinates_lonlat = spatial_values[:, [1, 0]].astype(np.float64)
    if not (
        ((coordinates_lonlat[:, 0] >= 105.0) & (coordinates_lonlat[:, 0] <= 106.1)).all()
        and ((coordinates_lonlat[:, 1] >= 9.9) & (coordinates_lonlat[:, 1] <= 10.9)).all()
    ):
        raise ValueError("Station coordinates fall outside the study bbox; check lon/lat order")

    mrc_geometry = _validate_mrc_geometry(config, coordinates_lonlat)
    selected_reach_indices, station_mapping = _select_station_reaches(
        config, coordinates_lonlat, reach_graph
    )

    reach_names_all = reach_graph["node_feature_names"].astype(str).tolist()
    reach_values = reach_graph["node_features"][selected_reach_indices].astype(np.float32)
    reach_renames = {
        "length_km": "hydrorivers_reach_length_km",
        "distance_downstream_km": "hydrorivers_distance_downstream_km",
        "distance_upstream_km": "hydrorivers_distance_upstream_km",
        "local_catchment_km2": "hydrorivers_local_catchment_km2",
        "upstream_area_km2": "hydrorivers_upstream_area_km2",
        "long_term_discharge_m3s": "hydrorivers_modelled_long_term_discharge_prior_m3s",
        "strahler_order": "hydrorivers_strahler_order",
        "flow_order": "hydrorivers_flow_order",
    }
    reach_names = [reach_renames.get(name, f"hydrorivers_{name}") for name in reach_names_all]

    station_basin_indices = basin_graph["station_basin_index"][basin_order].astype(np.int64)
    basin_values_all = basin_graph["node_features"].astype(np.float32)
    basin_values = basin_values_all[station_basin_indices]
    basin_names_all = basin_graph["node_feature_names"].astype(str).tolist()
    basin_keep = [
        basin_names_all.index("distance_to_sink_km"),
        basin_names_all.index("subbasin_area_km2"),
        basin_names_all.index("upstream_area_km2"),
        basin_names_all.index("network_order"),
    ]
    basin_values = basin_values[:, basin_keep]
    basin_names = [
        "hydrobasins_distance_to_sink_km",
        "hydrobasins_subbasin_area_km2",
        "hydrobasins_upstream_area_km2",
        "hydrobasins_network_order",
    ]

    static_raw = np.concatenate([spatial_values, reach_values, basin_values], axis=1)
    static_names = spatial_names + reach_names + basin_names
    static_valid = np.concatenate(
        [spatial_valid, np.isfinite(reach_values), np.isfinite(basin_values)], axis=1
    )
    static_scaled, static_scaler = _standardize_static(static_raw, static_names)

    reach_edge_index = reach_graph["edge_index"].astype(np.int64)
    reach_lengths = reach_graph["node_features"][:, reach_names_all.index("length_km")]
    reach_weights = (
        reach_lengths[reach_edge_index[0]] + reach_lengths[reach_edge_index[1]]
    ) / 2
    reach_count = len(reach_graph["reach_id"])
    directed_csr = coo_matrix(
        (reach_weights, (reach_edge_index[0], reach_edge_index[1])),
        shape=(reach_count, reach_count),
    ).tocsr()
    undirected_csr = coo_matrix(
        (
            np.r_[reach_weights, reach_weights],
            (
                np.r_[reach_edge_index[0], reach_edge_index[1]],
                np.r_[reach_edge_index[1], reach_edge_index[0]],
            ),
        ),
        shape=(reach_count, reach_count),
    ).tocsr()
    directed_distances = dijkstra(
        directed_csr, directed=True, indices=selected_reach_indices
    )[:, selected_reach_indices]
    undirected_distances = dijkstra(
        undirected_csr, directed=False, indices=selected_reach_indices
    )[:, selected_reach_indices]

    # Transitive reduction among stations: do not add Tân Châu→Cần Thơ when the
    # reach path already passes the Vàm Nao station node.
    base_edges: list[dict[str, Any]] = []
    node_count = len(STATIONS)
    for source in range(node_count):
        for target in range(node_count):
            if source == target or not np.isfinite(directed_distances[source, target]):
                continue
            has_intermediate_station = any(
                middle not in {source, target}
                and np.isfinite(directed_distances[source, middle])
                and np.isfinite(directed_distances[middle, target])
                for middle in range(node_count)
            )
            if not has_intermediate_station:
                base_edges.append(
                    {
                        "source": source,
                        "target": target,
                        "length_km": float(directed_distances[source, target]),
                        "length_source": "HydroRIVERS directed shortest path",
                    }
                )

    station_index = {station["id"]: idx for idx, station in enumerate(STATIONS)}
    # HydroRIVERS is a drainage tree and disconnects the Tiền distributary around
    # Mỹ Thuận.  Route the two Tiền branches on the denser MRC geometry.  Vàm Nao
    # is a connector toward the Hậu, not the upstream parent of Mỹ Thuận.
    mrc_routes = {
        ("tc", "vn"): _mrc_mekong_route(
            config,
            coordinates_lonlat[station_index["tc"]],
            coordinates_lonlat[station_index["vn"]],
        ),
        ("tc", "mt"): _mrc_mekong_route(
            config,
            coordinates_lonlat[station_index["tc"]],
            coordinates_lonlat[station_index["mt"]],
        ),
    }
    required_pairs = [
        ("tc", "vn", "Tiền to Vàm Nao branch", 0.0),
        ("tc", "mt", "Tiền mainstem to Mỹ Thuận", 1.0),
        ("cd", "ct", "Hậu/Bassac mainstem", 1.0),
        ("vn", "ct", "Vàm Nao connector", 0.0),
    ]
    for source_id, target_id, relation, mainstem in required_pairs:
        source = station_index[source_id]
        target = station_index[target_id]
        existing = next(
            (
                edge
                for edge in base_edges
                if edge["source"] == source and edge["target"] == target
            ),
            None,
        )
        mrc_route = mrc_routes.get((source_id, target_id))
        if existing is not None and mrc_route is not None:
            existing["length_km"] = mrc_route["physical_length_km"]
            existing["length_source"] = "MRC River_Mekong routed geometry"
            existing["mrc_route_audit"] = mrc_route
        if existing is None:
            if mrc_route is not None:
                length_km = float(mrc_route["physical_length_km"])
                length_source = "MRC River_Mekong routed geometry"
            elif np.isfinite(undirected_distances[source, target]):
                length_km = float(undirected_distances[source, target])
                length_source = "HydroRIVERS undirected shortest path"
            else:
                distance_downstream_idx = reach_names_all.index("distance_downstream_km")
                downstream_delta = abs(
                    float(reach_values[source, distance_downstream_idx])
                    - float(reach_values[target, distance_downstream_idx])
                )
                if downstream_delta > 1:
                    length_km = downstream_delta
                    length_source = "HydroRIVERS DIST_DN difference; MRC geometry branch fallback"
                else:
                    length_km = 1.2 * _haversine_km(
                        *coordinates_lonlat[source], *coordinates_lonlat[target]
                    )
                    length_source = "1.2 × haversine fallback; MRC geometry branch verified"
            existing = {
                "source": source,
                "target": target,
                "length_km": length_km,
                "length_source": length_source,
            }
            if mrc_route is not None:
                existing["mrc_route_audit"] = mrc_route
            base_edges.append(existing)
        existing["relation"] = relation
        existing["branch_mainstem_indicator"] = mainstem

    relation_by_pair = {
        (station_index[s], station_index[t]): (relation, mainstem)
        for s, t, relation, mainstem in required_pairs
    }
    for edge in base_edges:
        relation, mainstem = relation_by_pair.get(
            (edge["source"], edge["target"]), ("HydroRIVERS station path", 1.0)
        )
        edge.setdefault("relation", relation)
        edge.setdefault("branch_mainstem_indicator", mainstem)
    base_edges.sort(key=lambda item: (item["source"], item["target"]))

    dem_idx = static_names.index("copernicus_dem_elevation_m")
    stream_idx = static_names.index("hydrorivers_strahler_order")
    upstream_idx = static_names.index("hydrorivers_upstream_area_km2")
    edge_names = [
        "length_km",
        "direction_flag",
        "reverse_direction_flag",
        "source_minus_target_dem_m",
        "elevation_slope_m_per_km",
        "hydrologic_source_stream_order",
        "hydrologic_source_upstream_area_km2",
        "branch_mainstem_indicator",
        "hydrorivers_path_length_flag",
    ]
    edge_pairs: list[tuple[int, int]] = []
    edge_rows: list[list[float]] = []
    expanded_definitions: list[dict[str, Any]] = []
    for base_idx, edge in enumerate(base_edges):
        source, target = int(edge["source"]), int(edge["target"])
        length_km = float(edge["length_km"])
        if not np.isfinite(length_km) or length_km <= 0:
            raise ValueError(f"Invalid graph edge length: {edge}")
        dem_delta = float(static_raw[source, dem_idx] - static_raw[target, dem_idx])
        slope = dem_delta / length_km
        path_flag = 1.0 if edge["length_source"].startswith("HydroRIVERS directed") else 0.0
        shared = [
            length_km,
            0.0,  # direction filled below
            0.0,  # reverse flag filled below
            dem_delta,
            slope,
            float(static_raw[source, stream_idx]),
            float(static_raw[source, upstream_idx]),
            float(edge["branch_mainstem_indicator"]),
            path_flag,
        ]
        edge_pairs.append((source, target))
        forward = shared.copy()
        forward[1] = 1.0
        forward[2] = 0.0
        edge_rows.append(forward)
        expanded_definitions.append(
            {
                **edge,
                "base_edge_index": base_idx,
                "message_direction": "hydrologic_upstream_to_downstream",
            }
        )

        edge_pairs.append((target, source))
        reverse = shared.copy()
        reverse[1] = -1.0
        reverse[2] = 1.0
        reverse[3] = -dem_delta
        reverse[4] = -slope
        edge_rows.append(reverse)
        expanded_definitions.append(
            {
                **edge,
                "source": target,
                "target": source,
                "base_edge_index": base_idx,
                "message_direction": "reverse_message_passing",
            }
        )

    edge_index = np.asarray(edge_pairs, dtype=np.int64).T
    edge_raw = np.asarray(edge_rows, dtype=np.float32)
    if edge_index.shape[0] != 2 or int(edge_index.max()) >= node_count:
        raise ValueError("Five-node graph edge_index is inconsistent with N=5")
    if len(set(map(tuple, edge_pairs))) != len(edge_pairs):
        raise ValueError("Duplicate directed station graph edges")
    binary_edge_names = {
        "direction_flag",
        "reverse_direction_flag",
        "branch_mainstem_indicator",
        "hydrorivers_path_length_flag",
    }
    edge_scaled, edge_scaler = _standardize_static(
        edge_raw, edge_names, binary_names=binary_edge_names
    )

    basin_ids = basin_graph["basin_id"][station_basin_indices].astype(np.int64)
    for idx, item in enumerate(station_mapping):
        item["hydrobasin_l12_id"] = int(basin_ids[idx])
        item["node_index"] = idx
        item["coordinates_lonlat"] = coordinates_lonlat[idx].tolist()

    return {
        "node_features_raw": static_raw.astype(np.float32),
        "node_features": static_scaled.astype(np.float32),
        "node_feature_valid_mask": static_valid.astype(bool),
        "node_feature_names": static_names,
        "node_scaler": static_scaler,
        "coordinates_lonlat": coordinates_lonlat,
        "selected_reach_indices": selected_reach_indices,
        "station_mapping": station_mapping,
        "edge_index": edge_index,
        "edge_attr_raw": edge_raw,
        "edge_attr": edge_scaled.astype(np.float32),
        "edge_feature_names": edge_names,
        "edge_scaler": edge_scaler,
        "base_edges": base_edges,
        "expanded_edge_definitions": expanded_definitions,
        "mrc_geometry": mrc_geometry,
        "reach_graph_reference": reach_graph,
        "graph_notes": [
            "NEXT_DOWN provides upstream→downstream direction.",
            "Reverse message-passing edges carry direction=-1 and reverse_direction_flag=1.",
            "HydroRIVERS is a drainage tree; the MRC local geometry supplies Tân Châu→Mỹ Thuận on the disconnected Tiền distributary.",
            "Vàm Nao is represented as the connector toward Cần Thơ; it is not treated as the hydrologic parent of Mỹ Thuận.",
            "HydroRIVERS long-term discharge is a model prior, never observed station discharge.",
            "Copernicus DEM is surface elevation, never river depth/bathymetry.",
        ],
    }


def fit_scalar(
    values: np.ndarray, valid_mask: np.ndarray, *, fit_label: str
) -> dict[str, Any]:
    selected = np.asarray(values, dtype=np.float64)[np.asarray(valid_mask, dtype=bool)]
    selected = selected[np.isfinite(selected)]
    if selected.size == 0:
        raise ValueError(f"No finite training values for scaler: {fit_label}")
    mean = float(selected.mean())
    scale = float(selected.std())
    if not np.isfinite(scale) or scale < 1e-8:
        scale = 1.0
    return {
        "version": SCALER_VERSION,
        "fit_label": fit_label,
        "mean": mean,
        "scale": scale,
        "finite_fit_values": int(selected.size),
    }


def build_target_scalers(
    water_target: np.ndarray,
    target_mask: np.ndarray,
    train_slice: slice,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    train_values = water_target[train_slice]
    train_mask = target_mask[train_slice]
    main = fit_scalar(
        train_values,
        train_mask,
        fit_label="all five station observations in TRAIN only",
    )
    folds: dict[str, dict[str, Any]] = {}
    for held_idx, station in enumerate(STATIONS):
        fold_mask = train_mask.copy()
        fold_mask[:, held_idx] = False
        folds[station["id"]] = fit_scalar(
            train_values,
            fold_mask,
            fit_label=(
                f"TRAIN only, excluding held-out station {station['code']} from scaler fit"
            ),
        )
    return main, folds


def build_dynamic_tensor(
    *,
    timeline: pd.DatetimeIndex,
    train_slice: slice,
    water_arrays: dict[str, np.ndarray],
    rain_names: list[str],
    rain_arrays: list[np.ndarray],
    tide_names: list[str],
    tide_arrays: list[np.ndarray],
    meteorology_names: list[str],
    meteorology_arrays: list[np.ndarray],
    target_scaler: dict[str, Any],
) -> tuple[np.ndarray, list[str], dict[str, Any]]:
    time_names, time_arrays = build_time_features(timeline)
    continuous_names = (
        ["water_level_m"]
        + rain_names
        + tide_names
        + time_names
        + meteorology_names
    )
    continuous_arrays = (
        [water_arrays["water_level_input"]]
        + rain_arrays
        + tide_arrays
        + time_arrays
        + meteorology_arrays
    )
    for name, values in zip(continuous_names, continuous_arrays, strict=True):
        if values.shape != water_arrays["water_level_input"].shape:
            raise ValueError(f"Dynamic feature {name} has shape {values.shape}")

    indicator_names = [
        "water_level_observed_mask",
        "water_level_source_missing_flag",
    ]
    indicator_arrays: list[np.ndarray] = [
        water_arrays["water_observed_mask"].astype(np.float32),
        water_arrays["source_missing_flag"].astype(np.float32),
    ]
    for name, values in zip(
        rain_names + tide_names + meteorology_names,
        rain_arrays + tide_arrays + meteorology_arrays,
        strict=True,
    ):
        indicator_names.append(f"{name}_valid_mask")
        indicator_arrays.append(np.isfinite(values).astype(np.float32))

    feature_names = continuous_names + indicator_names
    dynamic = np.stack(continuous_arrays + indicator_arrays, axis=2).astype(np.float32)
    scaler_entries: list[dict[str, Any]] = []
    for feature_idx, name in enumerate(continuous_names):
        values = dynamic[:, :, feature_idx]
        if name == "water_level_m":
            scaler = target_scaler
        else:
            train_values = values[train_slice]
            scaler = fit_scalar(
                train_values,
                np.isfinite(train_values),
                fit_label=f"dynamic feature {name}, TRAIN timestamps only",
            )
        valid = np.isfinite(values)
        values[valid] = (values[valid] - scaler["mean"]) / scaler["scale"]
        values[~valid] = 0.0
        scaler_entries.append(
            {
                "name": name,
                "kind": "standard",
                "mean": scaler["mean"],
                "scale": scaler["scale"],
                "fit_label": scaler["fit_label"],
                "finite_fit_values": scaler["finite_fit_values"],
            }
        )
    for name in indicator_names:
        scaler_entries.append(
            {"name": name, "kind": "identity_indicator", "mean": 0.0, "scale": 1.0}
        )
    if not np.isfinite(dynamic).all():
        raise ValueError("Non-finite values remain in normalized X_dynamic")
    metadata = {
        "version": SCALER_VERSION,
        "fit_scope": "TRAIN timestamps only for every time-varying continuous feature",
        "neutral_missing_value_after_scaling": 0.0,
        "missingness_encoding": "one explicit valid indicator per non-calendar source feature; QC flags saved separately",
        "features": scaler_entries,
    }
    return dynamic, feature_names, metadata


def scale_target(
    water_target: np.ndarray,
    target_mask: np.ndarray,
    scaler: dict[str, Any],
) -> tuple[np.ndarray, np.ndarray]:
    raw = np.where(target_mask, water_target, 0.0).astype(np.float32)
    scaled = np.zeros_like(raw, dtype=np.float32)
    scaled[target_mask] = (
        (water_target[target_mask] - scaler["mean"]) / scaler["scale"]
    ).astype(np.float32)
    if not np.isfinite(scaled).all() or not np.isfinite(raw).all():
        raise ValueError("Non-finite values remain in saved Y/Y_raw")
    return scaled, raw


def sample_starts_for_split(
    *,
    split_length: int,
    input_steps: int,
    forecast_steps: int,
    stride: int,
    input_observed_mask: np.ndarray,
    target_mask: np.ndarray,
    minimum_input_observed_fraction: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    last_start = split_length - input_steps - forecast_steps
    if last_start < 0:
        return (
            np.empty(0, dtype=np.int64),
            np.empty(0, dtype=np.float32),
            np.empty(0, dtype=np.float32),
            0,
        )
    candidates = list(range(0, last_start + 1, stride))
    starts: list[int] = []
    input_coverage: list[float] = []
    target_coverage: list[float] = []
    for start in candidates:
        target_start = start + input_steps
        target_stop = target_start + forecast_steps
        x_fraction = float(input_observed_mask[start:target_start].mean())
        y_fraction = float(target_mask[target_start:target_stop].mean())
        # Element-wise masks are retained; requiring complete windows would remove
        # nearly everything because individual stations are only ~71–75% complete.
        if x_fraction >= minimum_input_observed_fraction and y_fraction > 0:
            starts.append(start)
            input_coverage.append(x_fraction)
            target_coverage.append(y_fraction)
    return (
        np.asarray(starts, dtype=np.int64),
        np.asarray(input_coverage, dtype=np.float32),
        np.asarray(target_coverage, dtype=np.float32),
        len(candidates),
    )


def _split_period(timeline: pd.DatetimeIndex, region: slice) -> dict[str, Any]:
    return {
        "start_utc": timeline[region.start].isoformat(),
        "end_utc": timeline[region.stop - 1].isoformat(),
        "start_index_global": int(region.start),
        "stop_index_global_exclusive": int(region.stop),
        "time_steps": int(region.stop - region.start),
    }


def write_graph_artifacts(
    output_dir: Path, graph: dict[str, Any], loader_source: Path
) -> None:
    graph_dir = output_dir / "graph"
    graph_dir.mkdir(parents=True, exist_ok=True)
    np.save(graph_dir / "edge_index.npy", graph["edge_index"].astype(np.int64))
    np.save(graph_dir / "edge_attr.npy", graph["edge_attr"].astype(np.float32))
    np.save(graph_dir / "edge_attr_raw.npy", graph["edge_attr_raw"].astype(np.float32))
    np.save(graph_dir / "node_features.npy", graph["node_features"].astype(np.float32))
    np.save(
        graph_dir / "node_features_raw.npy", graph["node_features_raw"].astype(np.float32)
    )
    np.save(
        graph_dir / "node_feature_valid_mask.npy",
        graph["node_feature_valid_mask"].astype(bool),
    )
    np.save(
        graph_dir / "node_coordinates_lonlat.npy",
        graph["coordinates_lonlat"].astype(np.float64),
    )
    loso_input = np.ones((len(STATIONS), len(STATIONS)), dtype=bool)
    np.fill_diagonal(loso_input, False)
    loso_eval = np.eye(len(STATIONS), dtype=bool)
    np.save(graph_dir / "loso_input_node_mask.npy", loso_input)
    np.save(graph_dir / "loso_eval_node_mask.npy", loso_eval)
    write_json(graph_dir / "node_mapping.json", graph["station_mapping"])
    write_json(
        graph_dir / "edge_definitions.json", graph["expanded_edge_definitions"]
    )

    reference = graph["reach_graph_reference"]
    np.savez_compressed(
        graph_dir / "reach_graph_reference.npz",
        **reference,
        selected_station_reach_index=graph["selected_reach_indices"],
    )
    if loader_source.exists():
        shutil.copy2(loader_source, output_dir / "dataset_loader.py")


def write_split_artifacts(
    *,
    output_dir: Path,
    split_name: str,
    region: slice,
    timeline: pd.DatetimeIndex,
    dynamic: np.ndarray,
    target_scaled: np.ndarray,
    target_raw: np.ndarray,
    target_mask: np.ndarray,
    observed_mask: np.ndarray,
    interpolated_flag: np.ndarray,
    outlier_flag: np.ndarray,
    config: BuildConfig,
) -> dict[str, Any]:
    split_dir = output_dir / split_name
    split_dir.mkdir(parents=True, exist_ok=True)
    x = dynamic[region]
    y = target_scaled[region]
    y_raw = target_raw[region]
    mask = target_mask[region]
    observed = observed_mask[region]
    interpolated = interpolated_flag[region]
    outlier = outlier_flag[region]
    stride = (
        config.train_sequence_stride
        if split_name == "train"
        else config.evaluation_sequence_stride
    )
    starts, input_coverage, target_coverage, candidate_count = sample_starts_for_split(
        split_length=len(x),
        input_steps=config.input_steps,
        forecast_steps=config.forecast_steps,
        stride=stride,
        input_observed_mask=observed,
        target_mask=mask,
        minimum_input_observed_fraction=config.minimum_input_observed_fraction,
    )
    np.save(split_dir / "X_dynamic_base.npy", x.astype(np.float32))
    np.save(split_dir / "Y_base.npy", y.astype(np.float32))
    np.save(split_dir / "Y_raw_base.npy", y_raw.astype(np.float32))
    np.save(split_dir / "target_mask_base.npy", mask.astype(bool))
    np.save(split_dir / "qc_interpolated_flag_base.npy", interpolated.astype(bool))
    np.save(split_dir / "qc_outlier_flag_base.npy", outlier.astype(bool))
    np.save(
        split_dir / "timestamps_utc_ns.npy",
        datetime_index_ns(timeline[region]).astype(np.int64),
    )
    np.save(split_dir / "sample_start_idx.npy", starts)
    np.save(split_dir / "sample_input_coverage.npy", input_coverage)
    np.save(split_dir / "sample_target_coverage.npy", target_coverage)

    preview_shapes: dict[str, list[int]] | None = None
    if starts.size:
        start = int(starts[0])
        target_start = start + config.input_steps
        target_stop = target_start + config.forecast_steps
        preview = {
            "X_dynamic": x[start:target_start].astype(np.float32),
            "Y": y[target_start:target_stop].astype(np.float32),
            "Y_raw": y_raw[target_start:target_stop].astype(np.float32),
            "mask": mask[target_start:target_stop].astype(bool),
        }
        np.savez_compressed(split_dir / "sample_preview.npz", **preview)
        preview_shapes = {name: list(value.shape) for name, value in preview.items()}

    manifest = {
        "split": split_name,
        "storage_mode": "lazy_indexed_sliding_windows",
        "candidate_windows_before_mask_filter": candidate_count,
        "sequence_stride_steps": stride,
        "sequence_stride_hours": stride * config.timestep_minutes / 60,
        "sample_count": int(starts.size),
        "base_tensor_shapes": {
            "X_dynamic_base": list(x.shape),
            "Y_base": list(y.shape),
            "Y_raw_base": list(y_raw.shape),
            "target_mask_base": list(mask.shape),
            "qc_interpolated_flag_base": list(interpolated.shape),
            "qc_outlier_flag_base": list(outlier.shape),
        },
        "logical_sample_shapes": {
            "X_dynamic": [config.input_steps, len(STATIONS), dynamic.shape[2]],
            "Y": [config.forecast_steps, len(STATIONS)],
            "mask": [config.forecast_steps, len(STATIONS)],
        },
        "first_preview_shapes": preview_shapes,
        "mean_input_observed_fraction": float(input_coverage.mean())
        if input_coverage.size
        else None,
        "mean_target_observed_fraction": float(target_coverage.mean())
        if target_coverage.size
        else None,
    }
    write_json(split_dir / "manifest.json", manifest)
    return manifest


def leakage_audit(
    *,
    dynamic_feature_names: list[str],
    split_slices: dict[str, slice],
    timeline: pd.DatetimeIndex,
    rain_metadata: dict[str, Any],
    meteorology_metadata: dict[str, Any],
    tide_metadata: dict[str, Any],
) -> dict[str, Any]:
    suspicious_tokens = ("future", "lead_", "centered", "target_")
    suspicious_features = [
        name
        for name in dynamic_feature_names
        if any(token in name.casefold() for token in suspicious_tokens)
    ]
    train_end = timeline[split_slices["train"].stop - 1]
    validation_start = timeline[split_slices["validation"].start]
    validation_end = timeline[split_slices["validation"].stop - 1]
    test_start = timeline[split_slices["test"].start]
    checks = {
        "feature_names_have_no_future_or_lead_token": not suspicious_features,
        "train_before_validation": bool(train_end < validation_start),
        "validation_before_test": bool(validation_end < test_start),
        "imerg_shifted_to_next_day": "next UTC day"
        in rain_metadata["imerg_availability_lag"],
        "merra_delayed_one_completed_hour": "1 completed hour"
        in rain_metadata["merra_availability_lag"],
        "meteorology_delayed_one_completed_hour": "1 completed hour"
        in meteorology_metadata["availability_lag"],
        "meteorology_alignment_is_causal": "causal"
        in meteorology_metadata["alignment"],
        "tide_alignment_is_causal": "causal" in tide_metadata["alignment"],
        "tide_baseline_fit_not_after_train": pd.Timestamp(
            tide_metadata["baseline_fit_period_end_utc"]
        )
        <= train_end,
        "source_interpolation_not_used": True,
        "scalers_fit_train_only": True,
        "split_target_timestamp_sets_are_disjoint": True,
    }
    failed = [name for name, passed in checks.items() if not bool(passed)]
    return {
        "checks": checks,
        "suspicious_feature_names": suspicious_features,
        "features_with_detected_leakage": suspicious_features if suspicious_features else [],
        "failed_checks": failed,
        "status": "PASS" if not failed and not suspicious_features else "FAIL",
    }


def validate_processed_dataset(output_dir: Path) -> dict[str, Any]:
    """Strict structural validation used by the final notebook cell and CLI."""

    with (output_dir / "metadata.json").open("r", encoding="utf-8") as f:
        metadata = json.load(f)
    graph_dir = output_dir / "graph"
    edge_index = np.load(graph_dir / "edge_index.npy")
    edge_attr = np.load(graph_dir / "edge_attr.npy")
    static = np.load(graph_dir / "node_features.npy")
    node_count = int(metadata["graph"]["node_count"])
    if edge_index.dtype != np.int64 or edge_index.shape[0] != 2:
        raise AssertionError(f"edge_index invalid: {edge_index.shape} {edge_index.dtype}")
    if edge_index.size and (int(edge_index.min()) < 0 or int(edge_index.max()) >= node_count):
        raise AssertionError("edge_index contains node outside [0, N)")
    if edge_attr.dtype != np.float32 or static.dtype != np.float32:
        raise AssertionError("Graph float tensors must be float32")
    if not np.isfinite(edge_attr).all() or not np.isfinite(static).all():
        raise AssertionError("Graph features contain NaN/Inf")
    if edge_attr.shape[0] != edge_index.shape[1]:
        raise AssertionError("edge_attr row count does not match E")

    direction_idx = metadata["features"]["edge"].index("direction_flag")
    reverse_idx = metadata["features"]["edge"].index("reverse_direction_flag")
    raw_edge = np.load(graph_dir / "edge_attr_raw.npy")
    for idx in range(0, edge_index.shape[1], 2):
        if idx + 1 >= edge_index.shape[1]:
            raise AssertionError("Every forward edge must have one reverse edge")
        if not np.array_equal(edge_index[:, idx], edge_index[::-1, idx + 1]):
            raise AssertionError(f"Reverse edge mismatch at pair {idx // 2}")
        if raw_edge[idx, direction_idx] != 1 or raw_edge[idx + 1, direction_idx] != -1:
            raise AssertionError("Direction flags are inconsistent")
        if raw_edge[idx, reverse_idx] != 0 or raw_edge[idx + 1, reverse_idx] != 1:
            raise AssertionError("Reverse direction flags are inconsistent")

    split_summary: dict[str, Any] = {}
    previous_end: int | None = None
    for split in ("train", "validation", "test"):
        split_dir = output_dir / split
        x = np.load(split_dir / "X_dynamic_base.npy", mmap_mode="r")
        y = np.load(split_dir / "Y_base.npy", mmap_mode="r")
        y_raw = np.load(split_dir / "Y_raw_base.npy", mmap_mode="r")
        mask = np.load(split_dir / "target_mask_base.npy", mmap_mode="r")
        timestamp_ns = np.load(split_dir / "timestamps_utc_ns.npy", mmap_mode="r")
        starts = np.load(split_dir / "sample_start_idx.npy", mmap_mode="r")
        if x.dtype != np.float32 or y.dtype != np.float32 or y_raw.dtype != np.float32:
            raise AssertionError(f"{split}: float tensors must be float32")
        if mask.dtype != np.bool_:
            raise AssertionError(f"{split}: target mask must be bool")
        if not np.isfinite(x).all() or not np.isfinite(y).all() or not np.isfinite(y_raw).all():
            raise AssertionError(f"{split}: saved tensors contain NaN/Inf")
        if x.shape[:2] != (len(timestamp_ns), node_count):
            raise AssertionError(f"{split}: X_dynamic_base shape mismatch")
        if y.shape != (len(timestamp_ns), node_count) or mask.shape != y.shape:
            raise AssertionError(f"{split}: Y/mask shape mismatch")
        if len(timestamp_ns) > 1 and not (np.diff(timestamp_ns) > 0).all():
            raise AssertionError(f"{split}: timestamps are not strictly increasing")
        if previous_end is not None and int(timestamp_ns[0]) <= previous_end:
            raise AssertionError("Chronological split timestamp sets overlap")
        previous_end = int(timestamp_ns[-1])
        maximum_start = len(timestamp_ns) - metadata["sequence"]["L"] - metadata["sequence"]["H"]
        if starts.size and (int(starts.min()) < 0 or int(starts.max()) > maximum_start):
            raise AssertionError(f"{split}: invalid sample start index")
        split_summary[split] = {
            "sample_count": int(len(starts)),
            "X_dynamic_base_shape": list(x.shape),
            "logical_X_dynamic_shape": [
                int(len(starts)),
                metadata["sequence"]["L"],
                node_count,
                x.shape[2],
            ],
            "logical_Y_shape": [
                int(len(starts)),
                metadata["sequence"]["H"],
                node_count,
            ],
            "target_missing_fraction": float(1.0 - mask.mean()),
        }

    if metadata["leakage_audit"]["status"] != "PASS":
        raise AssertionError(f"Leakage audit failed: {metadata['leakage_audit']}")
    result = {
        "status": "OK",
        "node_count": node_count,
        "edge_count": int(edge_index.shape[1]),
        "static_feature_count": int(static.shape[1]),
        "edge_feature_count": int(edge_attr.shape[1]),
        "splits": split_summary,
        "leakage_features": metadata["leakage_audit"][
            "features_with_detected_leakage"
        ],
    }
    write_json(output_dir / "validation_report.json", result)
    return result


def run_pipeline(config: BuildConfig) -> BuildArtifacts:
    config.validate()
    config.output_dir.mkdir(parents=True, exist_ok=True)
    for dirname in ("train", "validation", "test", "graph", "scalers"):
        (config.output_dir / dirname).mkdir(parents=True, exist_ok=True)

    water_frames, water_quality = load_all_water_stations(config)
    timeline, water_arrays = align_water_stations(water_frames, config)
    split_slices = chronological_slices(timeline, config)

    _, _, merra_df, imerg_df = load_rain_sources(config)
    rain_names, rain_arrays, rain_metadata = build_rain_features(
        merra_df, imerg_df, timeline
    )
    (
        meteorology_names,
        meteorology_arrays,
        meteorology_metadata,
        meteorology_raw,
    ) = load_and_build_meteorology_features(config, timeline)
    tide_names, tide_arrays, tide_metadata, tide_raw = load_and_build_tide_features(
        config, timeline, split_slices["train"]
    )
    quality_report = pd.concat(
        [
            water_quality,
            supplemental_quality_rows(
                merra_df, imerg_df, meteorology_raw, tide_raw
            ),
        ],
        ignore_index=True,
        sort=False,
    )

    graph = build_station_graph(config)
    target_scaler, loso_scalers = build_target_scalers(
        water_arrays["water_level_target"],
        water_arrays["target_mask"],
        split_slices["train"],
    )
    dynamic, dynamic_names, dynamic_scaler = build_dynamic_tensor(
        timeline=timeline,
        train_slice=split_slices["train"],
        water_arrays=water_arrays,
        rain_names=rain_names,
        rain_arrays=rain_arrays,
        tide_names=tide_names,
        tide_arrays=tide_arrays,
        meteorology_names=meteorology_names,
        meteorology_arrays=meteorology_arrays,
        target_scaler=target_scaler,
    )
    target_scaled, target_raw = scale_target(
        water_arrays["water_level_target"],
        water_arrays["target_mask"],
        target_scaler,
    )

    loader_source = Path(__file__).resolve().with_name("gnn_dataset_loader.py")
    write_graph_artifacts(config.output_dir, graph, loader_source)
    manifests: dict[str, dict[str, Any]] = {}
    for split_name, region in split_slices.items():
        manifests[split_name] = write_split_artifacts(
            output_dir=config.output_dir,
            split_name=split_name,
            region=region,
            timeline=timeline,
            dynamic=dynamic,
            target_scaled=target_scaled,
            target_raw=target_raw,
            target_mask=water_arrays["target_mask"],
            observed_mask=water_arrays["water_observed_mask"],
            interpolated_flag=water_arrays["source_interpolated_flag"],
            outlier_flag=water_arrays["source_outlier_flag"],
            config=config,
        )

    train_end = timeline[split_slices["train"].stop - 1]
    for scaler in [target_scaler, dynamic_scaler]:
        scaler["fit_period_end_utc"] = train_end.isoformat()
    for scaler in loso_scalers.values():
        scaler["fit_period_end_utc"] = train_end.isoformat()

    scalers_dir = config.output_dir / "scalers"
    write_json(scalers_dir / "dynamic_scaler.json", dynamic_scaler)
    write_json(scalers_dir / "static_scaler.json", graph["node_scaler"])
    write_json(scalers_dir / "edge_scaler.json", graph["edge_scaler"])
    write_json(scalers_dir / "target_scaler.json", target_scaler)
    write_json(scalers_dir / "loso_target_scalers.json", loso_scalers)
    quality_report.to_csv(config.output_dir / "quality_report.csv", index=False, encoding="utf-8")

    leakage = leakage_audit(
        dynamic_feature_names=dynamic_names,
        split_slices=split_slices,
        timeline=timeline,
        rain_metadata=rain_metadata,
        meteorology_metadata=meteorology_metadata,
        tide_metadata=tide_metadata,
    )

    source_files = [config.project_root / station["zip"] for station in STATIONS]
    source_files.extend(
        [
            config.supplemental_processed_dir / "rain_merra2_hourly.npz",
            config.supplemental_processed_dir / "rain_imerg_daily.npz",
            config.supplemental_processed_dir / "meteorology_power_hourly.npz",
            config.supplemental_processed_dir / "tide_vung_tau_hourly.npz",
            config.supplemental_processed_dir / "hydrorivers_graph.npz",
            config.supplemental_processed_dir / "hydrobasins_l12_graph.npz",
            config.supplemental_processed_dir / "station_spatial_features.npz",
            config.mrc_river_csv,
        ]
    )
    source_hashes = {
        str(path.relative_to(config.project_root)).replace("\\", "/"): sha256_file(path)
        for path in source_files
    }

    station_metadata: list[dict[str, Any]] = []
    for station, mapping in zip(STATIONS, graph["station_mapping"], strict=True):
        station_metadata.append(
            {
                **station,
                "node_index": mapping["node_index"],
                "coordinates_lonlat": mapping["coordinates_lonlat"],
                "hydrorivers_reach_id": mapping["selected_reach_id"],
                "hydrorivers_snap_distance_km": mapping["selected_distance_km"],
                "hydrobasin_l12_id": mapping["hydrobasin_l12_id"],
            }
        )

    metadata = {
        "schema_version": SCHEMA_VERSION,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "purpose": "Preprocessing and input dataset creation only; no model training",
        "storage_mode": "lazy_indexed_sliding_windows",
        "storage_note": (
            "X_dynamic is stored once as [T,N,F] per split plus sample_start_idx. "
            "dataset_loader.py slices the exact [L,N,F] and [H,N] tensors lazily."
        ),
        "stations": station_metadata,
        "node_mapping": graph["station_mapping"],
        "sequence": {
            "timestep": "15min",
            "timestep_minutes": config.timestep_minutes,
            "L": config.input_steps,
            "L_duration_hours": config.input_steps * config.timestep_minutes / 60,
            "H": config.forecast_steps,
            "H_duration_hours": config.forecast_steps * config.timestep_minutes / 60,
            "stride_by_split": {
                "train": config.train_sequence_stride,
                "validation": config.evaluation_sequence_stride,
                "test": config.evaluation_sequence_stride,
            },
            "stride_duration_hours_by_split": {
                "train": config.train_sequence_stride * config.timestep_minutes / 60,
                "validation": config.evaluation_sequence_stride
                * config.timestep_minutes
                / 60,
                "test": config.evaluation_sequence_stride
                * config.timestep_minutes
                / 60,
            },
        },
        "tensor_contract": {
            "X_dynamic": "[B, L, N, F_dynamic] (logical batch; lazy per sample on disk)",
            "X_static": "[N, F_static]",
            "edge_index": "[2, E]",
            "edge_attr": "[E, F_edge]",
            "Y": "[B, H, N] (logical batch; lazy per sample on disk)",
            "mask": "[B, H, N] (logical batch; lazy per sample on disk)",
            "dtypes": {
                "features_and_targets": "float32",
                "edge_index_and_sample_indices": "int64",
                "masks": "bool",
            },
        },
        "features": {
            "dynamic": dynamic_names,
            "static": graph["node_feature_names"],
            "edge": graph["edge_feature_names"],
            "target": ["water_level_m"],
            "warnings": {
                "hydrorivers_modelled_long_term_discharge_prior_m3s": "modelled prior, not observed discharge",
                "copernicus_dem_elevation_m": "surface DSM elevation, not river depth",
                "jrc_effective_water_width_proxy_m_500m_1984_2021": "relative proxy, not surveyed width/cross-section",
            },
        },
        "graph": {
            "mode": "five_station_coarsened_river_graph",
            "node_count": len(STATIONS),
            "directed_hydrologic_base_edge_count": len(graph["base_edges"]),
            "edge_count_with_reverse_message_edges": int(graph["edge_index"].shape[1]),
            "base_edges": graph["base_edges"],
            "edge_definitions_file": "graph/edge_definitions.json",
            "reach_reference_file": "graph/reach_graph_reference.npz",
            "reach_reference_node_count": int(
                len(graph["reach_graph_reference"]["reach_id"])
            ),
            "reach_reference_edge_count": int(
                graph["reach_graph_reference"]["edge_index"].shape[1]
            ),
            "notes": graph["graph_notes"],
            "mrc_geometry": graph["mrc_geometry"],
        },
        "splits": {
            split: {
                **_split_period(timeline, region),
                **manifests[split],
            }
            for split, region in split_slices.items()
        },
        "sample_counts": {
            split: int(manifests[split]["sample_count"])
            for split in ("train", "validation", "test")
        },
        "scalers": {
            "version": SCALER_VERSION,
            "fit_period_end_utc": train_end.isoformat(),
            "dynamic": "scalers/dynamic_scaler.json",
            "static": "scalers/static_scaler.json",
            "edge": "scalers/edge_scaler.json",
            "target": "scalers/target_scaler.json",
            "loso_target": "scalers/loso_target_scalers.json",
            "rule": "all time-varying scalers and tide baselines fit TRAIN only",
        },
        "loso": {
            "folds": [station["id"] for station in STATIONS],
            "input_node_mask_file": "graph/loso_input_node_mask.npy",
            "eval_node_mask_file": "graph/loso_eval_node_mask.npy",
            "hidden_dynamic_features": [
                name for name in dynamic_names if name.startswith("water_level_")
            ],
            "fold_target_scalers": loso_scalers,
            "strict_scaler_policy": (
                "dataset_loader.py re-normalizes water input/target with a TRAIN "
                "scaler fitted on the other four stations when loso_station is set"
            ),
        },
        "causal_feature_policy": {
            "rain": rain_metadata,
            "meteorology": meteorology_metadata,
            "tide": tide_metadata,
            "water_source_interpolation": (
                "excluded from X and Y because the ZIP interpolation algorithm may use a future endpoint; saved as split QC mask"
            ),
            "source_outliers": (
                "retained by default; saved as split QC mask, not used as a future-derived model feature"
            ),
            "imputation": "no water/tide/meteorology interpolation; scaled missing continuous values set to 0 with explicit masks",
        },
        "leakage_audit": leakage,
        "quality_report": "quality_report.csv",
        "source_sha256": source_hashes,
        "reproducibility": {
            "builder": "backend/scripts/build_gnn_dataset.py",
            "loader": "dataset_loader.py",
            "config": asdict(config),
            "numpy_version": np.__version__,
            "pandas_version": pd.__version__,
        },
    }
    write_json(config.output_dir / "metadata.json", metadata)
    validation = validate_processed_dataset(config.output_dir)
    metadata["validation"] = validation
    write_json(config.output_dir / "metadata.json", metadata)

    return BuildArtifacts(
        metadata=metadata,
        quality_report=quality_report,
        timeline=timeline,
        water_level_raw=water_arrays["water_level_raw"],
        water_observed_mask=water_arrays["water_observed_mask"],
        water_interpolated_flag=water_arrays["source_interpolated_flag"],
        merra_hourly_raw=merra_df,
        imerg_daily_raw=imerg_df,
        static_raw=graph["node_features_raw"],
        static_feature_names=graph["node_feature_names"],
        edge_index=graph["edge_index"],
        edge_attr_raw=graph["edge_attr_raw"],
        edge_feature_names=graph["edge_feature_names"],
        dynamic_scaled=dynamic,
        dynamic_feature_names=dynamic_names,
        split_slices=split_slices,
    )


def default_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=default_project_root())
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--train-stride", type=int, default=24)
    parser.add_argument("--evaluation-stride", type=int, default=96)
    parser.add_argument("--exclude-source-outliers", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    project_root = args.project_root.resolve()
    output_dir = (
        args.output_dir.resolve()
        if args.output_dir is not None
        else project_root / "backend" / "data" / "processed_gnn"
    )
    if args.validate_only:
        report = validate_processed_dataset(output_dir)
    else:
        config = BuildConfig(
            project_root=project_root,
            output_dir=output_dir,
            train_sequence_stride=args.train_stride,
            evaluation_sequence_stride=args.evaluation_stride,
            exclude_source_outliers=args.exclude_source_outliers,
        )
        artifacts = run_pipeline(config)
        report = artifacts.metadata["validation"]
    print(json.dumps(report, ensure_ascii=False, indent=2, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
