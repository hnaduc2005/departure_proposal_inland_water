"""Document, verify and package the complete source-preserving training bundle."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from prepare_interpolation_dataset import write_json
from load_interpolation_training import get_batch, load_dataset


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def finalize(root: Path):
    report = json.loads((root / "quality/data_quality_report.json").read_text(encoding="utf-8"))
    spatial = json.loads((root / "quality/spatial_readiness.json").read_text(encoding="utf-8"))
    primary = report["lstm2"]
    data = load_dataset(root / "training/lstm2_water_15min.npz")
    total_windows = sum(primary["valid_72h_to_24h_windows"].values())
    for split, lo, hi in [("train", 0, int(data["train_end"])),
                         ("validation", int(data["train_end"]), int(data["validation_end"])),
                         ("test", int(data["validation_end"]), len(data["levels_m"]))]:
        starts = data[f"{split}_window_start"]
        assert len(starts) and int(starts.min()) >= lo and int(starts.max()) + 384 <= hi
        observed = data["observed"].all(axis=1).astype(np.int64)
        prefix = np.r_[0, np.cumsum(observed)]
        assert (prefix[starts + 384] - prefix[starts] == 384).all()
        x, y = get_batch(data, split)
        assert x.shape[1:] == (288, 2) and y.shape[1:] == (96, 2)
        assert np.isfinite(x).all() and np.isfinite(y).all()
    assert data["station_codes"].tolist() == ["CHAU_DOC", "CAN_THO"]
    assert np.isfinite(data["levels_m"]).sum() == data["observed"].sum()
    np.testing.assert_allclose(data["train_mean"], np.nanmean(data["levels_m"][:int(data["train_end"])], axis=0))
    assert (np.diff(data["timestamps_utc_ns"]) == 900_000_000_000).all()
    assert primary["timezone_verified"] and primary["interpolated_observations_created"] == 0
    for path in (root / "training").glob("*.npz"):
        with np.load(path, allow_pickle=False) as archive:
            assert all(archive[key].dtype.kind != "O" for key in archive.files)

    # Independent source-to-normalized spot checks: units, signs and dates.
    q = pd.read_parquet(root / "normalized/discharge_all_sources.parquet")
    first = q.loc[(q.source_id == "siwrr_discharge_2010_2011") & (q.station_code == "CAN_THO")
                  & (q.timestamp_local == pd.Timestamp("2010-01-01 02:00:00")), "discharge_m3_s"]
    assert first.tolist() == [-4280.0]  # Legitimate signed tidal discharge, not missing data.
    water = pd.read_parquet(root / "normalized/water_levels_all_sources.parquet")
    first = water.loc[(water.source_id == "siwrr_water_level_2010_2011") & (water.station_code == "CHAU_DOC")
                      & (water.timestamp_local == pd.Timestamp("2010-01-01 00:00:00")), "water_level_m"]
    assert first.tolist() == [1.27]  # 127 cm explicitly declared in the original XLS.
    ratings = pd.read_parquet(root / "normalized/eidc_adcp_ratings_date_only.parquet")
    assert not ratings.eligible_as_hourly_covariate.any()
    bed = pd.read_parquet(root / "normalized/bathymetry_2018_all_points.parquet")
    assert len(bed) == 559577 and abs(bed.iloc[0].bed_elevation_hon_dau_m - (-17.70585134)) < 1e-9
    assert spatial["spatial_supervised_interior_labels"] == 0

    # Source overlaps are retained for comparison, never stacked as independent training samples.
    overlaps = []
    for station in sorted(q.station_code.unique()):
        a = q.loc[(q.source_id == "hull_discharge_2001_2018") & (q.station_code == station)]
        b = q.loc[(q.source_id == "siwrr_discharge_2010_2011") & (q.station_code == station)]
        merged = a[["timestamp_local", "discharge_m3_s"]].merge(b[["timestamp_local", "discharge_m3_s"]], on="timestamp_local", suffixes=("_hull", "_siwrr")).dropna()
        delta = (merged.discharge_m3_s_hull - merged.discharge_m3_s_siwrr).abs()
        overlaps.append({"station_code": station, "matched_timestamp_cells": len(merged),
                         "median_absolute_difference_m3_s": float(delta.median()),
                         "max_absolute_difference_m3_s": float(delta.max())})
    pd.DataFrame(overlaps).to_csv(root / "quality/discharge_source_overlap.csv", index=False)
    pd.DataFrame(report["water_levels"]).to_csv(root / "quality/water_level_source_coverage.csv", index=False)
    pd.DataFrame(report["discharge"]).to_csv(root / "quality/discharge_source_coverage.csv", index=False)
    write_json(root / "datum_alignment.template.json", {
        "target_vertical_datum": "Hon Dau mean sea level", "verified": False,
        "offset_definition": "common_datum_stage_m = source_stage_m + offset_m",
        "station_offsets_m": {"CHAU_DOC": None, "CAN_THO": None},
        "evidence": {"CHAU_DOC": None, "CAN_THO": None}})

    dictionary = [
        ("levels_m", "m, source gauge datum", "dynamic", "LSTM history and endpoint targets", "MRC API, UTC verified; vertical datum not declared"),
        ("observed", "boolean", "mask", "Only eligible native measurements on the 15-minute grid", "Missing remains NaN; no filling"),
        ("timestamps_utc_ns", "ns since Unix epoch, UTC", "index", "Common training timeline", "Exact UTC from fresh MRC epoch-millisecond responses"),
        ("calendar_features", "dimensionless", "known time", "sin/cos local time of day and annual phase", "Derived from timestamps; future calendar is known"),
        ("water_level_change_m_per_hour", "m/hour", "past derived", "Causal change between adjacent observed 15-minute values", "Not computed across gaps"),
        ("discharge_history_m3_s", "m3/s", "optional past covariate", "Measured Q at Châu Đốc and Cần Thơ", "Hull 2001-2018; time-zone assumption unverified; missing after coverage remains NaN"),
        ("VAM_NAO discharge", "m3/s", "optional branch forcing", "Tributary contribution between endpoint gauges", "All five gauges retained in normalized discharge tables; not future observed forcing"),
        ("VUNG_TAU stage", "m, declared source datum", "optional tidal boundary", "Past tide context or separate future tide model", "Hull 2016/2018 and SIWRR 2011; verify datum/clock before joins"),
        ("bed_elevation_hon_dau_m", "m, Hon Dau MSL", "static survey", "2018 bathymetry, never a water-level label", "559577 original survey points"),
        ("bed_nearest_m", "m, Hon Dau MSL", "static feature", "Nearest historical bed point within 200 m of a coarse reach centre", "Point proximity does not establish a complete river cross-section"),
        ("longitude / latitude", "degrees WGS84", "geometry", "Station, survey and river-reach positions", "Survey reprojected from EPSG:32648"),
        ("chainage_proxy_m", "m", "geometry", "Distance proxy between reach centres on source river graph", "HydroRIVERS, not surveyed navigation chainage"),
        ("distance_fraction", "0 to 1", "geometry", "Relative position between the two forecast anchors", "For baseline after datum verification"),
        ("edge_index_message_passing", "integer node indexes", "topology", "Both directions for graph messages", "Not measured instantaneous flow direction"),
        ("modelled_long_term_discharge_prior_m3s", "m3/s", "static prior", "Broad river-size context", "HydroRIVERS climatological model estimate, not present-time measured Q"),
        ("interior_observed_label_mask", "boolean", "target mask", "No real interior-stage targets in this package", "All interior labels remain unavailable"),
        ("cross_section_width_and_area", "m, m2", "not available", "Needed for detailed hydraulics or converting Q to mean velocity", "Not inferred from sonar tracks or notice PDF"),
        ("velocity_u_v", "m/s", "not available", "Observed current components", "ADCP report is not a machine-readable velocity time series"),
        ("station_datum_offsets", "m", "not verified", "Required before absolute water-level interpolation between gauges", "Fill only from documented survey/gauge-datum references"),
    ]
    pd.DataFrame(dictionary, columns=["variable", "unit", "role", "use", "source_or_limit"]).to_csv(root / "data_dictionary.csv", index=False)
    requirement_text = "numpy>=2.0\npandas>=2.2\npyarrow>=16\nopenpyxl>=3.1\nxlrd>=2.0\npyshp>=2.3,<3\npyproj>=3.7\npy7zr>=1.0\nscipy>=1.13\nnetworkx>=3.0\npypdf>=5\npdfplumber>=0.11\nfonttools>=4\n"
    (root / "tools/requirements.txt").write_text(requirement_text, encoding="utf-8")
    scripts = ["collect_interpolation_sources.py", "prepare_interpolation_dataset.py", "build_interpolation_spatial_inputs.py",
               "download_mrc_two_stations.py", "export_mrc_two_stations.py", "load_interpolation_training.py", "finalize_interpolation_dataset.py"]
    for filename in scripts:
        source, target = Path(__file__).parent / filename, root / "tools" / filename
        if source.resolve() != target.resolve():
            shutil.copy2(source, target)

    counts = primary["valid_72h_to_24h_windows"]
    readme = f"""# Dữ liệu LSTM hai trạm và nội suy mực nước sông Hậu

Ngày chuẩn bị: 20/11/2026. Hai trạm dự báo: CHAU_DOC, CAN_THO, đúng thứ tự này.
Đã giữ toàn bộ sáu nguồn được yêu cầu, thêm mực nước Hull/SIWRR, bản dữ liệu dự án
để đối chiếu và mạng sông. Nguồn mực nước chính đã được thay bằng hai phản hồi
API MRC người dùng cung cấp, tải lại trực tiếp ngày 20/11/2026.

## Các tệp dùng trước

- `training/lstm2_water_15min.npz`: dữ liệu chính [T,2], lịch sử 288 bước (72 giờ),
  mục tiêu 96 bước (24 giờ), bước 15 phút. Có mask quan trắc, đặc trưng thời gian,
  biến thiên mực nước quá khứ, chỉ số cửa sổ và scaler chỉ fit trên train.
- `training/water_levels_2stations_15min.csv.gz`: bảng hai trạm, có các ô thiếu.
- `normalized/water_levels_mrc_2stations_20261120.parquet`: toàn bộ bản ghi MRC
  mới, giữ cả các điểm 5/10 phút; các điểm này không bị biến thành nhãn 15 phút.
- `spatial/chau_doc_can_tho_route_graph.npz`: graph nghiên cứu {spatial['route_reaches']} reach
  giữa hai trạm và khoảng cách proxy dọc mạng. `spatial/river_network_1031.npz`
  giữ mạng 1.031 reach và topology nguồn, cùng cạnh ngược chỉ để truyền thông điệp.
- `normalized/bathymetry_2018_all_points.parquet` và `.csv.gz`: đủ 559.577 điểm
  cao độ đáy Hòn Dấu. Bản Shapefile nguyên gốc có trong `raw/hull_bathymetry_shapefile/`.
- `normalized/water_levels_all_sources.parquet`, `discharge_all_sources.parquet`:
  toàn bộ ô số liệu chuẩn hóa, giữ source_id, dòng/cột nguồn, giá trị gốc và đơn vị.
  Có phần chồng thời kỳ giữa các nguồn; không coi đó là mẫu huấn luyện độc lập.
- `training/lstm2_auxiliary_hourly_2010_2011.npz`: bộ giờ độc lập, 72 → 24 bước;
  không được đổi thành quan trắc 15 phút để ghép vào bộ chính.
- `raw/`: đủ JSON, Excel, CSV, 7z/Shapefile và PDF gốc. `references/` chứa bản
  trích xuất văn bản PDF; PDF không được dùng làm nhãn vận tốc hoặc mực nước.
- `quality/data_quality_report.json`, `spatial_readiness.json`, `data_dictionary.csv`:
  độ phủ, thiếu dữ liệu, đơn vị, giả định và vai trò từng biến.

## Đại lượng đề xuất

Bộ tối thiểu cho LSTM: mực nước hai trạm trong 72 giờ qua, mask dữ liệu thiếu,
sin/cos giờ trong ngày và ngày trong năm. Có thể thêm biến thiên mực nước quá khứ;
chỉ tính khi cả hai mốc liên tiếp có quan trắc.

Cho mô-đun nội suy: dự báo hai đầu tại cùng thời điểm tương lai, vị trí và khoảng
cách dọc sông, topology, đặc trưng đáy khảo sát lịch sử kèm mask và khoảng cách tới
điểm đo. Chênh lệch cao độ tuyệt đối hai đầu chỉ dùng sau khi xác minh chung mốc.

Biến bổ sung để thí nghiệm: lưu lượng quá khứ ở Châu Đốc, Cần Thơ, Vàm Nao và
ngữ cảnh thủy triều Vũng Tàu. Các nguồn này có thời kỳ khác nhau; clock của bản
Excel chưa được xác minh, Q không phủ các năm gần hiện tại. Bản Q được tra lùi
theo giả định giờ địa phương của nguồn chỉ để chuẩn bị thăm dò. Loader mặc định
chỉ dùng hai mực nước. Không đưa Q/triều quan trắc tương lai vào kiểm thử dự báo.

## Chất lượng và mốc thời gian

- Nguồn chính: {primary['start_local']} đến {primary['end_local']} giờ Việt Nam.
  API gốc: timestamp milliseconds UTC, đơn vị m được xác nhận trong yAxis.
- Có {primary['grid_steps']:,} mốc 15 phút. Số quan trắc đủ điều kiện theo thứ tự
  CHAU_DOC/CAN_THO: {primary['eligible_points_per_station']}.
- Khoảng trống giữ NaN + mask, không điền 0, không nội suy, không ngoại suy.
- Có {primary['off_grid_records']} điểm ngoài lưới 15 phút được giữ ở dữ liệu gốc/long.
- QC nghiên cứu khai báo rõ khoảng [-5,6] m; không sửa số liệu nguồn. Nguồn MRC
  mới có {primary['suspect_range_records']} điểm ngoài khoảng này. Có thể thay quy tắc trong hằng
  STAGE_RANGE_M rồi tái tạo; đây không phải ngưỡng kiểm định thủy văn chính thức.
- Bản CSV cũ của dự án không có offset múi giờ, chỉ được giữ làm nguồn đối chiếu.
  Các phép đổi giờ giả định của các nguồn cũ được ghi bằng timezone_status và
  timestamp_utc_assumed; không trộn chúng vào nhãn chính đã xác minh UTC.
- SIWRR ghi mực nước bằng cm và “State datum”; phép đổi cm → m giữ giá trị gốc.
  Chưa tự đồng nhất mốc này với Hòn Dấu hoặc mốc trạm MRC.
- Lưu lượng âm được giữ vì có thể là đổi chiều do triều, không coi là số liệu thiếu.
- EIDC: tệp ratings không có giờ; tệp fluxes là thông lượng bùn cát theo ngày,
  không phải chuỗi Q theo giờ. Không tự gán giờ hoặc đổi thông lượng thành lưu lượng.

## Chia tập và đọc dữ liệu

Chia theo thời gian 70% / 15% / 15%, không xáo trộn ranh giới. Toàn bộ 288 bước
đầu vào và 96 bước mục tiêu của một cửa sổ phải có dữ liệu ở cả hai trạm và nằm
trọn trong một tập. Không lặp toàn bộ cửa sổ ra đĩa; NPZ lưu timeline và chỉ số.

- Train: {counts['train']:,} cửa sổ, đến trước {primary['split_boundaries_local']['train_end_exclusive']}.
- Validation: {counts['validation']:,} cửa sổ, đến trước {primary['split_boundaries_local']['validation_end_exclusive']}.
- Test: {counts['test']:,} cửa sổ, đến cuối thời kỳ nguồn. Tổng {total_windows:,} cửa sổ.

```python
from pathlib import Path
import sys
sys.path.insert(0, 'tools')
from load_interpolation_training import load_dataset, get_batch
d = load_dataset(Path('training/lstm2_water_15min.npz'))
X, y = get_batch(d, split='train', count=32)
print(X.shape, y.shape)  # (32,288,2), (32,96,2)
# Đưa dự báo chuẩn hóa về mét: prediction * d['train_scale'] + d['train_mean']
```

## Giới hạn của nội suy

Chưa có nhãn quan trắc mực nước giữa hai trạm trên hành lang này. Mask nhãn nội
suy bên trong graph giữ false, không dùng đường nội suy hoặc đầu ra mô phỏng làm
“mực nước đo thật”. Ba trạm phụ thuộc mạng lưu vực rộng hơn và clock của CSV cũ
chưa xác minh; các cột đó hiện được mask trong tệp nhãn graph khi dùng API mới.

Nên dùng đường tuyến tính theo khoảng cách như baseline sau khi xác minh mốc
hai trạm. Để huấn luyện và chứng minh mô hình nội suy tốt hơn cần quan trắc trung
gian cùng mốc hoặc dữ liệu mô hình thủy động lực đã hiệu chỉnh, ghi rõ là nhãn
mô phỏng. `datum_alignment.template.json` để trống offset và bằng chứng, không
tự suy đoán. Chưa có mặt cắt đầy đủ hoặc chuỗi u/v; không đổi Q thành vận tốc bằng
diện tích giả định.

HydroRIVERS là mạng nghiên cứu nguồn khoảng 500 m và đơn giản hóa phân lưu ĐBSCL.
Khoảng cách graph giữa tâm reach không phải lý trình khảo sát luồng. MRC vector
gốc được giữ riêng vì có các đoạn không liên thông; không tự nối qua khoảng trống.
Đáy gần điểm graph là một điểm lân cận, không phải mặt cắt hoặc điểm nông nhất.

## Tái tạo và nguồn

```bash
pip install -r tools/requirements.txt
python tools/prepare_interpolation_dataset.py --bundle .
python tools/build_interpolation_spatial_inputs.py --bundle .
python tools/load_interpolation_training.py --bundle .
```

Tải lại API bằng `tools/download_mrc_two_stations.py` với biến môi trường
MRC_DATA_PORTAL_CHART_KEY; khóa không nằm trong gói. Mọi URL, SHA-256 và giấy
phép/bất định sử dụng nằm trong download_manifest.json và file_inventory.json.
Hull dùng CC BY-NC-SA 4.0; EIDC công bố OGL; điều khoản SIWRR/MRC cần kiểm tra
trước khi tái phân phối. Đây là gói dữ liệu, chưa phải trọng số model đã huấn luyện.
LSTM hai trạm có hợp đồng khác runtime LSTM năm trạm hiện tại của ứng dụng.
"""
    (root / "README_VI.md").write_text(readme, encoding="utf-8")
    write_json(root / "dataset_manifest.json", {"schema_version": 1, "prepared_date": "2026-11-20",
        "primary_station_order": ["CHAU_DOC", "CAN_THO"], "primary_source": primary["primary_source_id"],
        "lstm_input_shape": [288, 2], "lstm_target_shape": [96, 2], "step_minutes": 15,
        "grid_steps": primary["grid_steps"], "valid_windows": counts,
        "bathymetry_points": len(bed), "spatial_interior_observed_labels": 0,
        "common_vertical_datum_verified": False, "source_time_verified_for_primary": True,
        "interpolated_source_observations_created": 0, "model_weights_included": False})
    write_json(root / "quality/verification.json", {"status": "passed", "checks": [
        "All window inputs and labels are observed at both gauges and stay inside their time split",
        "Train-only scaler independently recomputed", "UTC grid spacing exactly 900 seconds",
        "NPZ arrays load with allow_pickle=False", "Signed tidal Q preserved",
        "SIWRR 127 cm independently checked as 1.27 m", "Bathymetry row count and source elevation checked",
        "EIDC date-only observations excluded from hourly covariates", "No interior stage labels manufactured"]})
    inventory = [{"file": str(path.relative_to(root)).replace("\\", "/"), "bytes": path.stat().st_size, "sha256": digest(path)}
                 for path in sorted(root.rglob("*")) if path.is_file() and path.name != "file_inventory.json"
                 and "__pycache__" not in path.parts and not path.name.endswith(".partial")]
    write_json(root / "file_inventory.json", {"files": inventory})
    target = root.parent / f"{root.name}.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
        for item in inventory:
            archive.write(root / item["file"], item["file"])
        archive.write(root / "file_inventory.json", "file_inventory.json")
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
    print(json.dumps({"archive": str(target), "archive_bytes": target.stat().st_size,
                      "files": len(inventory) + 1, "lstm_windows": total_windows,
                      "verification": "passed"}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    finalize(parser.parse_args().bundle.resolve())
