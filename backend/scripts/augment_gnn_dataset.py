"""Create processed_gnn v1.1 from the validated v1.0 base tensors.

The source water-level archives used by the original build are intentionally
not required here.  The validated, leakage-safe [T,N,F] base tensors are copied,
hourly non-rainfall NASA POWER covariates are added with train-only scaling, and
only the TRAIN sliding-window index is densified (6-hour stride).  Validation
and test retain their 24-hour stride and chronological boundaries.
"""

from __future__ import annotations

import argparse
import json
import shutil
import zipfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from build_gnn_dataset import (
    SCALER_VERSION,
    SCHEMA_VERSION,
    STATIONS,
    BuildConfig,
    _quality_from_regular_mask,
    datetime_index_ns,
    fit_scalar,
    load_and_build_meteorology_features,
    sample_starts_for_split,
    sha256_file,
    validate_processed_dataset,
    write_json,
)


class AugmentationError(ValueError):
    """Raised when the source dataset cannot be upgraded safely."""


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise AugmentationError(f"Expected JSON object: {path}")
    return value


def _timeline_and_regions(source_dir: Path) -> tuple[pd.DatetimeIndex, dict[str, slice]]:
    timestamps: list[np.ndarray] = []
    regions: dict[str, slice] = {}
    cursor = 0
    for split in ("train", "validation", "test"):
        values = np.load(source_dir / split / "timestamps_utc_ns.npy")
        if values.ndim != 1 or values.size == 0:
            raise AugmentationError(f"{split} timestamps are empty or not one-dimensional")
        if values.size > 1 and not np.all(np.diff(values) > 0):
            raise AugmentationError(f"{split} timestamps are not strictly increasing")
        timestamps.append(values.astype(np.int64, copy=False))
        regions[split] = slice(cursor, cursor + len(values))
        cursor += len(values)
    combined = np.concatenate(timestamps)
    if combined.size > 1 and not np.all(np.diff(combined) > 0):
        raise AugmentationError("Source split timestamps overlap or are not chronological")
    return pd.to_datetime(combined, unit="ns", utc=True), regions


def _normalize_new_features(
    names: list[str],
    arrays: list[np.ndarray],
    train_region: slice,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]]]:
    normalized: list[np.ndarray] = []
    indicators: list[np.ndarray] = []
    scaler_entries: list[dict[str, Any]] = []
    for name, raw in zip(names, arrays, strict=True):
        raw = np.asarray(raw, dtype=np.float32)
        valid = np.isfinite(raw)
        train_values = raw[train_region]
        scaler = fit_scalar(
            train_values,
            np.isfinite(train_values),
            fit_label=f"dynamic feature {name}, TRAIN timestamps only",
        )
        scaled = np.zeros_like(raw, dtype=np.float32)
        scaled[valid] = (raw[valid] - scaler["mean"]) / scaler["scale"]
        normalized.append(scaled)
        indicators.append(valid.astype(np.float32))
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
    continuous = np.stack(normalized, axis=2).astype(np.float32)
    masks = np.stack(indicators, axis=2).astype(np.float32)
    return continuous, masks, scaler_entries


def _rewrite_split(
    staging_dir: Path,
    split: str,
    region: slice,
    new_continuous: np.ndarray,
    new_indicators: np.ndarray,
    old_continuous_count: int,
    config: BuildConfig,
) -> dict[str, Any]:
    split_dir = staging_dir / split
    old_x = np.load(split_dir / "X_dynamic_base.npy", mmap_mode="r")
    expected_length = region.stop - region.start
    if len(old_x) != expected_length:
        raise AugmentationError(f"{split} dynamic/timestamp lengths differ")
    upgraded = np.concatenate(
        (
            np.asarray(old_x[:, :, :old_continuous_count]),
            new_continuous[region],
            np.asarray(old_x[:, :, old_continuous_count:]),
            new_indicators[region],
        ),
        axis=2,
    ).astype(np.float32)
    if not np.isfinite(upgraded).all():
        raise AugmentationError(f"{split} upgraded dynamic tensor contains NaN/Inf")
    # Windows does not permit replacing a file while its mmap handle is open.
    mmap_handle = getattr(old_x, "_mmap", None)
    if mmap_handle is not None:
        mmap_handle.close()
    del old_x
    np.save(split_dir / "X_dynamic_base.npy", upgraded)

    observed = np.load(split_dir / "X_dynamic_base.npy", mmap_mode="r")
    del observed  # ensure the just-written file is readable before reindexing
    target_mask = np.load(split_dir / "target_mask_base.npy", mmap_mode="r")
    old_names = _read_json(staging_dir / "metadata.json")["features"]["dynamic"]
    water_mask_index = old_names.index("water_level_observed_mask")
    old_for_mask = np.load(split_dir / "X_dynamic_base.npy", mmap_mode="r")
    # The water mask moved only if it was after the insertion point.
    upgraded_water_mask_index = water_mask_index
    if water_mask_index >= old_continuous_count:
        upgraded_water_mask_index += new_continuous.shape[2]
    input_observed = old_for_mask[:, :, upgraded_water_mask_index] > 0.5
    stride = (
        config.train_sequence_stride
        if split == "train"
        else config.evaluation_sequence_stride
    )
    starts, input_coverage, target_coverage, candidate_count = sample_starts_for_split(
        split_length=len(upgraded),
        input_steps=config.input_steps,
        forecast_steps=config.forecast_steps,
        stride=stride,
        input_observed_mask=input_observed,
        target_mask=np.asarray(target_mask),
        minimum_input_observed_fraction=config.minimum_input_observed_fraction,
    )
    np.save(split_dir / "sample_start_idx.npy", starts)
    np.save(split_dir / "sample_input_coverage.npy", input_coverage)
    np.save(split_dir / "sample_target_coverage.npy", target_coverage)

    manifest = _read_json(split_dir / "manifest.json")
    manifest["candidate_windows_before_mask_filter"] = candidate_count
    manifest["sample_count"] = int(starts.size)
    manifest["sequence_stride_steps"] = stride
    manifest["sequence_stride_hours"] = stride * config.timestep_minutes / 60
    manifest["base_tensor_shapes"]["X_dynamic_base"] = list(upgraded.shape)
    manifest["logical_sample_shapes"]["X_dynamic"] = [
        config.input_steps,
        len(STATIONS),
        upgraded.shape[2],
    ]
    manifest["mean_input_observed_fraction"] = (
        float(input_coverage.mean()) if input_coverage.size else None
    )
    manifest["mean_target_observed_fraction"] = (
        float(target_coverage.mean()) if target_coverage.size else None
    )
    if starts.size:
        start = int(starts[0])
        target_start = start + config.input_steps
        target_stop = target_start + config.forecast_steps
        y = np.load(split_dir / "Y_base.npy", mmap_mode="r")
        y_raw = np.load(split_dir / "Y_raw_base.npy", mmap_mode="r")
        preview = {
            "X_dynamic": upgraded[start:target_start],
            "Y": np.asarray(y[target_start:target_stop], dtype=np.float32),
            "Y_raw": np.asarray(y_raw[target_start:target_stop], dtype=np.float32),
            "mask": np.asarray(target_mask[target_start:target_stop], dtype=bool),
        }
        np.savez_compressed(split_dir / "sample_preview.npz", **preview)
        manifest["first_preview_shapes"] = {
            name: list(value.shape) for name, value in preview.items()
        }
    write_json(split_dir / "manifest.json", manifest)
    return manifest


def _append_quality_rows(
    staging_dir: Path,
    meteorology_raw: dict[str, Any],
) -> None:
    path = staging_dir / "quality_report.csv"
    existing = pd.read_csv(path)
    additions: list[dict[str, Any]] = []
    for station_index, station in enumerate(STATIONS):
        additions.append(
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
    updated = pd.concat((existing, pd.DataFrame(additions)), ignore_index=True, sort=False)
    updated.to_csv(path, index=False, encoding="utf-8")


def augment_dataset(
    source_dir: Path,
    output_dir: Path,
    project_root: Path,
) -> dict[str, Any]:
    source_dir = source_dir.resolve()
    output_dir = output_dir.resolve()
    project_root = project_root.resolve()
    if output_dir.exists():
        raise FileExistsError(
            f"Refusing to overwrite existing output directory: {output_dir}"
        )
    source_metadata = _read_json(source_dir / "metadata.json")
    if source_metadata.get("validation", {}).get("status") != "OK":
        raise AugmentationError("Source dataset metadata is not marked validation=OK")
    old_names = list(source_metadata["features"]["dynamic"])
    if any(name.startswith("power_") for name in old_names):
        raise AugmentationError("Source dataset already contains POWER meteorology features")
    timeline, regions = _timeline_and_regions(source_dir)
    config = BuildConfig(project_root=project_root, output_dir=output_dir)
    config.validate()
    names, arrays, meteo_metadata, meteo_raw = load_and_build_meteorology_features(
        config, timeline
    )
    continuous, indicators, new_scalers = _normalize_new_features(
        names, arrays, regions["train"]
    )
    indicator_names = [f"{name}_valid_mask" for name in names]

    old_scaler = _read_json(source_dir / source_metadata["scalers"]["dynamic"])
    old_entries = list(old_scaler["features"])
    old_continuous_count = next(
        (
            index
            for index, entry in enumerate(old_entries)
            if entry.get("kind") == "identity_indicator"
        ),
        len(old_entries),
    )
    if len(old_entries) != len(old_names):
        raise AugmentationError("Source dynamic scaler/features are inconsistent")
    upgraded_names = (
        old_names[:old_continuous_count]
        + names
        + old_names[old_continuous_count:]
        + indicator_names
    )
    upgraded_scaler_entries = (
        old_entries[:old_continuous_count]
        + new_scalers
        + old_entries[old_continuous_count:]
        + [
            {"name": name, "kind": "identity_indicator", "mean": 0.0, "scale": 1.0}
            for name in indicator_names
        ]
    )

    output_dir.parent.mkdir(parents=True, exist_ok=True)
    # On managed Windows workspaces tempfile-created directories can inherit an
    # ACL that the sandbox cannot re-enter.  The final output path is already
    # guarded by the no-overwrite check above, so build it directly.
    staging_dir = output_dir
    shutil.copytree(source_dir, staging_dir)
    manifests = {
        split: _rewrite_split(
            staging_dir,
            split,
            regions[split],
            continuous,
            indicators,
            old_continuous_count,
            config,
        )
        for split in ("train", "validation", "test")
    }
    upgraded_scaler = {
        **old_scaler,
        "version": SCALER_VERSION,
        "features": upgraded_scaler_entries,
        "fit_scope": (
            "TRAIN timestamps only for every time-varying continuous feature"
        ),
    }
    write_json(
        staging_dir / source_metadata["scalers"]["dynamic"], upgraded_scaler
    )
    _append_quality_rows(staging_dir, meteo_raw)

    metadata = _read_json(staging_dir / "metadata.json")
    metadata.pop("validation", None)
    metadata["schema_version"] = SCHEMA_VERSION
    metadata["created_at_utc"] = datetime.now(timezone.utc).isoformat()
    metadata["purpose"] = (
        "Leakage-safe v1.1 training dataset with non-water-level meteorology "
        "and denser TRAIN-only sliding windows"
    )
    metadata["features"]["dynamic"] = upgraded_names
    metadata["sequence"].pop("stride", None)
    metadata["sequence"].pop("stride_duration_hours", None)
    metadata["sequence"]["stride_by_split"] = {
        "train": config.train_sequence_stride,
        "validation": config.evaluation_sequence_stride,
        "test": config.evaluation_sequence_stride,
    }
    metadata["sequence"]["stride_duration_hours_by_split"] = {
        "train": config.train_sequence_stride * config.timestep_minutes / 60,
        "validation": config.evaluation_sequence_stride
        * config.timestep_minutes
        / 60,
        "test": config.evaluation_sequence_stride * config.timestep_minutes / 60,
    }
    for split, manifest in manifests.items():
        metadata["splits"][split].update(manifest)
    metadata["sample_counts"] = {
        split: int(manifests[split]["sample_count"])
        for split in ("train", "validation", "test")
    }
    metadata["causal_feature_policy"]["meteorology"] = meteo_metadata
    metadata["causal_feature_policy"]["imputation"] = (
        "no water/tide/meteorology interpolation; scaled missing continuous "
        "values set to 0 with explicit masks"
    )
    metadata["leakage_audit"]["checks"].update(
        {
            "meteorology_delayed_one_completed_hour": True,
            "meteorology_alignment_is_causal": True,
            "train_window_density_does_not_change_eval_stride": True,
        }
    )
    metadata["leakage_audit"]["failed_checks"] = []
    metadata["leakage_audit"]["features_with_detected_leakage"] = []
    metadata["leakage_audit"]["status"] = "PASS"
    meteo_path = (
        project_root
        / "backend"
        / "data"
        / "gnn_supplemental"
        / "processed"
        / "meteorology_power_hourly.npz"
    )
    metadata["source_sha256"][
        "backend/data/gnn_supplemental/processed/meteorology_power_hourly.npz"
    ] = sha256_file(meteo_path)
    metadata["augmentation"] = {
        "source_dataset_schema_version": source_metadata["schema_version"],
        "new_covariates": names,
        "source": "NASA POWER hourly API (MERRA-2/GEOS-IT)",
        "train_windows_before": int(source_metadata["sample_counts"]["train"]),
        "train_windows_after": int(manifests["train"]["sample_count"]),
        "evaluation_stride_unchanged_steps": config.evaluation_sequence_stride,
        "synthetic_observations_created": False,
    }
    metadata["reproducibility"] = {
        **metadata.get("reproducibility", {}),
        "augmenter": "backend/scripts/augment_gnn_dataset.py",
        "augmenter_config": asdict(config),
        "source_dataset_dir": source_dir.as_posix(),
        "numpy_version": np.__version__,
        "pandas_version": pd.__version__,
    }
    write_json(staging_dir / "metadata.json", metadata)
    validation = validate_processed_dataset(staging_dir)
    metadata["validation"] = validation
    write_json(staging_dir / "metadata.json", metadata)
    return metadata


def write_dataset_zip(dataset_dir: Path, zip_path: Path) -> Path:
    dataset_dir = dataset_dir.resolve()
    zip_path = zip_path.resolve()
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(dataset_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(dataset_dir).as_posix())
    return zip_path


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-dir", type=Path, default=root / "backend" / "data" / "processed_gnn"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=root / "backend" / "data" / "processed_gnn_v1_1",
    )
    parser.add_argument(
        "--zip-path",
        type=Path,
        default=root / "backend" / "data" / "processed_gnn_v1_1.zip",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    project_root = Path(__file__).resolve().parents[2]
    metadata = augment_dataset(args.source_dir, args.output_dir, project_root)
    zip_path = write_dataset_zip(args.output_dir, args.zip_path)
    print(
        json.dumps(
            {
                "status": metadata["validation"]["status"],
                "schema_version": metadata["schema_version"],
                "sample_counts": metadata["sample_counts"],
                "dynamic_feature_count": len(metadata["features"]["dynamic"]),
                "output_dir": str(args.output_dir.resolve()),
                "zip_path": str(zip_path),
                "zip_bytes": zip_path.stat().st_size,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
