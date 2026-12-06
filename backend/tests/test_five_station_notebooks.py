"""Check five-station coverage, split boundaries and the uploaded bundle contract."""
import ast
import copy
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import unicodedata
import zipfile

import numpy as np
import pandas as pd
import pytest

from backend.notebooks.build_lstm_5stations_notebooks import (
    PREPROCESS_FIVE, PREPROCESS_HELPERS, STATIONS, TRAINING_DATA_HELPERS, TRAINING_FIVE,
)


def configuration():
    tree = ast.parse("".join(PREPROCESS_FIVE[3]["source"]))
    config = ast.literal_eval(tree.body[0].value)
    config.update(HISTORY_HOURS=2, FORECAST_HOURS=1,
                  TRAIN_END_UTC="2026-01-03T00:00:00Z", VALIDATION_END_UTC="2026-01-04T00:00:00Z")
    return config


def namespace():
    scope = {"np": np, "pd": pd, "re": re, "unicodedata": unicodedata,
             "Path": Path, "PurePosixPath": PurePosixPath, "hashlib": hashlib,
             "json": json, "zipfile": zipfile, "stat": stat}
    exec(PREPROCESS_HELPERS, scope)
    exec(TRAINING_DATA_HELPERS, scope)
    return scope


def frames():
    times = pd.date_range("2026-01-01", periods=400, freq="15min", tz="UTC")
    names = ["Tân Châu", "ChauDoc", "Vàm Nao", "MyThuan", "Cần Thơ"]
    result = {}
    for column, (code, name) in enumerate(zip(STATIONS, names)):
        result[f"{code}.csv"] = pd.DataFrame({
            "timestamp": times.astype(str), "timestamp_epoch_ms": times.as_unit("ms").asi8,
            "station_name": name, "water_level": .5 + .2 * np.sin(np.arange(400) / (column + 3)),
        })
    earlier = result["TAN_CHAU.csv"].iloc[[0]].copy()
    earlier["timestamp"] = "2010-08-16T06:00:00Z"
    earlier["timestamp_epoch_ms"] = pd.Timestamp("2010-08-16T06:00:00Z").value // 1_000_000
    result["TAN_CHAU.csv"] = pd.concat([earlier, result["TAN_CHAU.csv"]], ignore_index=True)
    result["VAM_NAO.csv"] = result["VAM_NAO.csv"].iloc[:-8]
    return result


def manifest_for(data):
    return {"schema_version": "lstm5_csv_v1", "station_order": STATIONS,
            "input_shape": [int(data["input_steps"]), 5], "target_shape": [int(data["output_steps"]), 5],
            "step_minutes": int(data["step_minutes"])}


def test_five_station_intersection_ignores_extra_history_and_missing_tail():
    helpers = namespace()
    sources = frames()
    separate, audit, _, quality = helpers["preprocess_sources"](sources, configuration())
    joined = pd.concat(list(sources.values()), ignore_index=True)
    merged, _, _, _ = helpers["preprocess_sources"]({"all.csv": joined}, configuration())
    np.testing.assert_array_equal(separate["levels_m"], merged["levels_m"])
    assert separate["levels_m"].shape == (392, 5)
    assert separate["station_codes"].tolist() == STATIONS
    assert len(audit) == sum(len(frame) for frame in sources.values())
    assert quality["source_rows_outside_model_period"] == 33
    assert quality["start_utc"] == "2026-01-01T00:00:00+00:00"
    assert quality["end_utc"] == "2026-01-05T01:45:00+00:00"
    assert helpers["validate_training_data"](separate, manifest_for(separate))


def test_missing_fifth_station_and_future_values_preserve_training_boundaries():
    helpers, config, sources = namespace(), configuration(), frames()
    sources["VAM_NAO.csv"].loc[230, "water_level"] = np.nan
    original, _, _, report = helpers["preprocess_sources"](sources, config)
    assert report["missing_grid_points"]["VAM_NAO"] == 1
    assert report["interpolated_source_values"] == 0
    width = int(original["input_steps"] + original["output_steps"])
    for split, lo, hi in [("train", 0, 192), ("validation", 192, 288), ("test", 288, 392)]:
        starts = original[f"{split}_window_start"]
        assert starts.min() >= lo and starts.max() + width <= hi
        assert all(original["observed"][start:start + width].all() for start in starts)
    changed_sources = copy.deepcopy(sources)
    for source in changed_sources.values():
        source.loc[pd.to_datetime(source.timestamp, utc=True, format="mixed") >= pd.Timestamp(config["TRAIN_END_UTC"]), "water_level"] += 1
    changed, _, _, _ = helpers["preprocess_sources"](changed_sources, config)
    np.testing.assert_array_equal(original["train_mean"], changed["train_mean"])
    np.testing.assert_array_equal(original["train_scale"], changed["train_scale"])
    with pytest.raises(ValueError, match="CAN_THO"):
        helpers["preprocess_sources"]({key: value for key, value in sources.items() if key != "CAN_THO.csv"}, config)


def test_five_station_zip_roundtrip_and_station_order_are_checked(tmp_path):
    helpers = namespace()
    data, _, _, _ = helpers["preprocess_sources"](frames(), configuration())
    npz = tmp_path / "data.npz"
    np.savez_compressed(npz, **data)
    content = npz.read_bytes()
    manifest = manifest_for(data)
    manifest["files"] = {"lstm5_preprocessed.npz": {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}}
    bundle = tmp_path / "preprocessed_5stations.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("lstm5_preprocessed.npz", content)
    loaded, _ = helpers["load_processed_bundle"](bundle, tmp_path / "loaded")
    np.testing.assert_array_equal(data["levels_m"], loaded["levels_m"])
    corrupted = copy.deepcopy(loaded)
    corrupted["station_codes"] = corrupted["station_codes"][::-1]
    with pytest.raises(ValueError, match="thứ tự"):
        helpers["validate_training_data"](corrupted, manifest)
    corrupted = copy.deepcopy(loaded)
    corrupted["train_mean"][4] += 1
    with pytest.raises(ValueError, match="Scaler"):
        helpers["validate_training_data"](corrupted, manifest)


def test_five_station_notebooks_are_unexecuted_and_fit_requires_opt_in():
    for cells in (PREPROCESS_FIVE, TRAINING_FIVE):
        assert len({cell["id"] for cell in cells}) == len(cells)
        for i, cell in enumerate(cells):
            if cell["cell_type"] == "code":
                assert cell["execution_count"] is None and cell["outputs"] == []
                compile("".join(cell["source"]), f"notebook:cell{i}", "exec")
    scope = {}
    tree = ast.parse("".join(TRAINING_FIVE[1]["source"]))
    flag = next(node for node in tree.body if isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "RUN_TRAINING" for target in node.targets))
    exec(compile(ast.Module(body=[flag], type_ignores=[]), "training_flag", "exec"), scope)
    assert scope["RUN_TRAINING"] is False
