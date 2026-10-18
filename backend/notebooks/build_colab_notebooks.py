"""Generate the Colab notebooks for the two-stage water/route pipeline.

The generated notebooks are deliberately self-contained: a researcher can
upload the five raw station CSV files, a route configuration, and run the
cells on Google Colab without importing the FastAPI application.
"""
from __future__ import annotations

import json
from pathlib import Path
from textwrap import dedent


ROOT = Path(__file__).resolve().parent


def cell(source: str, *, markdown: bool = False) -> dict:
    return {
        "cell_type": "markdown" if markdown else "code",
        "metadata": {},
        "source": [line + "\n" for line in dedent(source).strip("\n").splitlines()],
        **({} if markdown else {"execution_count": None, "outputs": []}),
    }


def notebook(title: str, cells: list[dict]) -> dict:
    return {
        "cells": [cell(title, markdown=True), *cells],
        "metadata": {
            "colab": {"name": title.splitlines()[0].lstrip("# ")},
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.10"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


LSTM_CELLS = [
    cell(
        """
        # Colab dependencies. TensorFlow is the only framework used for the LSTM.
        %pip -q install "tensorflow>=2.16,<2.19" pandas numpy scikit-learn matplotlib
        """
    ),
    cell(
        """
        import io, json, math, os, shutil, zipfile
        from pathlib import Path
        import numpy as np
        import pandas as pd
        import matplotlib.pyplot as plt
        from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
        import tensorflow as tf

        # One long-format CSV is used for all five stations.
        SEED = 20260916
        STATIONS = [
            {"id": "tc", "code": "TAN_CHAU", "name": "Tan Chau", "raw_names": ("TanChau", "Tan Chau", "TAN_CHAU")},
            {"id": "cd", "code": "CHAU_DOC", "name": "Chau Doc", "raw_names": ("ChauDoc", "Chau Doc", "CHAU_DOC")},
            {"id": "vn", "code": "VAM_NAO", "name": "Vam Nao", "raw_names": ("VamNao", "Vam Nao", "VAM_NAO")},
            {"id": "mt", "code": "MY_THUAN", "name": "My Thuan", "raw_names": ("MyThuan", "My Thuan", "MY_THUAN")},
            {"id": "ct", "code": "CAN_THO", "name": "Can Tho", "raw_names": ("CanTho", "Can Tho", "CAN_THO")},
        ]
        SOURCE_FILE = "historical_water_level.csv"
        INPUT_STEPS, FORECAST_STEPS, INTERVAL_MINUTES = 288, 96, 15
        MAX_INTERPOLATION_STEPS = 4       # at most one hour of internal gaps
        MIN_INPUT_OBSERVED = 0.95
        MIN_TARGET_OBSERVED = 0.98
        LEVEL_MIN_M, LEVEL_MAX_M = -20.0, 30.0
        TRAIN_RATIO, VALIDATION_RATIO = 0.70, 0.15
        RAW_DIR = Path("/content/raw_water")
        OUTPUT_DIR = Path("/content/lstm_water_v2")
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        tf.keras.utils.set_random_seed(SEED)

        try:
            from google.colab import files
            IN_COLAB = True
        except ImportError:
            IN_COLAB = False
            files = None
        print(f"Upload một file CSV duy nhất: {SOURCE_FILE}")
        if IN_COLAB:
            uploaded = files.upload()
            for name, content in uploaded.items():
                (RAW_DIR / name).write_bytes(content)
            if not (RAW_DIR / SOURCE_FILE).exists():
                csv_files = sorted(RAW_DIR.glob("*.csv"))
                if len(csv_files) == 1:
                    SOURCE_FILE = csv_files[0].name
        if not (RAW_DIR / SOURCE_FILE).is_file():
            raise FileNotFoundError(f"Thiếu {SOURCE_FILE}; hãy upload file CSV lịch sử trước khi chạy.")
        print("Raw directory:", RAW_DIR)
        """
    ),
    cell(
        """
        # Reading and quality control. Only water level and timestamps are used.
        TIMESTAMP_CANDIDATES = ("observed_at", "timestamp", "datetime", "date", "time", "recorded_at")
        LEVEL_CANDIDATES = ("water_level", "water_level_m", "level", "mực nước", "muc_nuoc", "value")

        def normalized_name(value):
            return str(value).strip().casefold().replace(" ", "_").replace("-", "_")

        def choose_column(df, candidates, label):
            by_name = {normalized_name(c): c for c in df.columns}
            for candidate in candidates:
                if normalized_name(candidate) in by_name:
                    return by_name[normalized_name(candidate)]
            raise ValueError(f"Không tìm thấy cột {label}. Các cột có sẵn: {list(df.columns)}")

        def normalize_station(value):
            return str(value).strip().casefold().replace(" ", "").replace("_", "").replace("-", "")

        def read_long_format_csv():
            path = RAW_DIR / SOURCE_FILE
            raw = pd.read_csv(path, encoding="utf-8-sig", low_memory=False)
            required = {"timestamp", "station_name", "water_level"}
            missing = required.difference(raw.columns)
            if missing:
                raise ValueError(f"CSV thiếu cột bắt buộc: {sorted(missing)}; cần timestamp, station_name, water_level")
            aliases = {normalize_station(alias): station["code"] for station in STATIONS for alias in station["raw_names"]}
            raw["station_code"] = raw["station_name"].map(lambda value: aliases.get(normalize_station(value)))
            unknown_station_rows = int(raw["station_code"].isna().sum())
            raw = raw[raw["station_code"].notna()].copy()
            raw["timestamp"] = pd.to_datetime(raw["timestamp"], errors="coerce", utc=True)
            raw["water_level"] = pd.to_numeric(raw["water_level"].astype(str).str.replace(",", "."), errors="coerce")
            raw = raw.dropna(subset=["timestamp"])
            raw = raw.groupby(["station_code", "timestamp"], as_index=False)["water_level"].mean()
            station_frames, quality_rows = [], []
            for station in STATIONS:
                frame = raw[raw["station_code"] == station["code"]].copy()
                if frame.empty:
                    raise ValueError(f"Không có dữ liệu cho trạm {station['code']} trong {SOURCE_FILE}")
                finite = frame["water_level"].notna() & frame["water_level"].between(LEVEL_MIN_M, LEVEL_MAX_M)
                rejected = int((~finite).sum())
                frame.loc[~finite, "water_level"] = np.nan
                grid = pd.date_range(frame["timestamp"].min().floor("15min"), frame["timestamp"].max().ceil("15min"), freq="15min", tz="UTC")
                series = frame.set_index("timestamp")["water_level"].reindex(grid)
                observed = series.notna()
                filled = series.interpolate(limit=MAX_INTERPOLATION_STEPS, limit_area="inside")
                quality_rows.append({
                    "station_code": station["code"], "source_file": SOURCE_FILE,
                    "raw_rows": int(len(frame)), "rejected_rows": rejected,
                    "grid_rows": int(len(grid)), "observed_rows": int(observed.sum()),
                    "completeness_pct": round(float(observed.mean() * 100), 3),
                    "remaining_missing_after_short_gap_fill": int(filled.isna().sum()),
                    "period_start_utc": grid[0].isoformat(), "period_end_utc": grid[-1].isoformat(),
                })
                station_frames.append(frame.set_index("timestamp")["water_level"].reindex(grid).rename(station["code"]))
                station_frames.append(observed.rename(f"{station['code']}_observed"))
            quality_rows.append({"station_code": "UNKNOWN", "source_file": SOURCE_FILE, "unknown_station_rows": unknown_station_rows})
            return station_frames, quality_rows

        station_frames, quality_rows = read_long_format_csv()
        start = max(frame.index.min() for frame in station_frames)
        end = min(frame.index.max() for frame in station_frames)
        common_index = pd.date_range(start.ceil("15min"), end.floor("15min"), freq="15min", tz="UTC")
        aligned = pd.concat([frame.reindex(common_index) for frame in station_frames], axis=1)
        LEVEL_COLUMNS = [station["code"] for station in STATIONS]
        OBS_COLUMNS = [f"{station['code']}_observed" for station in STATIONS]
        levels = aligned[LEVEL_COLUMNS].to_numpy(np.float32)
        observed = aligned[OBS_COLUMNS].to_numpy(bool)
        if not np.isfinite(levels[~np.isnan(levels)]).all():
            raise ValueError("Dữ liệu sau tiền xử lý còn NaN/Inf bất thường")
        quality = pd.DataFrame(quality_rows)
        display(quality)
        display(aligned[LEVEL_COLUMNS].describe().T)
        print("Common timeline:", common_index[0], "→", common_index[-1], "rows:", len(common_index))
        """
    ),
    cell(
        """
        # Chronological windows and TRAIN-only scalers.
        n_rows = len(levels)
        train_end = int(n_rows * TRAIN_RATIO)
        validation_end = int(n_rows * (TRAIN_RATIO + VALIDATION_RATIO))
        train_observed = observed[:train_end]
        means = np.array([np.nanmean(levels[:train_end, i][train_observed[:, i]]) for i in range(5)], dtype=np.float32)
        scales = np.array([np.nanstd(levels[:train_end, i][train_observed[:, i]]) for i in range(5)], dtype=np.float32)
        scales = np.maximum(scales, 1.0)
        filled_levels = np.array(levels, dtype=np.float32, copy=True)
        for i in range(5):
            filled_levels[:, i] = pd.Series(filled_levels[:, i]).interpolate(
                limit=MAX_INTERPOLATION_STEPS, limit_area="inside"
            ).to_numpy()
        scaled = (filled_levels - means) / scales

        def make_windows(start, end, stride):
            X, Y, Y_raw, starts = [], [], [], []
            last_start = end - INPUT_STEPS - FORECAST_STEPS
            for index in range(start, last_start + 1, stride):
                input_observed = observed[index:index + INPUT_STEPS].mean()
                target_observed = observed[index + INPUT_STEPS:index + INPUT_STEPS + FORECAST_STEPS].mean()
                if input_observed < MIN_INPUT_OBSERVED or target_observed < MIN_TARGET_OBSERVED:
                    continue
                if not np.isfinite(scaled[index:index + INPUT_STEPS]).all() or not np.isfinite(scaled[index + INPUT_STEPS:index + INPUT_STEPS + FORECAST_STEPS]).all():
                    continue
                X.append(scaled[index:index + INPUT_STEPS])
                Y.append(scaled[index + INPUT_STEPS:index + INPUT_STEPS + FORECAST_STEPS])
                Y_raw.append(filled_levels[index + INPUT_STEPS:index + INPUT_STEPS + FORECAST_STEPS])
                starts.append(index)
            if not X:
                raise ValueError(f"Split {start}:{end} không có cửa sổ hợp lệ; kiểm tra độ đầy đủ CSV.")
            return np.asarray(X, np.float32), np.asarray(Y, np.float32), np.asarray(Y_raw, np.float32), np.asarray(starts, np.int64)

        X_train, Y_train, Y_train_raw, starts_train = make_windows(0, train_end, 24)
        X_val, Y_val, Y_val_raw, starts_val = make_windows(train_end, validation_end, 96)
        X_test, Y_test, Y_test_raw, starts_test = make_windows(validation_end, n_rows, 96)
        print({"train": X_train.shape, "validation": X_val.shape, "test": X_test.shape})
        np.savez_compressed(
            OUTPUT_DIR / "lstm_data_bundle.npz", levels=filled_levels, observed=observed,
            timestamps_utc_ns=common_index.to_numpy(dtype="datetime64[ns]").astype(np.int64), means=means, scales=scales,
            train_end=np.int64(train_end), validation_end=np.int64(validation_end),
        )
        """
    ),
    cell(
        """
        # Train the same 5-station architecture accepted by backend/app/lstm_runtime.py.
        tf.keras.backend.clear_session()
        model = tf.keras.Sequential([
            tf.keras.layers.Input(shape=(INPUT_STEPS, 5), name="water_history"),
            tf.keras.layers.LSTM(128, name="lstm"),
            tf.keras.layers.Dropout(0.20, name="dropout"),
            tf.keras.layers.Dense(FORECAST_STEPS * 5, name="dense"),
            tf.keras.layers.Reshape((FORECAST_STEPS, 5), name="forecast"),
        ])
        model.compile(optimizer=tf.keras.optimizers.Adam(learning_rate=1e-3), loss="mse", metrics=["mae"])
        callbacks = [
            tf.keras.callbacks.EarlyStopping(monitor="val_loss", patience=12, restore_best_weights=True),
            tf.keras.callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=5, min_lr=1e-6),
        ]
        history = model.fit(
            X_train, Y_train, validation_data=(X_val, Y_val),
            epochs=80, batch_size=64, callbacks=callbacks, verbose=1,
        )
        pd.DataFrame(history.history).plot(figsize=(9, 4), title="LSTM train/validation loss")
        plt.grid(True); plt.show()
        """
    ),
    cell(
        """
        # Evaluation at station level and forecast horizons.
        pred_scaled = model.predict(X_test, verbose=0)
        pred_raw = pred_scaled * scales[None, None, :] + means[None, None, :]
        metric_rows = []
        for station_index, station in enumerate(STATIONS):
            y_true = Y_test_raw[:, :, station_index].ravel()
            y_pred = pred_raw[:, :, station_index].ravel()
            metric_rows.append({
                "method": "LSTM", "split": "test", "station": station["code"],
                "MAE_m": mean_absolute_error(y_true, y_pred),
                "RMSE_m": mean_squared_error(y_true, y_pred) ** 0.5,
                "R2": r2_score(y_true, y_pred), "n_values": len(y_true),
            })
        all_true, all_pred = Y_test_raw.ravel(), pred_raw.ravel()
        metric_rows.insert(0, {
            "method": "LSTM", "split": "test", "station": "ALL",
            "MAE_m": mean_absolute_error(all_true, all_pred),
            "RMSE_m": mean_squared_error(all_true, all_pred) ** 0.5,
            "R2": r2_score(all_true, all_pred), "n_values": len(all_true),
        })
        horizon_rows = []
        for horizon_hours in (1, 6, 12, 24):
            step = horizon_hours * 4 - 1
            for station_index, station in enumerate(STATIONS):
                true = Y_test_raw[:, step, station_index]
                forecast = pred_raw[:, step, station_index]
                horizon_rows.append({"method": "LSTM", "station": station["code"], "horizon_hours": horizon_hours, "RMSE_m": mean_squared_error(true, forecast) ** 0.5})
        test_metrics = pd.DataFrame(metric_rows)
        horizon_metrics = pd.DataFrame(horizon_rows)
        display(test_metrics)
        display(horizon_metrics)
        """
    ),
    cell(
        """
        # Export a backend-compatible LSTM ZIP and a data bundle for the GNN notebook.
        model_member = OUTPUT_DIR / "best_lstm_5stations.keras"
        model.save(model_member)
        experiment = {
            "input_shape": [INPUT_STEPS, 5], "output_shape": [FORECAST_STEPS, 5],
            "station_order": [s["code"] for s in STATIONS], "lstm_units": 128,
            "tensorflow_version": tf.__version__, "epochs_trained": len(history.history["loss"]),
            "loss": "mse", "optimizer": "Adam(learning_rate=1e-3)",
        }
        dataset_metadata = {
            "dataset_version": "water-only-csv-v2", "station_order": [s["code"] for s in STATIONS],
            "interval_minutes": INTERVAL_MINUTES, "input_steps": INPUT_STEPS, "forecast_steps": FORECAST_STEPS,
            "raw_source": "historical_water_level.csv", "external_sources_used": [],
            "train_rows": int(train_end), "validation_rows": int(validation_end - train_end), "test_rows": int(n_rows - validation_end),
        }
        scaler = {"station_order": [s["code"] for s in STATIONS], "type": "per-station standardization",
                  "mean": {s["code"]: float(means[i]) for i, s in enumerate(STATIONS)},
                  "scale": {s["code"]: float(scales[i]) for i, s in enumerate(STATIONS)}}
        station_mapping = {s["code"]: i for i, s in enumerate(STATIONS)}
        zip_path = OUTPUT_DIR / "lstm_water_5station_v2.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(model_member, "best_lstm_5stations.keras")
            archive.writestr("experiment_config.json", json.dumps(experiment, ensure_ascii=False, indent=2))
            archive.writestr("station_mapping.json", json.dumps(station_mapping, ensure_ascii=False, indent=2))
            archive.writestr("dataset_metadata.json", json.dumps(dataset_metadata, ensure_ascii=False, indent=2))
            archive.writestr("scaler.json", json.dumps(scaler, ensure_ascii=False, indent=2))
            archive.writestr("test_metrics.csv", test_metrics.to_csv(index=False))
            archive.writestr("horizon_metrics.csv", horizon_metrics.to_csv(index=False))
            archive.writestr("quality_report.csv", quality.to_csv(index=False))
        print("Created:", zip_path)
        if IN_COLAB:
            files.download(str(zip_path))
            files.download(str(OUTPUT_DIR / "lstm_data_bundle.npz"))
        """
    ),
]


GNN_CELLS = [
    cell(
        """
        %pip -q install pandas numpy scikit-learn matplotlib torch
        """
    ),
    cell(
        """
        import io, json, math, os, zipfile
        from pathlib import Path
        import numpy as np
        import pandas as pd
        import matplotlib.pyplot as plt
        import torch
        from torch import nn
        from sklearn.metrics import mean_absolute_error, mean_squared_error

        SEED = 20260916
        torch.manual_seed(SEED); np.random.seed(SEED)
        DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        INPUT_STEPS, FORECAST_STEPS, STEP_MINUTES = 288, 96, 15
        STATION_CODES = ["TAN_CHAU", "CHAU_DOC", "VAM_NAO", "MY_THUAN", "CAN_THO"]
        STATION_IDS = ["tc", "cd", "vn", "mt", "ct"]
        WORK_DIR = Path("/content/route_gnn_v2"); WORK_DIR.mkdir(exist_ok=True)
        try:
            from google.colab import files
            IN_COLAB = True
        except ImportError:
            IN_COLAB = False; files = None
        """
    ),
    cell(
        """
        # Upload the LSTM ZIP, lstm_data_bundle.npz and optionally route_config.json.
        # The default route is only a reproducible research example; replace it with
        # the actual route profile before reporting results.
        DEFAULT_ROUTE = {
            "name": "Mekong research route",
            "schema_version": "route-profile-v2",
            "sampling_step_m": 1000.0,
            "reference_level_m": 0.0,
            "default_depth_m": 6.0,
            "default_width_m": 500.0,
            "default_bottom_slope_m_per_km": 0.0,
            "flow_direction": "downstream",
            "manning_n": 0.030,
            "uncertainty_m": 0.50,
            "vessel_draft_m": 2.5,
            "vessel_speed_kmh": 15.0,
            "under_keel_clearance_m": 0.30,
            "seed": 20260916,
            "data_version": "water-level-only-v1",
            "waypoints": [
                {"chainage_m": 0, "latitude": 10.800620, "longitude": 105.248016, "station_code": "TAN_CHAU", "depth_m": 6.2, "width_m": 520},
                {"chainage_m": 18000, "latitude": 10.705280, "longitude": 105.133507, "station_code": "CHAU_DOC", "depth_m": 6.0, "width_m": 500},
                {"chainage_m": 38000, "latitude": 10.578650, "longitude": 105.363373, "station_code": "VAM_NAO", "depth_m": 5.8, "width_m": 610},
                {"chainage_m": 105000, "latitude": 10.275320, "longitude": 105.926323, "station_code": "MY_THUAN", "depth_m": 5.6, "width_m": 560},
                {"chainage_m": 118000, "latitude": 10.052889, "longitude": 105.787139, "station_code": "CAN_THO", "depth_m": 5.9, "width_m": 540},
            ],
        }
        UPLOAD_DIR = Path("/content/route_uploads"); UPLOAD_DIR.mkdir(exist_ok=True)
        if IN_COLAB:
            uploaded = files.upload()
            for name, content in uploaded.items():
                (UPLOAD_DIR / name).write_bytes(content)
        def first_file(suffix):
            matches = sorted(UPLOAD_DIR.glob(suffix))
            return matches[0] if matches else None
        bundle_path = first_file("*.npz")
        lstm_zip = first_file("*.zip")
        route_path = UPLOAD_DIR / "route_config.json"
        if not route_path.exists() and (UPLOAD_DIR / "route_config_template.json").exists():
            route_path = UPLOAD_DIR / "route_config_template.json"
        route = json.loads(route_path.read_text(encoding="utf-8")) if route_path.exists() else DEFAULT_ROUTE
        if bundle_path is None or lstm_zip is None:
            raise FileNotFoundError("Cần upload lstm_data_bundle.npz và lstm_water_5station_v2.zip từ notebook LSTM.")
        bundle = np.load(bundle_path, allow_pickle=False)
        levels, observed = bundle["levels"].astype(np.float32), bundle["observed"].astype(bool)
        timestamps = bundle["timestamps_utc_ns"].astype(np.int64)
        means, scales = bundle["means"].astype(np.float32), bundle["scales"].astype(np.float32)
        train_end, validation_end = int(bundle["train_end"]), int(bundle["validation_end"])
        """
    ),
    cell(
        """
        # Load the frozen LSTM forecast model and build a chainage graph.
        extract_dir = WORK_DIR / "lstm_zip"; extract_dir.mkdir(exist_ok=True)
        with zipfile.ZipFile(lstm_zip) as archive:
            archive.extractall(extract_dir)
        import tensorflow as tf
        lstm = tf.keras.models.load_model(extract_dir / "best_lstm_5stations.keras")

        waypoints = sorted(route["waypoints"], key=lambda item: float(item["chainage_m"]))
        step_m = float(route.get("sampling_step_m", 1000.0))
        total_length = float(waypoints[-1]["chainage_m"])
        chainage = np.arange(0.0, total_length + step_m * 0.5, step_m, dtype=np.float32)
        if chainage[-1] < total_length:
            chainage = np.r_[chainage, total_length]
        def interp(key):
            x = np.array([float(item["chainage_m"]) for item in waypoints])
            y = np.array([float(item[key]) for item in waypoints])
            return np.interp(chainage, x, y).astype(np.float32)
        lat, lon = interp("latitude"), interp("longitude")
        depth, width = interp("depth_m"), interp("width_m")
        bottom = float(route.get("reference_level_m", 0.0)) - depth
        slope = np.gradient(bottom, chainage / 1000.0).astype(np.float32)
        station_chainage = {}
        for item in waypoints:
            if item.get("station_code") in STATION_CODES:
                station_chainage[item["station_code"]] = float(item["chainage_m"])
        anchor = np.zeros(len(chainage), dtype=np.float32)
        anchor_indices = {}
        for code in STATION_CODES:
            if code in station_chainage:
                idx = int(np.argmin(np.abs(chainage - station_chainage[code])))
                anchor[idx] = 1.0; anchor_indices[code] = idx
        N = len(chainage)
        edge_index = np.vstack([np.r_[np.arange(N - 1), np.arange(1, N)], np.r_[np.arange(1, N), np.arange(N - 1)]]).astype(np.int64)
        edge_attr = np.column_stack([np.full(len(edge_index[0]), step_m / 1000.0, np.float32),
                                     np.r_[np.ones(N - 1), -np.ones(N - 1)],
                                     np.r_[np.zeros(N - 1), np.ones(N - 1)],
                                     np.r_[bottom[:-1] - bottom[1:], bottom[1:] - bottom[:-1]]]).astype(np.float32)
        static_raw = np.column_stack([lat, lon, chainage / 1000.0, depth, width, slope, anchor]).astype(np.float32)
        static_mean, static_scale = static_raw.mean(0), np.maximum(static_raw.std(0), 1e-6)
        static = (static_raw - static_mean) / static_scale
        edge_mean, edge_scale = edge_attr.mean(0), np.maximum(edge_attr.std(0), 1e-6)
        edge_scaled = (edge_attr - edge_mean) / edge_scale
        print({"route_nodes": N, "route_edges": len(edge_index[0]), "anchors": anchor_indices, "sampling_step_m": step_m})
        """
    ),
    cell(
        """
        # Variable-node route GNN. It receives the 5-station LSTM forecast after
        # spatial seed interpolation and predicts a level for every route unit.
        class MessageBlock(nn.Module):
            def __init__(self, hidden, edge_dim):
                super().__init__()
                self.message = nn.Sequential(nn.Linear(hidden + edge_dim, hidden), nn.GELU(), nn.Linear(hidden, hidden))
                self.update = nn.Sequential(nn.Linear(hidden * 2, hidden), nn.GELU(), nn.LayerNorm(hidden))
            def forward(self, state, edge_index, edge_attr):
                source, target = edge_index
                messages = self.message(torch.cat([state[:, source], edge_attr.unsqueeze(0).expand(state.shape[0], -1, -1)], dim=-1))
                aggregate = torch.zeros_like(state)
                aggregate.index_add_(1, target, messages)
                degree = torch.bincount(target, minlength=state.shape[1]).clamp_min(1).to(state.device).view(1, -1, 1)
                return self.update(torch.cat([state, aggregate / degree], dim=-1))

        class RouteGNN(nn.Module):
            def __init__(self, static_dim=7, dynamic_dim=3, edge_dim=4, hidden=64):
                super().__init__()
                self.static_encoder = nn.Sequential(nn.Linear(static_dim, hidden), nn.GELU(), nn.LayerNorm(hidden))
                self.dynamic_encoder = nn.Sequential(nn.Linear(dynamic_dim, hidden), nn.GELU(), nn.LayerNorm(hidden))
                self.blocks = nn.ModuleList([MessageBlock(hidden, edge_dim), MessageBlock(hidden, edge_dim)])
                self.head = nn.Sequential(nn.Linear(hidden, hidden // 2), nn.GELU(), nn.Linear(hidden // 2, 1))
            def forward(self, dynamic, static, edge_index, edge_attr):
                # dynamic [B,H,N,3], static [N,7], output [B,H,N]
                static_state = self.static_encoder(static).unsqueeze(0)
                outputs = []
                for h in range(dynamic.shape[1]):
                    state = self.dynamic_encoder(dynamic[:, h]) + static_state
                    for block in self.blocks:
                        state = block(state, edge_index, edge_attr)
                    outputs.append(self.head(state).squeeze(-1))
                return torch.stack(outputs, dim=1)

        model = RouteGNN().to(DEVICE)
        edge_index_t = torch.from_numpy(edge_index).long().to(DEVICE)
        edge_attr_t = torch.from_numpy(edge_scaled).float().to(DEVICE)
        static_t = torch.from_numpy(static).float().to(DEVICE)
        """
    ),
    cell(
        """
        # Build train/validation/test examples. Route-unit targets are spatially
        # interpolated research pseudo-targets; station anchors retain higher loss weight.
        anchor_chainage = np.array([station_chainage.get(code, np.nan) for code in STATION_CODES], dtype=np.float32)
        known_anchor = np.isfinite(anchor_chainage)
        def spatial_expand(values_5):
            known_x = anchor_chainage[known_anchor]
            order = np.argsort(known_x)
            known_x = known_x[order]
            return np.stack([np.interp(chainage, known_x, row[known_anchor][order]) for row in values_5], axis=0).astype(np.float32)
        def examples(start, end, stride):
            dynamic, targets, masks, starts = [], [], [], []
            for index in range(start, end - INPUT_STEPS - FORECAST_STEPS + 1, stride):
                history = levels[index:index + INPUT_STEPS]
                future = levels[index + INPUT_STEPS:index + INPUT_STEPS + FORECAST_STEPS]
                input_ok = observed[index:index + INPUT_STEPS].mean() >= 0.95
                target_ok = observed[index + INPUT_STEPS:index + INPUT_STEPS + FORECAST_STEPS].mean() >= 0.98
                if not input_ok or not target_ok:
                    continue
                lstm_input = ((history - means) / scales)[None, ...]
                lstm_pred = lstm.predict(lstm_input, verbose=0)[0] * scales[None, :] + means[None, :]
                seed = spatial_expand(lstm_pred)
                target = spatial_expand(future)
                anchor_mask = np.repeat(anchor[None, :], FORECAST_STEPS, axis=0)
                # [seed water, anchor mask, route chainage normalized]
                route_norm = np.repeat(((chainage - chainage.min()) / max(total_length, 1.0))[None, :, None], FORECAST_STEPS, axis=0)
                dynamic.append(np.stack([seed, anchor_mask, route_norm[..., 0]], axis=-1))
                targets.append(target); masks.append(anchor_mask); starts.append(index)
            return np.asarray(dynamic, np.float32), np.asarray(targets, np.float32), np.asarray(masks, np.float32), np.asarray(starts, np.int64)
        D_train, T_train, M_train, S_train = examples(0, train_end, 24)
        D_val, T_val, M_val, S_val = examples(train_end, validation_end, 96)
        D_test, T_test, M_test, S_test = examples(validation_end, len(levels), 96)
        print({"train": D_train.shape, "validation": D_val.shape, "test": D_test.shape})
        """
    ),
    cell(
        """
        # Train with high weight at measured station anchors and a lower-weight
        # continuity target at unobserved route units.
        train_data = torch.utils.data.TensorDataset(torch.from_numpy(D_train), torch.from_numpy(T_train), torch.from_numpy(M_train))
        val_data = torch.utils.data.TensorDataset(torch.from_numpy(D_val), torch.from_numpy(T_val), torch.from_numpy(M_val))
        train_loader = torch.utils.data.DataLoader(train_data, batch_size=8, shuffle=True)
        val_loader = torch.utils.data.DataLoader(val_data, batch_size=8, shuffle=False)
        optimizer = torch.optim.AdamW(model.parameters(), lr=5e-4, weight_decay=5e-4)
        best_state, best_val, patience = None, float("inf"), 0
        for epoch in range(60):
            model.train(); train_losses = []
            for dynamic_batch, target_batch, anchor_batch in train_loader:
                dynamic_batch = dynamic_batch.to(DEVICE); target_batch = target_batch.to(DEVICE); anchor_batch = anchor_batch.to(DEVICE)
                pred = model(dynamic_batch, static_t, edge_index_t, edge_attr_t)
                weights = 0.25 + 4.75 * anchor_batch
                loss = ((pred - target_batch).abs() * weights).mean()
                continuity = (pred[:, :, 1:] - pred[:, :, :-1]).abs().mean()
                loss = loss + 0.03 * continuity
                optimizer.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0); optimizer.step()
                train_losses.append(float(loss.detach().cpu()))
            model.eval(); val_losses = []
            with torch.no_grad():
                for dynamic_batch, target_batch, anchor_batch in val_loader:
                    pred = model(dynamic_batch.to(DEVICE), static_t, edge_index_t, edge_attr_t)
                    weights = 0.25 + 4.75 * anchor_batch.to(DEVICE)
                    val_losses.append(float(((pred - target_batch.to(DEVICE)).abs() * weights).mean().cpu()))
            val_loss = float(np.mean(val_losses))
            if val_loss < best_val - 1e-4:
                best_val, patience = val_loss, 0
                best_state = {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}
            else:
                patience += 1
            if epoch % 5 == 0:
                print(f"epoch={epoch + 1:03d} train={np.mean(train_losses):.4f} val={val_loss:.4f}")
            if patience >= 10:
                break
        if best_state is not None:
            model.load_state_dict(best_state)
        """
    ),
    cell(
        """
        # Evaluate anchor performance and export a self-contained variable-node artifact.
        model.eval()
        with torch.no_grad():
            pred_test = model(torch.from_numpy(D_test).to(DEVICE), static_t, edge_index_t, edge_attr_t).cpu().numpy()
        anchor_indices_list = [anchor_indices[code] for code in STATION_CODES if code in anchor_indices]
        anchor_true = np.concatenate([T_test[:, :, idx] for idx in anchor_indices_list], axis=None)
        anchor_pred = np.concatenate([pred_test[:, :, idx] for idx in anchor_indices_list], axis=None)
        print({"anchor_MAE_m": float(mean_absolute_error(anchor_true, anchor_pred)), "anchor_RMSE_m": float(mean_squared_error(anchor_true, anchor_pred) ** 0.5), "best_val_loss": best_val})
        plt.figure(figsize=(12, 4)); plt.plot(chainage / 1000, pred_test[0, 0], label="GNN route profile"); plt.plot(chainage / 1000, T_test[0, 0], label="pseudo target", alpha=.7); plt.xlabel("Chainage (km)"); plt.ylabel("Water level (m)"); plt.legend(); plt.grid(True); plt.show()
        checkpoint = {
            "model_state_dict": model.state_dict(), "model_config": {"static_dim": 7, "dynamic_dim": 3, "edge_dim": 4, "hidden": 64},
            "static_mean": static_mean, "static_scale": static_scale, "edge_mean": edge_mean, "edge_scale": edge_scale,
            "route": route, "chainage_m": chainage, "static_raw": static_raw, "edge_index": edge_index, "edge_attr_raw": edge_attr,
            "station_codes": STATION_CODES, "input_steps": INPUT_STEPS, "forecast_steps": FORECAST_STEPS, "timestep_minutes": STEP_MINUTES,
            "training_target": "station anchors + low-weight spatial interpolation pseudo-targets",
        }
        checkpoint_path = WORK_DIR / "route_gnn_v2.pt"; torch.save(checkpoint, checkpoint_path)
        manifest = {"schema_version": "route-gnn-v2", "engine": "route_gnn_v2", "node_count": N, "edge_count": int(edge_index.shape[1]), "sampling_step_m": step_m, "station_codes": STATION_CODES, "input_shape": [FORECAST_STEPS, N, 3], "output_shape": [FORECAST_STEPS, N], "target_note": checkpoint["training_target"], "lstm_dependency": "lstm_water_5station_v2.zip"}
        (WORK_DIR / "route_gnn_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        artifact_path = WORK_DIR / "route_gnn_v2.zip"
        with zipfile.ZipFile(artifact_path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(checkpoint_path, "route_gnn_v2.pt")
            archive.write(WORK_DIR / "route_gnn_manifest.json", "manifest.json")
            archive.writestr("route_config.json", json.dumps(route, ensure_ascii=False, indent=2))
        print("Created:", artifact_path)
        if IN_COLAB:
            files.download(str(artifact_path))
        """
    ),
]


PIPELINE_CELLS = [
    cell(
        """
        %pip -q install tensorflow pandas numpy matplotlib torch
        """
    ),
    cell(
        """
        import json, zipfile, math
        from pathlib import Path
        import numpy as np
        import pandas as pd
        import matplotlib.pyplot as plt
        import tensorflow as tf
        import torch
        from torch import nn
        WORK = Path("/content/pipeline_uploads"); WORK.mkdir(exist_ok=True)
        try:
            from google.colab import files
            uploaded = files.upload()
            for name, content in uploaded.items(): (WORK / name).write_bytes(content)
            IN_COLAB = True
        except ImportError:
            IN_COLAB = False; files = None
        bundle_path = next(iter(sorted(WORK.glob("*.npz"))), None)
        lstm_zip = next(iter(sorted(WORK.glob("*lstm*.zip"))), None)
        gnn_zip = next(iter(sorted(WORK.glob("*route_gnn*.zip"))), None)
        if not bundle_path or not lstm_zip or not gnn_zip:
            raise FileNotFoundError("Upload lstm_data_bundle.npz, lstm_water_5station_v2.zip và route_gnn_v2.zip.")
        bundle = np.load(bundle_path, allow_pickle=False)
        levels, observed = bundle["levels"].astype(np.float32), bundle["observed"].astype(bool)
        means, scales = bundle["means"].astype(np.float32), bundle["scales"].astype(np.float32)
        timestamps = pd.to_datetime(bundle["timestamps_utc_ns"], utc=True)
        """
    ),
    cell(
        """
        # Load both artifacts and reproduce the exact route graph stored by the GNN notebook.
        extract_lstm, extract_gnn = WORK / "lstm", WORK / "gnn"
        extract_lstm.mkdir(exist_ok=True); extract_gnn.mkdir(exist_ok=True)
        with zipfile.ZipFile(lstm_zip) as z: z.extractall(extract_lstm)
        with zipfile.ZipFile(gnn_zip) as z: z.extractall(extract_gnn)
        lstm = tf.keras.models.load_model(extract_lstm / "best_lstm_5stations.keras")
        checkpoint = torch.load(extract_gnn / "route_gnn_v2.pt", map_location="cpu", weights_only=False)
        route = checkpoint["route"]; chainage = np.asarray(checkpoint["chainage_m"], np.float32)
        bottom = float(route.get("reference_level_m", 0.0)) - np.asarray(checkpoint["static_raw"], np.float32)[:, 3]
        static = (np.asarray(checkpoint["static_raw"], np.float32) - checkpoint["static_mean"]) / checkpoint["static_scale"]
        edge = (np.asarray(checkpoint["edge_attr_raw"], np.float32) - checkpoint["edge_mean"]) / checkpoint["edge_scale"]
        edge_index = torch.from_numpy(np.asarray(checkpoint["edge_index"], np.int64)).long()
        edge_attr = torch.from_numpy(edge.astype(np.float32)).float()

        class MessageBlock(nn.Module):
            def __init__(self, hidden, edge_dim):
                super().__init__(); self.message = nn.Sequential(nn.Linear(hidden + edge_dim, hidden), nn.GELU(), nn.Linear(hidden, hidden)); self.update = nn.Sequential(nn.Linear(hidden * 2, hidden), nn.GELU(), nn.LayerNorm(hidden))
            def forward(self, state, edge_index, edge_attr):
                source, target = edge_index; messages = self.message(torch.cat([state[:, source], edge_attr.unsqueeze(0).expand(state.shape[0], -1, -1)], -1)); aggregate = torch.zeros_like(state); aggregate.index_add_(1, target, messages); degree = torch.bincount(target, minlength=state.shape[1]).clamp_min(1).float().view(1, -1, 1); return self.update(torch.cat([state, aggregate / degree], -1))
        class RouteGNN(nn.Module):
            def __init__(self):
                super().__init__(); hidden=64; self.static_encoder=nn.Sequential(nn.Linear(7,hidden),nn.GELU(),nn.LayerNorm(hidden)); self.dynamic_encoder=nn.Sequential(nn.Linear(3,hidden),nn.GELU(),nn.LayerNorm(hidden)); self.blocks=nn.ModuleList([MessageBlock(hidden,4),MessageBlock(hidden,4)]); self.head=nn.Sequential(nn.Linear(hidden,32),nn.GELU(),nn.Linear(32,1))
            def forward(self, dynamic, static, edge_index, edge_attr):
                static_state=self.static_encoder(static).unsqueeze(0); outputs=[]
                for h in range(dynamic.shape[1]):
                    state=self.dynamic_encoder(dynamic[:,h])+static_state
                    for block in self.blocks: state=block(state,edge_index,edge_attr)
                    outputs.append(self.head(state).squeeze(-1))
                return torch.stack(outputs,1)
        gnn = RouteGNN(); gnn.load_state_dict(checkpoint["model_state_dict"]); gnn.eval()
        """
    ),
    cell(
        """
        # Run the complete two-stage forecast from the latest 72-hour water history.
        INPUT_STEPS, H, N = 288, 96, len(chainage)
        history = levels[-INPUT_STEPS:]
        if not np.isfinite(history).all(): raise ValueError("72 giờ gần nhất còn thiếu dữ liệu sau tiền xử lý")
        lstm_pred = lstm.predict(((history - means) / scales)[None, ...], verbose=0)[0] * scales[None, :] + means[None, :]
        anchor_chainage = np.array([item.get("chainage_m", np.nan) for item in route["waypoints"] if item.get("station_code")], dtype=np.float32)
        anchor_levels = []
        for code in ["TAN_CHAU", "CHAU_DOC", "VAM_NAO", "MY_THUAN", "CAN_THO"]:
            matches = [i for i, item in enumerate(route["waypoints"]) if item.get("station_code") == code]
            if matches: anchor_levels.append(lstm_pred[:, [0,1,2,3,4][["TAN_CHAU","CHAU_DOC","VAM_NAO","MY_THUAN","CAN_THO"].index(code)]])
        # Use the stored route anchor positions when a route contains fewer than five stations.
        known = [(float(item["chainage_m"]), ["TAN_CHAU","CHAU_DOC","VAM_NAO","MY_THUAN","CAN_THO"].index(item["station_code"])) for item in route["waypoints"] if item.get("station_code") in ["TAN_CHAU","CHAU_DOC","VAM_NAO","MY_THUAN","CAN_THO"]]
        if len(known) < 2: raise ValueError("Route config cần ít nhất hai trạm neo để nội suy seed mực nước")
        known.sort(key=lambda item: item[0])
        known_chainage = np.array([item[0] for item in known], np.float32); known_index = [item[1] for item in known]
        seed = np.stack([np.interp(chainage, known_chainage, lstm_pred[h, known_index]) for h in range(H)], 0)
        anchor_mask = np.zeros((H, N), np.float32)
        for value in known_chainage: anchor_mask[:, int(np.argmin(np.abs(chainage-value)))] = 1.0
        chainage_norm = np.broadcast_to(((chainage-chainage.min())/max(float(chainage.max()),1.0))[None,:,None], (H,N,1))
        dynamic = np.stack([seed, anchor_mask, chainage_norm[...,0]], -1)[None].astype(np.float32)
        route_pred = gnn(torch.from_numpy(dynamic), torch.from_numpy(static.astype(np.float32)), edge_index, edge_attr).detach().numpy()[0]
        print("LSTM forecast:", lstm_pred.shape, "GNN route forecast:", route_pred.shape)
        """
    ),
    cell(
        """
        # Journey recommendation: rank departure offsets using the full route profile.
        vessel = {"name": "Research barge", "draft_m": 2.5, "ukc_m": 0.30, "speed_kmh": 15.0}
        departure_base = timestamps[-1] + pd.Timedelta(minutes=15)
        travel_steps = np.rint((chainage / 1000.0) / vessel["speed_kmh"] * 60 / 15).astype(int)
        candidates = []
        for departure_step in range(0, H - int(travel_steps.max())):
            arrival_index = np.minimum(departure_step + travel_steps, H - 1)
            level_at_arrival = route_pred[arrival_index, np.arange(N)]
            margin = level_at_arrival - bottom - vessel["draft_m"] - vessel["ukc_m"]
            candidates.append({"departure_step": departure_step, "departure_at": (departure_base + pd.Timedelta(minutes=int(departure_step*15))).isoformat(), "eta_at": (departure_base + pd.Timedelta(minutes=int((departure_step + travel_steps[-1])*15))).isoformat(), "feasible": bool(np.min(margin) >= 0), "minimum_safety_margin_m": float(np.min(margin)), "bottleneck_chainage_m": float(chainage[np.argmin(margin)]), "duration_minutes": int(travel_steps[-1]*15)})
        ranking = pd.DataFrame(candidates).sort_values(["feasible", "minimum_safety_margin_m", "duration_minutes"], ascending=[False, False, True])
        display(ranking.head(10))
        best = ranking.iloc[0].to_dict()
        best_step = int(best["departure_step"]); arrival_index = np.minimum(best_step + travel_steps, H-1); best_margin = route_pred[arrival_index, np.arange(N)] - bottom - vessel["draft_m"] - vessel["ukc_m"]
        report = {"status": "feasible" if bool(best["feasible"]) else "rejected", "vessel": vessel, "route": route, "selected_departure": best, "minimum_safety_margin_m": float(np.min(best_margin)), "bottleneck_chainage_m": float(chainage[np.argmin(best_margin)]), "notes": ["LSTM dùng mực nước 5 trạm; GNN mở rộng ra route units.", "Thông số đáy/bề rộng chưa đo được được đánh dấu là giả định.", "Nút trung gian dùng pseudo-target trong quá trình train; cần bổ sung quan trắc để đánh giá độc lập."]}
        pd.DataFrame({"chainage_m": chainage, "latitude": checkpoint["static_raw"][:,0], "longitude": checkpoint["static_raw"][:,1], "bottom_elevation_m": bottom, "predicted_level_m": route_pred[arrival_index, np.arange(N)], "safety_margin_m": best_margin}).to_csv(WORK / "journey_route_profile.csv", index=False)
        (WORK / "journey_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        plt.figure(figsize=(13,4)); plt.plot(chainage/1000, best_margin); plt.axhline(0, color="red", linestyle="--"); plt.xlabel("Chainage (km)"); plt.ylabel("Safety margin (m)"); plt.title("Route safety margin at selected departure"); plt.grid(True); plt.show()
        print(json.dumps({k: report[k] for k in ("status", "minimum_safety_margin_m", "bottleneck_chainage_m")}, ensure_ascii=False, indent=2))
        if IN_COLAB:
            files.download(str(WORK / "journey_report.json")); files.download(str(WORK / "journey_route_profile.csv"))
        """
    ),
]

# Notebook 02/03 use the portable v2 artifact contract shared with the backend.
# They live in a separate module to keep the already validated Notebook 01 flow stable.
try:
    from .route_colab_cells import GNN_CELLS_V2, PIPELINE_CELLS_V2
except ImportError:
    from route_colab_cells import GNN_CELLS_V2, PIPELINE_CELLS_V2

GNN_CELLS = GNN_CELLS_V2
PIPELINE_CELLS = PIPELINE_CELLS_V2

NOTEBOOK_TITLES = {
    "01_lstm_water_colab.ipynb": "# 01 — LSTM mực nước 5 trạm (Google Colab)",
    "02_route_gnn_colab.ipynb": "# 02 — GNN dự báo mực nước theo từng đơn vị tuyến (Google Colab)",
    "03_pipeline_journey_report_colab.ipynb": "# 03 — Pipeline LSTM → GNN và báo cáo hành trình (Google Colab)",
    "01_lstm_preprocess_train.ipynb": "# 01 — Tiền xử lý và train LSTM (Google Colab)",
    "02_route_graph_preprocess_train.ipynb": "# 02 — Tiền xử lý graph và train GNN (Google Colab)",
    "03_pipeline_evaluate_export.ipynb": "# 03 — Đánh giá pipeline và xuất báo cáo (Google Colab)",
}


def write(name: str, title: str, cells: list[dict]) -> None:
    path = ROOT / name
    path.write_text(
        json.dumps(notebook(NOTEBOOK_TITLES.get(name, title), cells), ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(path)


if __name__ == "__main__":
    write("01_lstm_water_colab.ipynb", "# 01 — LSTM mực nước 5 trạm (Google Colab)", LSTM_CELLS)
    write("02_route_gnn_colab.ipynb", "# 02 — GNN dự báo mực nước theo route units (Google Colab)", GNN_CELLS)
    write("03_pipeline_journey_report_colab.ipynb", "# 03 — Pipeline LSTM → GNN và báo cáo hành trình (Google Colab)", PIPELINE_CELLS)
    # Stable names used in the research workflow. Keep the shorter legacy
    # names above so existing Colab links remain valid.
    write("01_lstm_preprocess_train.ipynb", "# 01 — Tiền xử lý và train LSTM (Google Colab)", LSTM_CELLS)
    write("02_route_graph_preprocess_train.ipynb", "# 02 — Tiền xử lý graph và train GNN (Google Colab)", GNN_CELLS)
    write("03_pipeline_evaluate_export.ipynb", "# 03 — Đánh giá pipeline và xuất báo cáo (Google Colab)", PIPELINE_CELLS)
