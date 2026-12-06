"""Read survey points directly from a configured, read-only Shapefile.

This adapter exposes historical bed elevations for inspection. It does not
replace route assumptions or infer a vertical datum for water-level forecasts.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import RLock

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import DATA_DIR

SOURCE_CONFIG = DATA_DIR / "bathymetry_source.json"
_LOCK = RLock()
_MAX_FILE_BYTES = 512 * 1024 * 1024
_MAX_RECORDS = 2_000_000


class BathymetryError(ValueError):
    """The configured survey cannot be read or validated."""


class SurveySource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    path: Path
    name: str = Field(min_length=1, max_length=200)
    elevation_field: str = Field(min_length=1, max_length=64)
    vertical_datum: str = Field(min_length=1, max_length=120)
    vertical_datum_source: str = Field(min_length=1, max_length=500)
    survey_year: int = Field(ge=1900, le=2100)
    source_url: str = Field(min_length=1, max_length=1000)
    license: str = Field(min_length=1, max_length=160)


def _sidecars(path: Path) -> tuple[tuple[str, Path], ...]:
    if path.suffix.lower() != ".shp" or not path.is_file():
        raise BathymetryError("Không tìm thấy tệp .shp đã cấu hình. Kiểm tra thư mục dữ liệu trên máy chạy backend.")
    files = {p.suffix.lower(): p for p in path.parent.iterdir()
             if p.is_file() and p.stem.casefold() == path.stem.casefold()}
    required = {".shp", ".shx", ".dbf", ".prj"}
    missing = required - files.keys()
    if missing:
        raise BathymetryError(f"Thiếu tệp đi kèm Shapefile: {', '.join(sorted(missing))}. Giữ các tệp cùng tên trong một thư mục.")
    selected = tuple((ext, files[ext]) for ext in sorted(required | ({".cpg"} & files.keys())))
    if any(p.stat().st_size > _MAX_FILE_BYTES for _, p in selected):
        raise BathymetryError("Một tệp khảo sát vượt giới hạn 512 MB.")
    return selected


def _fingerprint(files: tuple[tuple[str, Path], ...]) -> tuple:
    return tuple((ext, str(path), path.stat().st_size, path.stat().st_mtime_ns) for ext, path in files)


@dataclass
class SurveyDataset:
    source: SurveySource
    coordinates: np.ndarray  # source x, source y, elevation in metres
    geographic: np.ndarray  # WGS84 longitude, latitude
    record_ids: np.ndarray
    metadata: dict

    def point(self, index: int) -> dict:
        return {
            "record_id": int(self.record_ids[index]),
            "x": float(self.coordinates[index, 0]), "y": float(self.coordinates[index, 1]),
            "longitude": float(self.geographic[index, 0]), "latitude": float(self.geographic[index, 1]),
            "bed_elevation_m": float(self.coordinates[index, 2]),
        }

    def points(self, *, limit: int = 5, bbox: tuple[float, float, float, float] | None = None) -> dict:
        if not 1 <= limit <= 2000:
            raise BathymetryError("Số điểm hiển thị phải nằm trong khoảng 1–2000.")
        if bbox is None:
            indexes = np.arange(len(self.coordinates))
        else:
            west, south, east, north = bbox
            if not all(math.isfinite(v) for v in bbox) or not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
                raise BathymetryError("Khung tọa độ không hợp lệ; dùng kinh độ/vĩ độ WGS84.")
            lon, lat = self.geographic.T
            indexes = np.flatnonzero((lon >= west) & (lon <= east) & (lat >= south) & (lat <= north))
        count = len(indexes)
        if count > limit:
            indexes = indexes[np.linspace(0, count - 1, limit, dtype=int)]
        return {"matched_count": count, "returned_count": len(indexes), "sampled": count > limit,
                "points": [self.point(int(index)) for index in indexes]}

    def nearest(self, latitude: float, longitude: float, radius_m: float = 200) -> dict:
        if not (math.isfinite(latitude) and math.isfinite(longitude) and -90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise BathymetryError("Tọa độ tra cứu không hợp lệ.")
        if not math.isfinite(radius_m) or not 0 < radius_m <= 2000:
            raise BathymetryError("Bán kính tra cứu phải lớn hơn 0 và không quá 2000 m.")
        lon, lat = np.radians(self.geographic).T
        query_lat, query_lon = math.radians(latitude), math.radians(longitude)
        hav = np.sin((lat - query_lat) / 2) ** 2 + np.cos(lat) * math.cos(query_lat) * np.sin((lon - query_lon) / 2) ** 2
        distances = 2 * 6_371_008.8 * np.arcsin(np.sqrt(np.clip(hav, 0, 1)))
        index = int(np.argmin(distances))
        distance = float(distances[index])
        found = distance <= radius_m
        return {"found": found, "radius_m": radius_m, "distance_m": round(distance, 3),
                "point": self.point(index) if found else None,
                "vertical_datum": self.source.vertical_datum,
                "survey_year": self.source.survey_year, "interpolated": False,
                "used_in_assessment": False}


@lru_cache(maxsize=1)
def _read_dataset(source: SurveySource, files: tuple[tuple[str, Path], ...], fingerprint: tuple) -> SurveyDataset:
    try:
        import shapefile
        from pyproj import CRS, Transformer
    except ImportError as exc:
        raise BathymetryError("Thiếu thư viện đọc Shapefile. Cài backend/requirements.txt bằng Python đang chạy backend.") from exc
    paths = dict(files)
    try:
        crs = CRS.from_wkt(paths[".prj"].read_text(encoding="utf-8-sig"))
        transformer = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        encoding = paths[".cpg"].read_text(encoding="utf-8-sig").strip() if ".cpg" in paths else "utf-8"
        if encoding == "65001":
            encoding = "utf-8"
        with shapefile.Reader(shp=str(paths[".shp"]), shx=str(paths[".shx"]), dbf=str(paths[".dbf"]), encoding=encoding) as reader:
            if reader.shapeType not in (shapefile.POINT, shapefile.POINTZ, shapefile.POINTM):
                raise BathymetryError("Bộ đọc này yêu cầu Shapefile điểm khảo sát (POINT/POINTZ/POINTM).")
            if not 0 < len(reader) <= _MAX_RECORDS:
                raise BathymetryError("Số bản ghi khảo sát phải từ 1 đến 2.000.000.")
            fields = [{"name": f[0], "type": f[1], "decimal_places": f[3]} for f in reader.fields[1:]]
            if source.elevation_field not in {f["name"] for f in fields}:
                raise BathymetryError(f"Không tìm thấy cột cao độ {source.elevation_field} trong bảng .dbf.")
            total = len(reader)
            shape_type = reader.shapeTypeName
            values, record_ids = np.empty((total, 3), dtype=float), np.empty(total, dtype=np.int64)
            count = 0
            for row in reader.iterShapeRecords(fields=[source.elevation_field]):
                if not row.shape.points:
                    continue
                try:
                    x, y = row.shape.points[0]
                    elevation = float(row.record[0])
                    if not all(math.isfinite(v) for v in (x, y, elevation)) or abs(elevation) > 10_000:
                        continue
                except (TypeError, ValueError, IndexError):
                    continue
                values[count] = (x, y, elevation)
                record_ids[count] = row.record.oid
                count += 1
        values, record_ids = values[:count], record_ids[:count]
        if not count:
            raise BathymetryError("Không có điểm khảo sát với cao độ hợp lệ.")
        lon, lat = transformer.transform(values[:, 0], values[:, 1])
        geographic = np.column_stack((lon, lat))
        valid = np.isfinite(geographic).all(axis=1) & (np.abs(geographic[:, 0]) <= 180) & (np.abs(geographic[:, 1]) <= 90)
        values, geographic, record_ids = values[valid], geographic[valid], record_ids[valid]
        if not len(values):
            raise BathymetryError("Không chuyển được điểm khảo sát sang tọa độ WGS84 hợp lệ.")
        if fingerprint != _fingerprint(files):
            raise BathymetryError("Tệp khảo sát đang thay đổi; đợi sao chép xong rồi đọc lại.")
        for array in (values, geographic, record_ids):
            array.setflags(write=False)
        metadata = {
            "name": source.name, "file_name": source.path.name,
            "record_count": total, "valid_point_count": len(values), "rejected_record_count": total - len(values),
            "shape_type": shape_type, "fields": fields, "elevation_field": source.elevation_field,
            "source_crs": crs.to_string(), "source_crs_name": crs.name, "output_crs": "EPSG:4326",
            "vertical_datum": source.vertical_datum, "vertical_datum_source": source.vertical_datum_source,
            "survey_year": source.survey_year, "source_url": source.source_url, "license": source.license,
            "bounds_wgs84": [float(geographic[:, 0].min()), float(geographic[:, 1].min()),
                             float(geographic[:, 0].max()), float(geographic[:, 1].max())],
            "min_bed_elevation_m": float(values[:, 2].min()), "max_bed_elevation_m": float(values[:, 2].max()),
            "version": hashlib.sha256(repr((source, fingerprint)).encode()).hexdigest()[:16],
            "used_in_assessment": False,
        }
        return SurveyDataset(source, values, geographic, record_ids, metadata)
    except BathymetryError:
        raise
    except Exception as exc:
        raise BathymetryError("Không đọc được bộ khảo sát. Kiểm tra các tệp .shp/.dbf/.shx/.prj, hệ tọa độ và cột cao độ.") from exc


def load_survey(configuration_path: Path | None = None) -> SurveyDataset:
    path = configuration_path or SOURCE_CONFIG
    try:
        if path.stat().st_size > 65_536:
            raise BathymetryError("Cấu hình nguồn khảo sát vượt giới hạn dung lượng.")
        source = SurveySource.model_validate(json.loads(path.read_text(encoding="utf-8-sig")))
        actual_path = source.path if source.path.is_absolute() else path.parent / source.path
        source = source.model_copy(update={"path": actual_path.resolve()})
        files = _sidecars(source.path)
        # Avoid loading the same large survey concurrently on first requests.
        with _LOCK:
            return _read_dataset(source, files, _fingerprint(files))
    except BathymetryError:
        raise
    except FileNotFoundError as exc:
        raise BathymetryError("Chưa có nguồn đáy sông hoặc thiếu tệp dữ liệu đã cấu hình.") from exc
    except (OSError, ValueError, ValidationError) as exc:
        raise BathymetryError("Cấu hình nguồn đáy sông không hợp lệ hoặc không đọc được.") from exc
