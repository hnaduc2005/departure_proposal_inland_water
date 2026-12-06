"""Check notebook data handling without importing TensorFlow or running fit."""
import ast
import copy
import hashlib
import json
import re
import stat
import unicodedata
import zipfile
from pathlib import Path, PurePosixPath

import numpy as np
import pandas as pd
import pytest

from backend.notebooks.build_lstm_2stations_notebooks import PREPROCESS, TRAINING, PREPROCESS_HELPERS, TRAINING_DATA_HELPERS


def namespace():
    scope = {"np": np, "pd": pd, "re": re, "unicodedata": unicodedata, "Path": Path,
             "PurePosixPath": PurePosixPath, "hashlib": hashlib, "json": json, "zipfile": zipfile, "stat": stat}
    exec(PREPROCESS_HELPERS, scope)
    exec(TRAINING_DATA_HELPERS, scope)
    return scope


def configuration():
    for item in PREPROCESS:
        if item["cell_type"] == "code":
            tree = ast.parse("".join(item["source"]))
            for node in tree.body:
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "CONFIG" for t in node.targets):
                    config = ast.literal_eval(node.value)
                    config.update(HISTORY_HOURS=2, FORECAST_HOURS=1)
                    return config
    raise AssertionError("Missing configuration")


def observations():
    index = pd.date_range("2026-01-01", periods=400, freq="15min", tz="UTC")
    t = np.arange(len(index))
    values = np.column_stack((.8 + .4 * np.sin(t / 12), .3 + .6 * np.cos(t / 9)))
    return pd.DataFrame({"timestamp": index.repeat(2).astype(str),
                         "timestamp_epoch_ms": index.as_unit("ms").asi8.repeat(2),
                         "station_name": np.tile(["Châu Đốc", "CanTho"], len(index)),
                         "water_level": values.ravel()})


def manifest_for(data):
    return {"schema_version": "lstm2_csv_v1", "station_order": data["station_codes"].tolist(),
            "input_shape": [int(data["input_steps"]), 2], "target_shape": [int(data["output_steps"]), 2],
            "step_minutes": int(data["step_minutes"])}


def test_epoch_utc_local_offset_and_centimetres_are_not_confused():
    helpers, config = namespace(), configuration()
    config["INPUT_UNIT"] = "cm"
    frame = observations().head(2).copy()
    frame["timestamp"] = ["2026-01-01 07:00:00+07:00"] * 2
    frame["water_level"] = [127, -140]
    normalized, details = helpers["normalize_source"](frame, "source.csv", config)
    assert normalized.water_level_m.tolist() == [1.27, -1.4000000000000001]
    assert normalized.timestamp_utc.tolist() == [pd.Timestamp("2026-01-01T00:00:00Z")] * 2
    assert normalized.base_valid.all() and details["naive_timestamp_rows"] == 0
    frame.loc[0, "timestamp"] = "2026-01-01T01:00:00Z"
    normalized, _ = helpers["normalize_source"](frame, "source.csv", config)
    assert normalized.timestamp_mismatch.tolist() == [True, False]


def test_missing_values_and_off_grid_points_do_not_become_training_observations():
    helpers, config = namespace(), configuration()
    frame = observations()
    frame.loc[200:239, "water_level"] = np.nan
    extra = frame.iloc[[0]].copy()
    extra["timestamp_epoch_ms"] += 300_000
    extra["timestamp"] = "2026-01-01T00:05:00Z"
    frame = pd.concat([frame, extra], ignore_index=True)
    data, audit, grid, quality = helpers["preprocess_sources"]({"source.csv": frame}, config)
    assert len(grid) == 400 and np.isnan(data["levels_m"][100:120]).all()
    assert quality["valid_off_grid_rows_retained_in_audit"] == 1
    assert len(audit) == len(frame) and quality["interpolated_source_values"] == 0
    width = int(data["input_steps"] + data["output_steps"])
    for split, lo, hi in [("train", 0, int(data["train_end"])), ("validation", int(data["train_end"]), int(data["validation_end"])), ("test", int(data["validation_end"]), 400)]:
        starts = data[f"{split}_window_start"]
        assert starts.min() >= lo and starts.max() + width <= hi
        assert all(data["observed"][start:start + width].all() for start in starts)


def test_conflicting_duplicates_quarantine_both_values_while_exact_duplicates_collapse():
    helpers, config = namespace(), configuration()
    frame = observations()
    exact, conflict = frame.iloc[[10]].copy(), frame.iloc[[20]].copy()
    conflict["water_level"] += 1
    frame = pd.concat([frame, exact, conflict], ignore_index=True)
    data, audit, _, quality = helpers["preprocess_sources"]({"source.csv": frame}, config)
    assert quality["valid_duplicate_rows_collapsed"] == 1
    assert quality["conflicting_timestamp_station_keys"] == 1
    assert audit.conflicting_duplicate.sum() == 2
    assert not data["observed"][10, 0]


def test_scaler_does_not_learn_from_validation_or_test():
    helpers, config = namespace(), configuration()
    frame = observations()
    original, _, _, _ = helpers["preprocess_sources"]({"source.csv": frame}, config)
    shifted = frame.copy()
    shifted.loc[2 * int(original["train_end"]):, "water_level"] += 2
    changed, _, _, _ = helpers["preprocess_sources"]({"source.csv": shifted}, config)
    np.testing.assert_array_equal(original["train_mean"], changed["train_mean"])
    np.testing.assert_array_equal(original["train_scale"], changed["train_scale"])
    assert helpers["validate_training_data"](original, manifest_for(original))
    corrupted = copy.deepcopy(original)
    corrupted["train_mean"] += 1
    with pytest.raises(ValueError, match="Scaler"):
        helpers["validate_training_data"](corrupted, manifest_for(corrupted))


def test_training_loader_checks_hash_and_rejects_traversal(tmp_path):
    helpers, config = namespace(), configuration()
    data, _, _, _ = helpers["preprocess_sources"]({"source.csv": observations()}, config)
    npz = tmp_path / "source.npz"
    np.savez_compressed(npz, **data)
    content = npz.read_bytes()
    manifest = manifest_for(data)
    manifest["files"] = {"lstm2_preprocessed.npz": {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}}
    path = tmp_path / "good.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("lstm2_preprocessed.npz", content)
    loaded, _ = helpers["load_processed_bundle"](path, tmp_path / "good")
    np.testing.assert_array_equal(loaded["levels_m"], data["levels_m"])
    with zipfile.ZipFile(tmp_path / "bad.zip", "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("lstm2_preprocessed.npz", content[:-1] + bytes([content[-1] ^ 1]))
    with pytest.raises(ValueError, match="Checksum"):
        helpers["load_processed_bundle"](tmp_path / "bad.zip", tmp_path / "bad")
    with zipfile.ZipFile(tmp_path / "unsafe.zip", "w") as archive:
        archive.writestr("../escape.txt", "do not extract")
    with pytest.raises(ValueError, match="không an toàn"):
        helpers["load_processed_bundle"](tmp_path / "unsafe.zip", tmp_path / "unsafe")
    assert not (tmp_path / "escape.txt").exists()


def test_notebooks_compile_are_unexecuted_and_training_is_disabled():
    for name in ["01_preprocess_2stations_csv.ipynb", "02_train_lstm_2stations.ipynb"]:
        path = Path(__file__).resolve().parents[1] / "notebooks" / name
        book = json.loads(path.read_text(encoding="utf-8"))
        assert book["nbformat"] == 4 and len({item["id"] for item in book["cells"]}) == len(book["cells"])
        for i, item in enumerate(book["cells"]):
            if item["cell_type"] == "code":
                assert item["execution_count"] is None and item["outputs"] == []
                compile("".join(item["source"]), f"{name}:cell{i}", "exec")
    tree = ast.parse("\n".join("".join(item["source"]) for item in TRAINING if item["cell_type"] == "code"))
    flags = [node.value.value for node in tree.body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
             and any(isinstance(target, ast.Name) and target.id == "RUN_TRAINING" for target in node.targets)]
    assert flags == [False]
