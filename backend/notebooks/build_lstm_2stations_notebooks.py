"""Build two independent, unexecuted Colab notebooks for two-station LSTM work."""
from __future__ import annotations

import hashlib
import json
import textwrap
from pathlib import Path


def cell(kind, source):
    source = textwrap.dedent(source).strip() + "\n"
    result = {"cell_type": kind, "id": hashlib.sha256(source.encode()).hexdigest()[:12],
              "metadata": {}, "source": source.splitlines(True)}
    if kind == "code":
        result.update(execution_count=None, outputs=[])
    return result


def data_contract_source(station_order):
    count = len(station_order)
    return (f"EXPECTED_STATIONS = {station_order!r}\n"
            f"DATA_SCHEMA = 'lstm{count}_csv_v1'\n"
            f"DATA_NPZ_NAME = 'lstm{count}_preprocessed.npz'\n")


PREPROCESS_HELPERS_BODY = r'''
def normalized_name(value):
    value = str(value).strip().casefold().replace("đ", "d")
    value = "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", value)


def canonical_station(value):
    return {"chaudoc": "CHAU_DOC", "cd": "CHAU_DOC",
            "cantho": "CAN_THO", "ct": "CAN_THO",
            "tanchau": "TAN_CHAU", "tc": "TAN_CHAU",
            "vamnao": "VAM_NAO", "vn": "VAM_NAO",
            "mythuan": "MY_THUAN", "mt": "MY_THUAN"}.get(normalized_name(value))


def choose_column(frame, names, required=True):
    mapping = {normalized_name(column): column for column in frame.columns}
    for name in names:
        if normalized_name(name) in mapping:
            return mapping[normalized_name(name)]
    if required:
        raise ValueError(f"Không tìm thấy cột thuộc {names}. Các cột đang có: {list(frame.columns)}")
    return None


def parse_text_timestamps(series, naive_timezone):
    text = series.astype("string").str.strip()
    # Explicit offsets or Z must not be localized a second time.
    aware = text.str.contains(r"(?:[zZ]|[+-]\d{2}:?\d{2})$", regex=True, na=False)
    result = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns, UTC]")
    if aware.any():
        result.loc[aware] = pd.to_datetime(text.loc[aware], format="mixed", utc=True, errors="coerce").astype("datetime64[ns, UTC]")
    naive = ~aware & text.notna() & text.ne("")
    if naive.any():
        parsed = pd.to_datetime(text.loc[naive], format="mixed", errors="coerce")
        result.loc[naive] = parsed.dt.tz_localize(naive_timezone, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC").astype("datetime64[ns, UTC]")
    return result, int(naive.sum())


def normalize_source(frame, filename, config):
    frame = frame.reset_index(drop=True)
    station_column = choose_column(frame, ["station_code", "station_name", "station", "tram"])
    level_column = choose_column(frame, ["water_level", "water_level_m", "muc_nuoc", "level", "value"])
    epoch_column = choose_column(frame, ["timestamp_epoch_ms"], required=False)
    time_column = choose_column(frame, ["timestamp", "observed_at", "datetime", "date_time", "time"], required=epoch_column is None)
    station = frame[station_column].map(canonical_station)
    value = pd.to_numeric(frame[level_column], errors="coerce")
    if config["INPUT_UNIT"] not in {"m", "cm", "mm"}:
        raise ValueError("INPUT_UNIT phải là m, cm hoặc mm")
    factor = {"m": 1., "cm": .01, "mm": .001}[config["INPUT_UNIT"]]
    naive_count = 0
    mismatch = pd.Series(False, index=frame.index)
    if epoch_column is not None:
        numeric = pd.to_numeric(frame[epoch_column], errors="coerce")
        # The column explicitly says milliseconds; do not guess seconds as ms.
        numeric = numeric.where(numeric.between(0, 32_503_680_000_000))
        timestamp = pd.to_datetime(numeric, unit="ms", utc=True, errors="coerce").astype("datetime64[ns, UTC]")
        if time_column is not None:
            text_time, naive_count = parse_text_timestamps(frame[time_column], config["NAIVE_TIMESTAMP_TIMEZONE"])
            mismatch = timestamp.notna() & text_time.notna() & ((timestamp - text_time).abs() > pd.Timedelta(milliseconds=1))
    else:
        timestamp, naive_count = parse_text_timestamps(frame[time_column], config["NAIVE_TIMESTAMP_TIMEZONE"])
    finite = np.isfinite(value.to_numpy(dtype=float))
    result = pd.DataFrame({"timestamp_utc": timestamp, "station_code": station,
        "water_level_m": value * factor, "source_value": value,
        "source_unit": config["INPUT_UNIT"], "source_file": filename,
        "source_row_1based": np.arange(len(frame)) + 2,
        "timestamp_mismatch": mismatch, "value_present": finite})
    # Verify redundant station labels in the MRC export instead of silently trusting one.
    redundant_station = choose_column(frame, ["station_name"], required=False)
    station_mismatch = pd.Series(False, index=frame.index)
    if redundant_station is not None and redundant_station != station_column:
        other = frame[redundant_station].map(canonical_station)
        station_mismatch = station.notna() & other.notna() & station.ne(other)
    result["station_mismatch"] = station_mismatch
    result["range_ok"] = True
    for code in config["STATION_ORDER"]:
        bounds = config["RESEARCH_RANGE_M"].get(code)
        if bounds is not None:
            selected = result.station_code.eq(code)
            result.loc[selected, "range_ok"] = result.loc[selected, "water_level_m"].between(*bounds)
    # If the source marks an observation as missing, preserve that information.
    observed_column = choose_column(frame, ["observed_value_present"], required=False)
    if observed_column is not None:
        declared = frame[observed_column].astype("string").str.casefold().isin(["true", "1", "yes"])
        result["value_present"] &= declared
    result["base_valid"] = (result.station_code.isin(config["STATION_ORDER"]) & result.timestamp_utc.notna()
        & ~result.timestamp_mismatch & ~result.station_mismatch & result.value_present & result.range_ok)
    return result, {"file": filename, "rows": len(frame), "naive_timestamp_rows": naive_count,
        "naive_timezone_if_used": config["NAIVE_TIMESTAMP_TIMEZONE"], "epoch_ms_column": epoch_column,
        "text_timestamp_column": time_column, "station_column": station_column, "value_column": level_column}


def complete_window_starts(observed, history, horizon, lo, hi):
    width = history + horizon
    if hi - lo < width:
        return np.empty(0, dtype=np.int64)
    good = observed[lo:hi].all(axis=1).astype(np.int64)
    prefix = np.r_[0, np.cumsum(good)]
    return np.flatnonzero(prefix[width:] - prefix[:-width] == width).astype(np.int64) + lo


def preprocess_sources(frames, config):
    station_order = list(config["STATION_ORDER"])
    if station_order != EXPECTED_STATIONS:
        raise ValueError(f"Giữ thứ tự trạm {EXPECTED_STATIONS}")
    step = int(config["STEP_MINUTES"])
    if step <= 0:
        raise ValueError("STEP_MINUTES phải dương")
    history = config["HISTORY_HOURS"] * 60 / step
    horizon = config["FORECAST_HOURS"] * 60 / step
    if step <= 0 or 1440 % step or not float(history).is_integer() or not float(horizon).is_integer():
        raise ValueError("Bước thời gian phải chia hết ngày và số giờ lịch sử/dự báo")
    history, horizon = int(history), int(horizon)
    if history <= 0 or horizon <= 0:
        raise ValueError("Cửa sổ phải lớn hơn 0")
    ratios = config["SPLIT_RATIOS"]
    if len(ratios) != 3 or min(ratios) <= 0 or not np.isclose(sum(ratios), 1):
        raise ValueError("SPLIT_RATIOS phải gồm ba tỷ lệ dương, tổng bằng 1")
    normalized, file_reports = [], []
    for filename, frame in frames.items():
        part, details = normalize_source(frame, filename, config)
        normalized.append(part); file_reports.append(details)
    if not normalized:
        raise ValueError("Chưa có CSV đầu vào")
    native = pd.concat(normalized, ignore_index=True)
    keys = ["timestamp_utc", "station_code"]
    candidates = native.loc[native.timestamp_utc.notna() & native.station_code.isin(station_order) & native.value_present
                            & ~native.timestamp_mismatch & ~native.station_mismatch]
    groups = candidates.groupby(keys).water_level_m.agg(["min", "max", "size"])
    conflicting_keys = groups.index[(groups["max"] - groups["min"]) > config["DUPLICATE_TOLERANCE_M"]]
    native["conflicting_duplicate"] = pd.MultiIndex.from_frame(native[keys]).isin(conflicting_keys)
    native["base_valid"] &= ~native.conflicting_duplicate
    frequency = f"{step}min"
    native["on_grid"] = native.timestamp_utc.notna() & native.timestamp_utc.eq(native.timestamp_utc.dt.floor(frequency))
    native["eligible_on_grid"] = native.base_valid & native.on_grid
    eligible = native.loc[native.eligible_on_grid].copy()
    if set(eligible.station_code) != set(station_order):
        missing = sorted(set(station_order) - set(eligible.station_code))
        raise ValueError(f"Thiếu dữ liệu hợp lệ của trạm {missing}")
    deduplicated = eligible.drop_duplicates(keys, keep="first")
    span = native.loc[native.base_valid, "timestamp_utc"]
    coverage = deduplicated.groupby("station_code").timestamp_utc.agg(["min", "max"])
    range_mode = config.get("TIME_RANGE_MODE", "union")
    if range_mode not in {"union", "intersection"}:
        raise ValueError("TIME_RANGE_MODE phải là union hoặc intersection")
    start, end = span.min().ceil(frequency), span.max().floor(frequency)
    if range_mode == "intersection":
        start, end = coverage["min"].max(), coverage["max"].min()
    if end < start:
        raise ValueError("Các trạm không có khoảng thời gian giao nhau")
    index = pd.date_range(start, end, freq=frequency)
    if len(index) > 5_000_000:
        raise ValueError("Timeline quá lớn; kiểm tra đơn vị timestamp")
    wide = deduplicated.pivot(index="timestamp_utc", columns="station_code", values="water_level_m").reindex(index=index, columns=station_order)
    levels = wide.to_numpy(dtype=np.float32)
    observed = np.isfinite(levels)
    n = len(index)
    train_end, validation_end = int(n * ratios[0]), int(n * (ratios[0] + ratios[1]))
    split_mode = config.get("SPLIT_MODE", "ratios")
    if split_mode not in {"ratios", "dates"}:
        raise ValueError("SPLIT_MODE phải là ratios hoặc dates")
    if split_mode == "dates":
        boundaries = [pd.Timestamp(config[key]) for key in ("TRAIN_END_UTC", "VALIDATION_END_UTC")]
        if any(value.tzinfo is None for value in boundaries):
            raise ValueError("Mốc chia tập cần có múi giờ UTC rõ ràng")
        train_end, validation_end = [int(index.searchsorted(value.tz_convert("UTC"))) for value in boundaries]
    if not 0 < train_end < validation_end < n:
        raise ValueError("Không đủ dữ liệu để chia tập")
    starts = {"train": complete_window_starts(observed, history, horizon, 0, train_end),
              "validation": complete_window_starts(observed, history, horizon, train_end, validation_end),
              "test": complete_window_starts(observed, history, horizon, validation_end, n)}
    if any(len(value) == 0 for value in starts.values()):
        counts = {key: len(value) for key, value in starts.items()}
        raise ValueError(f"Số cửa sổ đủ dữ liệu {counts}. Kiểm tra mốc chia tập, khoảng thiếu và độ dài cửa sổ.")
    mean = np.nanmean(levels[:train_end].astype(np.float64), axis=0).astype(np.float32)
    scale = np.nanstd(levels[:train_end].astype(np.float64), axis=0).astype(np.float32)
    if not np.isfinite(mean).all() or not np.isfinite(scale).all() or not (scale > 0).all():
        raise ValueError("Một trạm thiếu hoặc có giá trị hằng trong train")
    payload = {"schema_version": np.asarray(DATA_SCHEMA), "station_codes": np.asarray(station_order),
        "timestamps_utc_ns": index.as_unit("ns").asi8, "levels_m": levels, "observed": observed,
        "train_mean": mean, "train_scale": scale, "train_end": np.int64(train_end),
        "validation_end": np.int64(validation_end), "input_steps": np.int64(history),
        "output_steps": np.int64(horizon), "step_minutes": np.int64(step)}
    payload.update({f"{split}_window_start": value for split, value in starts.items()})
    report = {"source_files": file_reports, "source_rows": len(native), "grid_steps": n,
        "source_rows_without_target_station": int((~native.station_code.isin(station_order)).sum()),
        "invalid_timestamp_rows": int(native.timestamp_utc.isna().sum()),
        "timestamp_mismatch_rows": int(native.timestamp_mismatch.sum()),
        "station_mismatch_rows": int(native.station_mismatch.sum()),
        "missing_value_rows": int((~native.value_present).sum()),
        "outside_research_range_rows": int((~native.range_ok & native.value_present).sum()),
        "conflicting_timestamp_station_keys": len(conflicting_keys),
        "valid_duplicate_rows_collapsed": len(eligible) - len(deduplicated),
        "valid_off_grid_rows_retained_in_audit": int((native.base_valid & ~native.on_grid).sum()),
        "observed_grid_points": dict(zip(station_order, observed.sum(axis=0).astype(int).tolist())),
        "missing_grid_points": dict(zip(station_order, (~observed).sum(axis=0).astype(int).tolist())),
        "valid_windows": {key: len(value) for key, value in starts.items()},
        "start_utc": index[0].isoformat(), "end_utc": index[-1].isoformat(),
        "time_range_mode": range_mode, "split_mode": split_mode,
        "source_station_coverage": {code: {"first_utc": row["min"].isoformat(), "last_utc": row["max"].isoformat()}
                                    for code, row in coverage.iterrows()},
        "source_rows_outside_model_period": int((native.timestamp_utc.notna() & ~native.timestamp_utc.between(index[0], index[-1])).sum()),
        "train_end_exclusive_utc": index[train_end].isoformat(),
        "validation_end_exclusive_utc": index[validation_end].isoformat(),
        "interpolated_source_values": 0, "scaler_fit": "observed training partition only",
        "vertical_datum": "not_verified; endpoint forecast targets remain in their source gauge datums"}
    return payload, native, wide, report
'''


TRAINING_DATA_HELPERS_BODY = r'''
def file_sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load_processed_bundle(archive_path, destination):
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) > 256 or sum(item.file_size for item in entries) > 2 * 1024**3:
            raise ValueError("Gói vượt giới hạn kích thước/số tệp")
        names = []
        for item in entries:
            name = item.filename.replace("\\", "/")
            relative = PurePosixPath(name)
            if relative.is_absolute() or ".." in relative.parts or ":" in name or stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError("Gói ZIP chứa đường dẫn không an toàn")
            if item.file_size > 512 * 1024**2 or name in names:
                raise ValueError("Tệp quá lớn hoặc trùng trong ZIP")
            names.append(name)
        if "manifest.json" not in names or DATA_NPZ_NAME not in names:
            raise ValueError("Upload đúng gói preprocessed từ notebook 01 tương ứng")
        manifest_bytes = archive.read("manifest.json")
        if len(manifest_bytes) > 2_000_000:
            raise ValueError("Manifest quá lớn")
        manifest = json.loads(manifest_bytes)
        if manifest.get("schema_version") != DATA_SCHEMA:
            raise ValueError("Schema bộ dữ liệu không được hỗ trợ")
        if set(manifest["files"]) != set(name for name in names if not name.endswith("/") and name != "manifest.json"):
            raise ValueError("Danh mục tệp không khớp manifest")
        for name, expected in manifest["files"].items():
            content = archive.read(name)
            if hashlib.sha256(content).hexdigest() != expected["sha256"] or len(content) != expected["bytes"]:
                raise ValueError(f"Checksum/kích thước không khớp: {name}")
            target = destination.joinpath(*PurePosixPath(name).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        (destination / "manifest.json").write_bytes(manifest_bytes)
    with np.load(destination / DATA_NPZ_NAME, allow_pickle=False) as archive:
        data = {key: archive[key].copy() for key in archive.files}
    validate_training_data(data, manifest)
    return data, manifest


def validate_training_data(data, manifest):
    required = {"schema_version", "station_codes", "timestamps_utc_ns", "levels_m", "observed",
                "train_mean", "train_scale", "train_end", "validation_end", "input_steps", "output_steps", "step_minutes",
                "train_window_start", "validation_window_start", "test_window_start"}
    if not required.issubset(data) or any(value.dtype.kind == "O" for value in data.values()):
        raise ValueError("Thiếu tensor bắt buộc hoặc có object/pickle")
    if str(data["schema_version"]) != DATA_SCHEMA or data["station_codes"].tolist() != EXPECTED_STATIONS:
        raise ValueError("Sai schema/thứ tự trạm")
    levels, observed = data["levels_m"], data["observed"]
    station_count = len(EXPECTED_STATIONS)
    if levels.ndim != 2 or levels.shape[1] != station_count or observed.dtype != np.bool_ or observed.shape != levels.shape:
        raise ValueError("Sai shape hoặc kiểu dữ liệu mực nước/mask")
    if not np.array_equal(observed, np.isfinite(levels)):
        raise ValueError("Mask không khớp giá trị có thật; không chấp nhận điền số giả")
    n = len(levels)
    train_end, val_end = int(data["train_end"]), int(data["validation_end"])
    h, f, step = int(data["input_steps"]), int(data["output_steps"]), int(data["step_minutes"])
    if not (0 < train_end < val_end < n and h > 0 and f > 0 and step > 0):
        raise ValueError("Sai ranh giới hoặc độ dài cửa sổ")
    timestamps = data["timestamps_utc_ns"]
    if timestamps.shape != (n,) or timestamps.dtype.kind not in "iu" or not (np.diff(timestamps) == step * 60_000_000_000).all():
        raise ValueError("Timeline không đều hoặc sai đơn vị nanosecond UTC")
    if manifest["station_order"] != data["station_codes"].tolist() or manifest["input_shape"] != [h, station_count] or manifest["target_shape"] != [f, station_count] or manifest["step_minutes"] != step:
        raise ValueError("Contract JSON không khớp NPZ")
    for key in ("train_mean", "train_scale"):
        if data[key].shape != (station_count,) or not np.isfinite(data[key]).all():
            raise ValueError("Scaler không hợp lệ")
    if not (data["train_scale"] > 0).all():
        raise ValueError("Scale phải dương")
    mean = np.nanmean(levels[:train_end].astype(np.float64), axis=0)
    scale = np.nanstd(levels[:train_end].astype(np.float64), axis=0)
    if not np.allclose(mean, data["train_mean"], atol=1e-6, rtol=1e-6) or not np.allclose(scale, data["train_scale"], atol=1e-6, rtol=1e-6):
        raise ValueError("Scaler không khớp train-only; không huấn luyện")
    prefix = np.r_[0, np.cumsum(observed.all(axis=1).astype(np.int64))]
    for split, lo, hi in [("train", 0, train_end), ("validation", train_end, val_end), ("test", val_end, n)]:
        starts = data[f"{split}_window_start"]
        if starts.ndim != 1 or starts.dtype.kind not in "iu" or not len(starts) or (np.diff(starts) <= 0).any():
            raise ValueError(f"Chỉ số cửa sổ không hợp lệ: {split}")
        if starts.min() < lo or starts.max() + h + f > hi or not (prefix[starts + h + f] - prefix[starts] == h + f).all():
            raise ValueError(f"Cửa sổ vượt ranh giới tập hoặc chứa thiếu dữ liệu: {split}")
    return True
'''


PREPROCESS_HELPERS = data_contract_source(["CHAU_DOC", "CAN_THO"]) + PREPROCESS_HELPERS_BODY
TRAINING_DATA_HELPERS = data_contract_source(["CHAU_DOC", "CAN_THO"]) + TRAINING_DATA_HELPERS_BODY


PREPROCESS = [
    cell("markdown", """
    # 01 — Tiền xử lý CSV mực nước Châu Đốc và Cần Thơ

    Chạy notebook này trước trên Google Colab. Upload **một CSV gộp hoặc hai CSV riêng**
    vừa tải từ MRC. Đầu ra `preprocessed_2stations.zip` dùng cho notebook 02.

    Mặc định: 15 phút, lịch sử 72 giờ **[288,2]**, dự báo 24 giờ **[96,2]**;
    thứ tự luôn là **CHAU_DOC, CAN_THO**. Giữ khoảng trống và điểm ngoài lưới trong
    hồ sơ kiểm tra; chỉ dùng cửa sổ có đủ quan trắc ở cả hai trạm. Không nội suy
    mực nước giữa trạm trong notebook tiền xử lý này.

    Các ô mã dưới đây được lưu **chưa chạy**, không có kết quả tính sẵn.
    """),
    cell("code", """
    import io, json, hashlib, re, unicodedata, zipfile
    from pathlib import Path
    from datetime import datetime, timezone
    import numpy as np
    import pandas as pd
    import matplotlib.pyplot as plt
    from IPython.display import display

    try:
        from google.colab import files
        IN_COLAB = True
    except ImportError:
        files = None
        IN_COLAB = False
    WORK = Path('/content/lstm2_preprocess') if IN_COLAB else Path.cwd() / 'lstm2_preprocess'
    WORK.mkdir(parents=True, exist_ok=True)
    print('Thư mục đầu ra:', WORK)
    """),
    cell("markdown", """
    ## Cấu hình

    CSV MRC đã cung cấp có đơn vị **m**, timestamp có offset UTC và cột
    `timestamp_epoch_ms`; notebook kiểm tra hai cột thời gian khớp nhau.
    `NAIVE_TIMESTAMP_TIMEZONE` chỉ áp dụng cho CSV không có offset (mặc định UTC;
    đổi thành `Asia/Ho_Chi_Minh` nếu CSV thực sự ghi giờ Việt Nam).
    Khoảng [-5,6] m là **QC nghiên cứu có thể chỉnh**, không phải ngưỡng chính thức.
    Chia tập theo toàn timeline 70/15/15; scaler chỉ học từ phần train.
    """),
    cell("code", """
    CONFIG = {
        'STATION_ORDER': ['CHAU_DOC', 'CAN_THO'],
        'INPUT_UNIT': 'm',
        'NAIVE_TIMESTAMP_TIMEZONE': 'UTC',
        'STEP_MINUTES': 15,
        'HISTORY_HOURS': 72,
        'FORECAST_HOURS': 24,
        'SPLIT_RATIOS': [0.70, 0.15, 0.15],
        'RESEARCH_RANGE_M': {'CHAU_DOC': [-5.0, 6.0], 'CAN_THO': [-5.0, 6.0]},
        'DUPLICATE_TOLERANCE_M': 1e-6,
        'INCLUDE_RAW_CSV_IN_EXPORT': True,
    }
    # Khi chạy ngoài Colab, điền đường dẫn CSV tại đây.
    LOCAL_CSV_PATHS = []
    print(json.dumps(CONFIG, ensure_ascii=False, indent=2))
    """),
    cell("markdown", """
    ## Upload CSV

    Các cột tối thiểu: `timestamp`, `station_name` (hoặc `station_code`),
    `water_level`. Chấp nhận tên trạm có dấu/không dấu hoặc mã CHAU_DOC/CAN_THO.
    Timestamp milliseconds gốc được ưu tiên nếu có. Các cột bổ sung trong CSV MRC
    được giữ trong bản CSV gốc của gói xuất; không trở thành feature huấn luyện.
    """),
    cell("code", """
    if IN_COLAB:
        uploaded = files.upload()
        INPUT_BYTES = {Path(name).name: content for name, content in uploaded.items() if name.lower().endswith('.csv')}
    else:
        INPUT_BYTES = {Path(path).name: Path(path).read_bytes() for path in LOCAL_CSV_PATHS}
    if not INPUT_BYTES:
        raise ValueError('Upload ít nhất một tệp CSV có dữ liệu hai trạm.')
    FRAMES = {name: pd.read_csv(io.BytesIO(content), encoding='utf-8-sig') for name, content in INPUT_BYTES.items()}
    SOURCE_FILES = [{'file': name, 'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()}
                    for name, content in INPUT_BYTES.items()]
    display(pd.DataFrame(SOURCE_FILES))
    for name, frame in FRAMES.items():
        print(name, frame.shape)
        display(frame.head(3))
    """),
    cell("markdown", """
    ## Làm sạch và tạo timeline

    Bản ghi lỗi thời gian, sai nhãn trạm, thiếu số hoặc ngoài khoảng QC được gắn cờ.
    Bản ghi trùng cùng giá trị được gộp; nếu cùng thời gian/trạm có giá trị mâu thuẫn,
    toàn bộ nhãn tại khóa đó bị loại khỏi huấn luyện. Không lấy trung bình để che mâu thuẫn.
    Chỉ các mốc trùng chính xác lưới thời gian được dùng; không làm tròn timestamp.
    """),
    cell("code", PREPROCESS_HELPERS),
    cell("code", """
    DATA, OBSERVATION_AUDIT, GRID, QUALITY = preprocess_sources(FRAMES, CONFIG)
    display(pd.DataFrame({'trạm': CONFIG['STATION_ORDER'],
        'quan_trắc_hợp_lệ': list(QUALITY['observed_grid_points'].values()),
        'mốc_thiếu': list(QUALITY['missing_grid_points'].values()),
        'train_mean_m': DATA['train_mean'], 'train_std_m': DATA['train_scale']}))
    print(json.dumps(QUALITY, ensure_ascii=False, indent=2))
    """),
    cell("code", """
    # Chỉ vẽ 7 ngày cuối để xem dữ liệu; không thay đổi/sampling dữ liệu huấn luyện.
    recent = GRID.loc[GRID.index >= GRID.index.max() - pd.Timedelta(days=7)]
    fig, axes = plt.subplots(2, 1, figsize=(13, 6), sharex=True)
    for column, code in enumerate(CONFIG['STATION_ORDER']):
        axes[column].plot(recent.index.tz_convert('Asia/Ho_Chi_Minh'), recent[code], lw=0.8)
        axes[column].set_ylabel(f'{code} (m)')
        axes[column].grid(alpha=0.25)
    axes[-1].set_xlabel('Thời gian Việt Nam (UTC+7)')
    fig.suptitle('Quan trắc hai trạm — khoảng trống giữ nguyên')
    fig.tight_layout()
    plt.show()
    """),
    cell("markdown", """
    ## Xuất gói cho notebook 02

    NPZ lưu timeline và chỉ số cửa sổ, không lặp toàn bộ X/y ra đĩa.
    Gói có checksum SHA-256 cho mọi tệp. Notebook huấn luyện kiểm tra lại mask,
    scaler, bước thời gian, thứ tự trạm và ranh giới train/validation/test.
    """),
    cell("code", """
    EXPORT = WORK / 'preprocessed_2stations'
    EXPORT.mkdir(exist_ok=True)
    np.savez_compressed(EXPORT / 'lstm2_preprocessed.npz', **DATA)
    OBSERVATION_AUDIT.to_csv(EXPORT / 'observation_audit.csv.gz', index=False)
    grid_output = GRID.reset_index(names='timestamp_utc')
    for column, code in enumerate(CONFIG['STATION_ORDER']):
        grid_output[f'observed_{code}'] = DATA['observed'][:, column]
    grid_output.to_csv(EXPORT / 'water_levels_grid.csv.gz', index=False)
    (EXPORT / 'quality_report.json').write_text(json.dumps(QUALITY, ensure_ascii=False, indent=2), encoding='utf-8')
    (EXPORT / 'preprocess_config.json').write_text(json.dumps(CONFIG, ensure_ascii=False, indent=2), encoding='utf-8')
    scaler = {'station_order': CONFIG['STATION_ORDER'], 'mean_m': DATA['train_mean'].tolist(),
              'scale_m': DATA['train_scale'].tolist(), 'fit_partition': 'train_observed_only'}
    (EXPORT / 'scaler.json').write_text(json.dumps(scaler, indent=2), encoding='utf-8')
    expected_names = ['lstm2_preprocessed.npz', 'observation_audit.csv.gz', 'water_levels_grid.csv.gz',
                      'quality_report.json', 'preprocess_config.json', 'scaler.json']
    if CONFIG['INCLUDE_RAW_CSV_IN_EXPORT']:
        (EXPORT / 'raw').mkdir(exist_ok=True)
        for name, content in INPUT_BYTES.items():
            (EXPORT / 'raw' / name).write_bytes(content)
            expected_names.append(f'raw/{name}')
    inventory = {}
    for name in expected_names:
        content = (EXPORT / name).read_bytes()
        inventory[name] = {'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()}
    manifest = {'schema_version': 'lstm2_csv_v1', 'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'station_order': CONFIG['STATION_ORDER'], 'unit': 'm', 'timezone': 'UTC',
        'input_shape': [int(DATA['input_steps']), 2], 'target_shape': [int(DATA['output_steps']), 2],
        'step_minutes': int(DATA['step_minutes']), 'grid_steps': len(DATA['levels_m']),
        'source_files': SOURCE_FILES, 'valid_windows': QUALITY['valid_windows'],
        'vertical_datum_verified': False, 'source_observations_interpolated': 0, 'files': inventory}
    (EXPORT / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    PACKAGE = WORK / 'preprocessed_2stations.zip'
    with zipfile.ZipFile(PACKAGE, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in expected_names + ['manifest.json']:
            archive.write(EXPORT / name, name)
    with zipfile.ZipFile(PACKAGE) as archive:
        assert archive.testzip() is None
    print('Đã xuất:', PACKAGE, '| số cửa sổ:', QUALITY['valid_windows'])
    if IN_COLAB:
        files.download(str(PACKAGE))
    """),
    cell("markdown", """
    **Bước tiếp theo:** mở notebook 02, upload `preprocessed_2stations.zip`.
    Giữ tệp ZIP này cùng CSV nguồn để truy xuất dữ liệu đã dùng. Không cần chạy
    notebook 01 lại trong phiên huấn luyện nếu gói dữ liệu không thay đổi.
    """),
]


TRAINING = [
    cell("markdown", """
    # 02 — Huấn luyện LSTM mực nước hai trạm

    Đầu vào: **preprocessed_2stations.zip** từ notebook 01.
    Dự báo trực tiếp 24 giờ tại **CHAU_DOC, CAN_THO** từ 72 giờ lịch sử hai trạm.
    Các ô được lưu **chưa chạy**, không có trọng số hoặc kết quả huấn luyện sẵn.

    **Huấn luyện mặc định tắt.** Kiểm tra dữ liệu/cấu hình trước; chỉ đổi
    `RUN_TRAINING = True` khi muốn bắt đầu. Trên Colab bật **Runtime → Change runtime
    type → T4 GPU**. Khi tắt, notebook không import TensorFlow hoặc khởi chạy fit.
    """),
    cell("code", """
    import json, hashlib, zipfile, stat, platform, time
    from pathlib import Path, PurePosixPath
    from datetime import datetime, timezone
    import numpy as np
    import pandas as pd
    from IPython.display import display

    RUN_TRAINING = False
    REQUIRE_GPU = True
    SEED = 20261120
    BATCH_SIZE = 128
    MAX_EPOCHS = 100
    LEARNING_RATE = 1e-3
    TRAIN_STRIDE = 4       # mỗi 4 cửa sổ hợp lệ: giảm lặp mẫu; chỉ áp dụng train
    EARLY_STOP_PATIENCE = 12
    LOCAL_PREPROCESSED_ZIP = ''
    try:
        from google.colab import files
        IN_COLAB = True
    except ImportError:
        files = None
        IN_COLAB = False
    WORK = Path('/content/lstm2_training') if IN_COLAB else Path.cwd() / 'lstm2_training'
    WORK.mkdir(parents=True, exist_ok=True)
    print('RUN_TRAINING =', RUN_TRAINING)
    """),
    cell("markdown", """
    ## Upload và kiểm tra gói đã xử lý

    Notebook này nhận ZIP từ notebook 01, không nhận CSV trực tiếp. SHA-256 bảo vệ
    tính toàn vẹn tệp, không xác nhận độ chính xác của nguồn quan trắc.
    Không gộp thời kỳ, không nội suy lấp khoảng trống và không fit lại scaler.
    """),
    cell("code", TRAINING_DATA_HELPERS),
    cell("code", """
    if IN_COLAB:
        uploaded = files.upload()
        candidates = [(Path(name).name, content) for name, content in uploaded.items() if name.lower().endswith('.zip')]
        if len(candidates) != 1:
            raise ValueError('Upload đúng một preprocessed_2stations.zip từ notebook 01.')
        name, content = candidates[0]
        INPUT_ZIP = WORK / name
        INPUT_ZIP.write_bytes(content)
    else:
        INPUT_ZIP = Path(LOCAL_PREPROCESSED_ZIP)
        if not LOCAL_PREPROCESSED_ZIP or not INPUT_ZIP.is_file():
            raise ValueError('Điền LOCAL_PREPROCESSED_ZIP.')
    DATA, SOURCE_MANIFEST = load_processed_bundle(INPUT_ZIP, WORK / 'input')
    H, F, STEP = int(DATA['input_steps']), int(DATA['output_steps']), int(DATA['step_minutes'])
    STATIONS = DATA['station_codes'].tolist()
    print('Dữ liệu hợp lệ:', DATA['levels_m'].shape, '| X:', (H, 2), '| y:', (F, 2), '| phút:', STEP)
    print('Thứ tự trạm:', STATIONS)
    display(pd.DataFrame({'station': STATIONS, 'train_mean_m': DATA['train_mean'], 'train_std_m': DATA['train_scale']}))
    display(pd.DataFrame([{'split': split, 'complete_windows': len(DATA[f'{split}_window_start'])}
                          for split in ['train', 'validation', 'test']]))
    """),
    cell("markdown", """
    ## TensorFlow và GPU

    Colab thường có sẵn TensorFlow. Ngoài Colab, cài môi trường tương thích trước
    khi bật huấn luyện: `pip install tensorflow numpy pandas matplotlib`.
    Đặt seed và giữ float32; mô hình không dùng lớp tùy biến.
    """),
    cell("code", """
    tf = None
    if RUN_TRAINING:
        import tensorflow as tf
        tf.keras.utils.set_random_seed(SEED)
        try:
            tf.config.experimental.enable_op_determinism()
        except (AttributeError, RuntimeError):
            pass
        GPUS = tf.config.list_physical_devices('GPU')
        if REQUIRE_GPU and not GPUS:
            raise RuntimeError('Chưa có GPU. Bật T4 GPU trên Colab hoặc chủ động đặt REQUIRE_GPU=False để chạy CPU.')
        for gpu in GPUS:
            try:
                tf.config.experimental.set_memory_growth(gpu, True)
            except RuntimeError:
                pass
        print('TensorFlow:', tf.__version__, '| GPU:', GPUS)
    else:
        print('Đang tắt huấn luyện; chưa nạp TensorFlow hoặc cấp phát model/GPU.')
    """),
    cell("code", """
    def make_tf_dataset(starts, training=False):
        normalized = (DATA['levels_m'] - DATA['train_mean']) / DATA['train_scale']
        tensor = tf.constant(normalized, dtype=tf.float32)
        ds = tf.data.Dataset.from_tensor_slices(np.asarray(starts, dtype=np.int64))
        if training:
            ds = ds.shuffle(min(len(starts), 10000), seed=SEED, reshuffle_each_iteration=True)
        def select_window(start):
            x = tf.gather(tensor, tf.range(start, start + H))
            y = tf.gather(tensor, tf.range(start + H, start + H + F))
            return tf.ensure_shape(x, (H, 2)), tf.ensure_shape(y, (F, 2))
        return ds.map(select_window, num_parallel_calls=tf.data.AUTOTUNE).batch(BATCH_SIZE).prefetch(tf.data.AUTOTUNE)

    def build_lstm_model():
        model = tf.keras.Sequential([
            tf.keras.layers.Input(shape=(H, 2)),
            tf.keras.layers.LSTM(64, return_sequences=True),
            tf.keras.layers.Dropout(0.1),
            tf.keras.layers.LSTM(32),
            tf.keras.layers.Dense(64, activation='relu'),
            tf.keras.layers.Dropout(0.1),
            tf.keras.layers.Dense(F * 2),
            tf.keras.layers.Reshape((F, 2)),
        ], name='lstm_water_2stations')
        model.compile(optimizer=tf.keras.optimizers.Adam(learning_rate=LEARNING_RATE, clipnorm=1.0),
                      loss='mse', metrics=['mae'])
        return model
    """),
    cell("markdown", """
    ## Huấn luyện — chỉ chạy khi RUN_TRAINING=True

    Train có thể lấy thưa cửa sổ để giảm mẫu lặp. Validation/test lấy thưa tối thiểu
    bằng chiều dài dự báo, nên các khoảng mục tiêu không chồng nhau. Ranh giới tập
    đã được kiểm tra trước đó. Checkpoint/early stopping chỉ dựa vào validation;
    test dùng một lần sau khi đã chọn checkpoint tốt nhất.
    """),
    cell("code", """
    TRAINING_STATE = None
    if RUN_TRAINING:
        if not isinstance(TRAIN_STRIDE, int) or TRAIN_STRIDE < 1 or BATCH_SIZE < 1 or MAX_EPOCHS < 1:
            raise ValueError('Stride, batch và epochs phải dương.')
        TRAIN_STARTS = DATA['train_window_start'][::TRAIN_STRIDE]
        VALIDATION_STARTS = DATA['validation_window_start'][::F]
        TEST_STARTS = DATA['test_window_start'][::F]
        train_ds = make_tf_dataset(TRAIN_STARTS, training=True)
        validation_ds = make_tf_dataset(VALIDATION_STARTS)
        model = build_lstm_model()
        model.summary()
        RUN_DIR = WORK / 'runs' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
        RUN_DIR.mkdir(parents=True, exist_ok=False)
        BEST_PATH = RUN_DIR / 'best_lstm_2stations.keras'
        callbacks = [
            tf.keras.callbacks.ModelCheckpoint(str(BEST_PATH), monitor='val_loss', save_best_only=True),
            tf.keras.callbacks.EarlyStopping(monitor='val_loss', patience=EARLY_STOP_PATIENCE, restore_best_weights=True),
            tf.keras.callbacks.ReduceLROnPlateau(monitor='val_loss', factor=.5, patience=5, min_lr=1e-5),
            tf.keras.callbacks.CSVLogger(str(RUN_DIR / 'training_history.csv')),
            tf.keras.callbacks.TerminateOnNaN(),
        ]
        started = time.perf_counter()
        history = model.fit(train_ds, validation_data=validation_ds, epochs=MAX_EPOCHS, callbacks=callbacks, verbose=1)
        if not BEST_PATH.is_file() or not np.isfinite(history.history.get('val_loss', [])).any():
            raise RuntimeError('Không có checkpoint hợp lệ của lượt chạy này; kiểm tra loss và dữ liệu.')
        model = tf.keras.models.load_model(BEST_PATH)
        TRAINING_STATE = {'model': model, 'history': history.history,
            'seconds': time.perf_counter() - started, 'best_path': BEST_PATH,
            'train_windows_used': len(TRAIN_STARTS), 'validation_windows_used': len(VALIDATION_STARTS)}
    else:
        print('Chưa chạy model.fit. Đổi RUN_TRAINING=True ở ô cấu hình rồi chạy lại khi sẵn sàng.')
    """),
    cell("code", """
    def regression_metrics(actual, predicted):
        actual, predicted = np.asarray(actual, dtype=np.float64), np.asarray(predicted, dtype=np.float64)
        if actual.shape != predicted.shape or not np.isfinite(actual).all() or not np.isfinite(predicted).all():
            raise ValueError('Dữ liệu đánh giá thiếu hoặc sai shape.')
        error = predicted - actual
        denominator = float(np.sum((actual - actual.mean())**2))
        return {'mae_m': float(np.mean(np.abs(error))), 'rmse_m': float(np.sqrt(np.mean(error**2))),
                'r2': None if denominator == 0 else float(1 - np.sum(error**2) / denominator)}

    EVALUATION_STATE = None
    if TRAINING_STATE is not None:
        model = TRAINING_STATE['model']
        test_ds = make_tf_dataset(TEST_STARTS)
        predicted_z = model.predict(test_ds.map(lambda x, y: x), verbose=1)
        predicted = predicted_z * DATA['train_scale'] + DATA['train_mean']
        target_index = TEST_STARTS[:, None] + H + np.arange(F)
        actual = DATA['levels_m'][target_index]
        persistence = np.repeat(DATA['levels_m'][TEST_STARTS + H - 1, None, :], F, axis=1)
        methods = {'LSTM': predicted, 'Persistence': persistence}
        daily_steps = 1440 // STEP
        if H >= daily_steps:
            previous_day_index = TEST_STARTS[:, None] + H - daily_steps + np.arange(F) % daily_steps
            methods['Seasonal24h'] = DATA['levels_m'][previous_day_index]
        rows = []
        for method, forecast in methods.items():
            for column, station in enumerate(STATIONS):
                rows.append({'method': method, 'station': station, 'horizon': 'all',
                             **regression_metrics(actual[:, :, column], forecast[:, :, column])})
                for hours in [1, 3, 6, 12, 24]:
                    step_index = hours * 60 / STEP
                    if float(step_index).is_integer() and 1 <= step_index <= F:
                        k = int(step_index) - 1
                        rows.append({'method': method, 'station': station, 'horizon': f'{hours}h',
                                     **regression_metrics(actual[:, k, column], forecast[:, k, column])})
        METRICS = pd.DataFrame(rows)
        display(METRICS)
        METRICS.to_csv(RUN_DIR / 'test_metrics.csv', index=False)
        EVALUATION_STATE = {'actual': actual, 'predicted': predicted, 'metrics': rows,
            'target_index': target_index, 'methods': list(methods), 'test_windows': len(TEST_STARTS)}
        np.savez_compressed(RUN_DIR / 'test_predictions.npz', actual_m=actual, prediction_m=predicted,
            forecast_origin_utc_ns=DATA['timestamps_utc_ns'][TEST_STARTS + H - 1],
            target_timestamps_utc_ns=DATA['timestamps_utc_ns'][target_index], station_codes=np.asarray(STATIONS))
    else:
        print('Chưa có checkpoint, chưa đánh giá test hoặc sinh dự báo.')
    """),
    cell("code", """
    if EVALUATION_STATE is not None:
        import matplotlib.pyplot as plt
        timestamps = pd.to_datetime(DATA['timestamps_utc_ns'][EVALUATION_STATE['target_index'][0]], utc=True).tz_convert('Asia/Ho_Chi_Minh')
        fig, axes = plt.subplots(2, 1, figsize=(13, 6), sharex=True)
        for column, station in enumerate(STATIONS):
            axes[column].plot(timestamps, EVALUATION_STATE['actual'][0, :, column], label='Quan trắc')
            axes[column].plot(timestamps, EVALUATION_STATE['predicted'][0, :, column], label='LSTM')
            axes[column].set_ylabel(station + ' (m)')
            axes[column].grid(alpha=.25); axes[column].legend()
        axes[-1].set_xlabel('Giờ Việt Nam (UTC+7)')
        fig.suptitle('Cửa sổ test đầu tiên — dự báo hai trạm')
        fig.tight_layout(); plt.show()
    """),
    cell("markdown", """
    ## Xuất model sau khi huấn luyện

    Gói gồm checkpoint `.keras`, scaler theo trạm, contract dữ liệu, metrics,
    dự báo test và lịch sử loss. Đây là model **hai trạm**; runtime năm trạm hiện
    tại của ứng dụng cần adapter riêng trước khi dùng gói này.
    Mô hình này dự báo tại hai trạm; chưa huấn luyện hoặc tạo nhãn mực nước giữa dòng.
    """),
    cell("code", """
    if TRAINING_STATE is not None and EVALUATION_STATE is not None:
        package_files = ['best_lstm_2stations.keras', 'training_history.csv', 'test_metrics.csv', 'test_predictions.npz']
        scaler = {'station_order': STATIONS, 'mean_m': DATA['train_mean'].tolist(),
                  'scale_m': DATA['train_scale'].tolist(), 'fit_partition': 'train_observed_only'}
        (RUN_DIR / 'scaler.json').write_text(json.dumps(scaler, indent=2), encoding='utf-8')
        (RUN_DIR / 'source_data_manifest.json').write_text(json.dumps(SOURCE_MANIFEST, ensure_ascii=False, indent=2), encoding='utf-8')
        package_files += ['scaler.json', 'source_data_manifest.json']
        contract = {'schema_version': 'lstm2_model_v1', 'station_order': STATIONS, 'unit': 'm',
            'input_shape': [H, 2], 'output_shape': [F, 2], 'step_minutes': STEP,
            'tensorflow_version': tf.__version__, 'python_version': platform.python_version(), 'seed': SEED,
            'max_epochs': MAX_EPOCHS, 'epochs_completed': len(TRAINING_STATE['history']['loss']),
            'best_epoch_1based': int(np.argmin(TRAINING_STATE['history']['val_loss'])) + 1,
            'learning_rate_initial': LEARNING_RATE, 'batch_size': BATCH_SIZE, 'train_stride': TRAIN_STRIDE,
            'train_windows_used': TRAINING_STATE['train_windows_used'],
            'validation_windows_used': TRAINING_STATE['validation_windows_used'], 'test_windows': EVALUATION_STATE['test_windows'],
            'training_seconds': TRAINING_STATE['seconds'], 'source_preprocessed_zip_sha256': file_sha256(INPUT_ZIP),
            'created_at_utc': datetime.now(timezone.utc).isoformat(), 'vertical_datum_verified': False,
            'files': {name: {'bytes': (RUN_DIR / name).stat().st_size, 'sha256': file_sha256(RUN_DIR / name)} for name in package_files}}
        (RUN_DIR / 'model_manifest.json').write_text(json.dumps(contract, ensure_ascii=False, indent=2), encoding='utf-8')
        MODEL_ZIP = RUN_DIR / 'lstm_2stations_model.zip'
        with zipfile.ZipFile(MODEL_ZIP, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name in package_files + ['model_manifest.json']:
                archive.write(RUN_DIR / name, name)
        with zipfile.ZipFile(MODEL_ZIP) as archive:
            assert archive.testzip() is None
        print('Đã xuất:', MODEL_ZIP)
        if IN_COLAB:
            files.download(str(MODEL_ZIP))
    else:
        print('Chưa huấn luyện: không xuất gói model hoặc trọng số giả.')
    """),
]


def build():
    root = Path(__file__).resolve().parent
    for name, cells, gpu in [("01_preprocess_2stations_csv.ipynb", PREPROCESS, False),
                             ("02_train_lstm_2stations.ipynb", TRAINING, True)]:
        metadata = {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                    "language_info": {"name": "python"}, "colab": {"name": name, "provenance": []}}
        if gpu:
            metadata["accelerator"] = "GPU"
        notebook = {"nbformat": 4, "nbformat_minor": 5, "metadata": metadata, "cells": cells}
        (root / name).write_text(json.dumps(notebook, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(name, len(cells), "cells; all unexecuted")


if __name__ == "__main__":
    build()
