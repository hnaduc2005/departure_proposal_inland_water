"""Build the 7/4/5 GNN-LSTM dataset using only archived water observations.

python -m backend.scripts.build_core_simulation_dataset --scenario scenario.json
"""
from __future__ import annotations

import argparse
import json
import shutil
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from backend.app.config import DATA_DIR, PROJECT_DIR
from backend.app.gnn_artifact import CORE_SCHEMA_VERSION, CORE_DYNAMIC_FEATURES, STATION_IDS, STATION_CODES
from backend.app.simulation import ScenarioDesign, generate_scenario, graph_tensors
from backend.app.seed import STATIONS
from backend.scripts.build_gnn_dataset import fit_scalar, sample_starts_for_split, write_json
from backend.scripts.train_gnn_lstm import validate_dataset_contract


def build_dataset(scenario: dict, source: Path, output: Path) -> Path:
    """Read no exogenous arrays. Fit dynamic/target scalers on TRAIN only."""
    if output.exists():
        raise ValueError("Thư mục đầu ra đã tồn tại; chọn thư mục mới để giữ bộ dữ liệu cũ")
    source = source.resolve()
    metadata = json.loads((source / "metadata.json").read_text(encoding="utf-8"))
    if [s["code"] for s in metadata["stations"]] != list(STATION_CODES):
        raise ValueError("Thứ tự trạm nguồn không khớp hợp đồng GNN–LSTM")
    arrays = {}
    previous_end = None
    for split in ("train", "validation", "test"):
        root = source / split
        water = np.load(root / "Y_raw_base.npy", allow_pickle=False)
        mask = np.load(root / "target_mask_base.npy", allow_pickle=False)
        timestamps = np.load(root / "timestamps_utc_ns.npy", allow_pickle=False)
        if water.ndim != 2 or water.shape[1] != 5 or mask.shape != water.shape or mask.dtype != np.bool_:
            raise ValueError(f"Water/mask {split} phải có dạng [T,5] và mask bool")
        if len(timestamps) != len(water) or len(timestamps) < 384 or timestamps.dtype != np.int64:
            raise ValueError(f"Timestamp {split} không hợp lệ hoặc quá ít dữ liệu")
        if np.any(np.diff(timestamps) != 900_000_000_000) or (previous_end is not None and timestamps[0] <= previous_end):
            raise ValueError("Các split phải tăng theo thời gian, không chồng lấn, bước 15 phút")
        previous_end = timestamps[-1]
        if not np.isfinite(water[mask]).all():
            raise ValueError("Quan trắc được đánh dấu hợp lệ chứa NaN/Inf")
        arrays[split] = (water.astype(np.float32), mask, timestamps)
    train_water, train_mask, _ = arrays["train"]
    target_scaler = fit_scalar(train_water, train_mask, fit_label="TRAIN observed water levels only")
    folds = {}
    for i, sid in enumerate(STATION_IDS):
        mask = train_mask.copy()
        mask[:, i] = False
        folds[sid] = fit_scalar(train_water, mask, fit_label=f"TRAIN excluding {sid}")
    staging = output.with_name(f".{output.name}-{uuid.uuid4().hex}")
    staging.mkdir(parents=True)
    (staging / "graph").mkdir()
    (staging / "scalers").mkdir()
    for name, array in graph_tensors(scenario).items():
        np.save(staging / "graph" / f"{name}.npy", array, allow_pickle=False)
    write_json(staging / "graph" / "edge_definitions.json", scenario["edges"])
    write_json(staging / "scenario.json", scenario)
    dynamic_scaler = {"version": CORE_SCHEMA_VERSION, "features": [
        {"name": name, "mean": target_scaler["mean"] if name == "water_level_m" else 0.0,
         "scale": target_scaler["scale"] if name == "water_level_m" else 1.0,
         "kind": "standard" if name == "water_level_m" else "identity",
         "fit_label": "TRAIN only" if name == "water_level_m" else "fixed calendar/indicator encoding"}
        for name in CORE_DYNAMIC_FEATURES
    ]}
    write_json(staging / "scalers" / "dynamic_scaler.json", dynamic_scaler)
    write_json(staging / "scalers" / "target_scaler.json", target_scaler)
    write_json(staging / "scalers" / "loso_target_scalers.json", folds)
    splits = {}
    for split, (water, mask, timestamps) in arrays.items():
        timeline = pd.to_datetime(timestamps, utc=True)
        minutes = timeline.hour.to_numpy() * 60 + timeline.minute.to_numpy()
        phase = 2 * np.pi * minutes / 1440
        annual = 2 * np.pi * (timeline.dayofyear.to_numpy() - 1) / np.where(timeline.is_leap_year, 366, 365)
        dynamic = np.zeros((len(water), 5, 7), dtype=np.float32)
        scaled = np.zeros_like(water)
        scaled[mask] = (water[mask] - target_scaler["mean"]) / target_scaler["scale"]
        dynamic[:, :, 0] = scaled
        for idx, value in enumerate((np.sin(phase), np.cos(phase), np.sin(annual), np.cos(annual)), 1):
            dynamic[:, :, idx] = value[:, None]
        dynamic[:, :, 5], dynamic[:, :, 6] = mask, ~mask
        starts, _, _, _ = sample_starts_for_split(
            split_length=len(water), input_steps=288, forecast_steps=96,
            stride=24 if split == "train" else 96, input_observed_mask=mask,
            target_mask=mask, minimum_input_observed_fraction=0.01,
        )
        if not len(starts):
            raise ValueError(f"Split {split} không có cửa sổ quan trắc đủ điều kiện")
        split_dir = staging / split
        split_dir.mkdir()
        for name, array in {"X_dynamic_base": dynamic, "Y_base": scaled,
                            "Y_raw_base": np.where(mask, water, np.nan).astype(np.float32),
                            "target_mask_base": mask, "timestamps_utc_ns": timestamps,
                            "sample_start_idx": starts}.items():
            np.save(split_dir / f"{name}.npy", array, allow_pickle=False)
        splits[split] = {"sample_count": len(starts), "start_utc": timeline[0].isoformat(),
                         "end_utc": timeline[-1].isoformat(), "observed_fraction": float(mask.mean())}
    result = {
        "schema_version": CORE_SCHEMA_VERSION, "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "simulation_only": True, "scenario_sha256": scenario["content_sha256"],
        "stations": [{"id": n["station_id"], "code": n["code"], "name_vi": n["name"], "node_index": n["index"],
                      "coordinates_lonlat": [n["longitude"], n["latitude"]]} for n in scenario["nodes"]],
        "sequence": {"L": 288, "H": 96, "timestep_minutes": 15},
        "features": scenario["features"],
        "graph": {"node_count": 5, "edge_count_with_reverse_message_edges": 8,
                  "mode": "synthetic_five_station_graph", "scaling": "fixed_physical_units_v1"},
        "splits": splits, "sample_counts": {k: v["sample_count"] for k, v in splits.items()},
        "scalers": {"version": CORE_SCHEMA_VERSION, "rule": "water TRAIN-only; graph fixed physical units"},
        "loso": {"folds": list(STATION_IDS), "fold_target_scalers": folds,
                 "hidden_dynamic_features": ["water_level_m", "water_level_observed_mask", "water_level_source_missing_flag"]},
        "leakage_audit": {"status": "PASS", "failed_checks": [], "features_with_detected_leakage": [],
                          "checks": ["chronological nonoverlapping splits", "TRAIN-only water scaler", "no synthetic targets", "no exogenous inputs"]},
        "source": {"water_archive": str(source), "read_files": ["Y_raw_base.npy", "target_mask_base.npy", "timestamps_utc_ns.npy"],
                   "synthetic": ["bottom_elevation_m", "channel_width_m", "graph_edges", "edge_lengths"]},
    }
    write_json(staging / "metadata.json", result)
    for filename, origin in (
        ("dataset_loader.py", PROJECT_DIR / "backend/scripts/gnn_dataset_loader.py"),
        ("gnn_dataset_loader.py", PROJECT_DIR / "backend/scripts/gnn_dataset_loader.py"),
        ("train_gnn_lstm.py", PROJECT_DIR / "backend/scripts/train_gnn_lstm.py"),
        ("gnn_artifact.py", PROJECT_DIR / "backend/app/gnn_artifact.py"),
    ):
        shutil.copy2(origin, staging / filename)
    (staging / "TRAINING.md").write_text(
        "# GNN–LSTM core simulation\n\n"
        "Cài numpy, pandas, torch, tqdm. Huấn luyện lại; ZIP model cũ không khớp schema 7/4/5.\n\n"
        "```\npython train_gnn_lstm.py --dataset-dir . --output-dir trained_core --model-version core-sim-1 --epochs 100 --run-loso\n```\n\n"
        "Import ZIP kết quả vào Mô hình AI, sau đó chọn trong Thiết kế giả lập. "
        "Cao độ đáy/bề rộng/đồ thị là giả lập; Y chỉ là quan trắc. Đổi hình học là thử độ nhạy, "
        "không chứng minh mô hình học được quan hệ nhân quả nếu chỉ train trên một kịch bản.\n",
        encoding="utf-8",
    )
    validate_dataset_contract(staging)
    staging.replace(output)
    return output


def export_dataset_zip(scenario: dict, source: Path, target: Path) -> Path:
    if target.is_file():
        return target
    dataset = target.with_suffix("")
    if not dataset.exists():
        build_dataset(scenario, source, dataset)
    temporary = target.with_name(f".{target.name}-{uuid.uuid4().hex}.tmp")
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(dataset.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(dataset).as_posix())
    temporary.replace(target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", type=Path)
    parser.add_argument("--source", type=Path, default=DATA_DIR / "processed_gnn_v1_1")
    parser.add_argument("--output", type=Path, default=DATA_DIR / "processed_core_simulation")
    args = parser.parse_args()
    if args.scenario:
        saved = json.loads(args.scenario.read_text(encoding="utf-8"))
        stations = [{"id": n["station_id"], "name": n["name"], "latitude": n["latitude"], "longitude": n["longitude"]} for n in saved["nodes"]]
        scenario = generate_scenario(ScenarioDesign.model_validate(saved["design"]), stations)
    else:
        scenario = generate_scenario(ScenarioDesign(), STATIONS)
    print(build_dataset(scenario, args.source, args.output))


if __name__ == "__main__":
    main()
