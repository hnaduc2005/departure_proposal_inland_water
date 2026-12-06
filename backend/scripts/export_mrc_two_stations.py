"""Export every native MRC point; no interpolation, rounding or 15-minute resampling."""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

NAMES = {"CHAU_DOC": "ChauDoc", "CAN_THO": "CanTho"}


def read_native(path: Path, code: str) -> tuple[pd.DataFrame, dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if len(payload.get("series", [])) != 1:
        raise ValueError("Unexpected number of source series; inspect before choosing a water-level series")
    axis = payload["yAxis"][0]
    if axis.get("id") != "waterlevel" or axis.get("labels", {}).get("format") != "{value} m":
        raise ValueError("Source water-level unit is not verified as metres")
    series = payload["series"][0]
    data = pd.DataFrame(series["data"], columns=["timestamp_epoch_ms", "water_level"])
    data.insert(0, "source_record_index", np.arange(len(data)))
    utc = pd.to_datetime(data.timestamp_epoch_ms, unit="ms", utc=True)
    data["timestamp"] = utc
    data["timestamp_local"] = utc.dt.tz_convert("Asia/Ho_Chi_Minh")
    data["station_name"], data["station_code"] = NAMES[code], code
    data["water_level"] = pd.to_numeric(data.water_level, errors="coerce")
    data["observed_value_present"] = np.isfinite(data.water_level)
    data["source"] = "MRC_API_highcharts"
    data = data.sort_values(["timestamp", "source_record_index"], kind="stable")
    deltas = data.timestamp_epoch_ms.drop_duplicates().sort_values().diff().dropna()
    counts = deltas.value_counts().sort_values(ascending=False)
    duplicate_conflicts = data.groupby("timestamp").water_level.nunique(dropna=True)
    stats = {"station_code": code, "series_name": series["name"], "unit": "m",
        "records": len(data), "valid_values": int(data.observed_value_present.sum()),
        "null_or_nonfinite_values": int((~data.observed_value_present).sum()),
        "first_timestamp_utc": data.timestamp.min().isoformat(), "last_timestamp_utc": data.timestamp.max().isoformat(),
        "first_timestamp_vietnam": data.timestamp_local.min().isoformat(), "last_timestamp_vietnam": data.timestamp_local.max().isoformat(),
        "duplicate_timestamps": int(data.timestamp.duplicated().sum()),
        "conflicting_timestamps": int((duplicate_conflicts > 1).sum()),
        "dominant_step_minutes": float(counts.index[0] / 60_000) if len(counts) else None,
        "step_histogram_top10": [{"minutes": float(delta / 60_000), "count": int(count)} for delta, count in counts.head(10).items()],
        "largest_gap_hours": float(deltas.max() / 3_600_000) if len(deltas) else None,
        "interpolated_values_created": 0, "vertical_datum": "not_declared_in_API_response"}
    return data, stats


def export(root: Path):
    frames, reports = [], []
    for code in NAMES:
        frame, report = read_native(root / "raw" / f"{code.lower()}.json", code)
        frame.to_csv(root / f"{code.lower()}_20180425_20261120.csv", index=False)
        frames.append(frame)
        reports.append(report)
    combined = pd.concat(frames, ignore_index=True).sort_values(["timestamp", "station_code"], kind="stable")
    combined.to_csv(root / "water_levels_2stations_20180425_20261120.csv", index=False)
    combined.to_parquet(root / "water_levels_2stations_20180425_20261120.parquet", index=False)
    (root / "data_quality.json").write_text(json.dumps({"sources": reports, "combined_records": len(combined)}, ensure_ascii=False, indent=2), encoding="utf-8")
    (root / "README_VI.md").write_text("""# Mực nước MRC: Châu Đốc và Cần Thơ

Tải lại trực tiếp từ hai API người dùng cung cấp. Khoảng yêu cầu: 2018-04-25
00:00:00 UTC đến 2026-11-20 00:00:00 UTC. Thời điểm quan trắc thực tế cuối cùng
được ghi trong `data_quality.json`; không tạo số liệu sau thời điểm nguồn có dữ liệu.

- `raw/chau_doc.json`, `raw/can_tho.json`: phản hồi JSON nguyên bản.
- Hai CSV mang tên trạm: toàn bộ bản ghi từng trạm, giữ giá trị nguồn.
- `water_levels_2stations_20180425_20261120.csv` và `.parquet`: gộp hai trạm dạng long.
- `timestamp`: thời gian UTC, có offset +00:00; `timestamp_local`: giờ Việt Nam +07:00.
- `timestamp_epoch_ms`: timestamp gốc từ API. `source_record_index`: vị trí điểm trong JSON.
- `water_level`: mực nước mét, đơn vị được xác nhận bởi `yAxis.labels.format` trong API.
- `station_name` tương thích tên ChauDoc/CanTho; `station_code`: CHAU_DOC/CAN_THO.
- `observed_value_present`: phân biệt giá trị có thật với giá trị nguồn bị thiếu.

Không nội suy, không ép về bước 15 phút, không tự loại điểm cao/thấp và không
đổi dữ liệu thiếu thành 0. Khi huấn luyện cần kiểm tra chất lượng riêng.
API không khai báo mốc cao độ đứng; cần xác minh trước khi nội suy cao độ tuyệt đối
giữa trạm hoặc ghép cao độ đáy Hòn Dấu. Khóa truy cập không nằm trong các tệp này.
""", encoding="utf-8")
    target = root.parent / f"{root.name}.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file() and not path.name.endswith(".partial"):
                archive.write(path, str(path.relative_to(root)))
    with zipfile.ZipFile(target) as archive:
        if archive.testzip():
            raise ValueError("Export archive failed CRC validation")
    print(json.dumps({"reports": reports, "combined_records": len(combined), "zip": str(target), "zip_bytes": target.stat().st_size}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, required=True)
    export(parser.parse_args().directory.resolve())
