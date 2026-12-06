"""Attach bounded historical soundings to a reference river route.

Sampling is a research approximation, not a channel cross-section survey.
Missing support or an undocumented vertical transformation blocks UKC.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from threading import RLock
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from pyproj import Transformer
from scipy.spatial import cKDTree

from .bathymetry import BathymetryError, load_survey
from .config import DATA_DIR

SURVEY_CONFIG = DATA_DIR / "simulation_survey.json"
STATIONS = {"tc", "cd", "vn", "mt", "ct"}
STATION_NAMES = {"tc": "Tân Châu", "cd": "Châu Đốc", "vn": "Vàm Nao", "mt": "Mỹ Thuận", "ct": "Cần Thơ"}
_CACHE: dict[str, dict] = {}
_LOCK = RLock()


class StationAlignment(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    offset_to_bed_datum_m: float = Field(ge=-100, le=100)
    evidence: str = Field(min_length=10, max_length=1000)


class WaterAlignment(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    verified: Literal[True]
    target_datum: str = Field(min_length=1, max_length=120)
    stations: dict[str, StationAlignment]


class IntegrationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    enabled: bool = True
    route_id: str = "r1"
    geometry_file: str = "survey_routes/r1.json"
    sample_step_m: float = Field(default=250, ge=50, le=1000)
    node_step_m: float = Field(default=5000, ge=1000, le=10000)
    search_radius_m: float = Field(default=200, ge=1, le=500)
    bed_matching: Literal["RADIUS_MAX", "VESSEL_CORRIDOR_TIN"] = "RADIUS_MAX"
    corridor_step_m: float = Field(default=50, ge=10, le=250)
    water_alignment: WaterAlignment | None = None


def _json(path: Path, limit: int) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Tệp cấu hình hoặc hình học vượt giới hạn dung lượng")
    return json.loads(raw.decode("utf-8-sig"))


def _signature(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()[:16]


def _unavailable(route: dict, issue: str) -> dict:
    route = deepcopy(route)
    route["bathymetrySource"] = "SURVEY_POINTS"
    for item in [*route["nodes"], *route["segments"]]:
        item.update(channelBedElevationM=None, bathymetrySource="SURVEY_POINTS", assessmentEligible=False,
                    bathymetryIssue=issue)
    route["surveyIntegration"] = {"available": False, "issue": issue, "assessmentEligible": False,
                                  "datumAligned": False, "coveragePercent": 0, "sampleCount": 0, "supportedSampleCount": 0}
    route["dataNotice"] = f"Nguồn khảo sát được chọn nhưng chưa dùng được: {issue}. Chưa đủ dữ liệu tính độ sâu/UKC."
    route["assumptionVersion"] = _signature([route["assumptionVersion"], issue])
    return route


def integrate_survey(route: dict, *, configuration_path: Path | None = None,
                     required_stations: set[str] | None = None, vessel: dict | None = None) -> dict:
    required = STATIONS if required_stations is None else required_stations
    if not required or not required.issubset(STATIONS):
        return _unavailable(route, "Các trạm yêu cầu chuyển mốc không hợp lệ")
    path = configuration_path or SURVEY_CONFIG
    if not path.exists():
        return route  # An installation without a selected survey retains explicit assumptions.
    try:
        cfg = IntegrationConfig.model_validate(_json(path, 65536))
        if not cfg.enabled or cfg.route_id != route["id"]:
            return route
        geometry_path = (path.parent / cfg.geometry_file).resolve()
        if not geometry_path.is_relative_to(path.parent.resolve()):
            raise ValueError("Hình học phải nằm trong thư mục cấu hình")
        geometry = _json(geometry_path, 2_000_000)
        survey = load_survey()
        footprint = {k: (vessel or {}).get(k) for k in ("lengthM", "widthM")} if cfg.bed_matching == "VESSEL_CORRIDOR_TIN" else None
        if footprint is not None and any(v is None or not np.isfinite(v) or v <= 0 for v in footprint.values()):
            raise ValueError("Thiếu chiều dài hoặc chiều rộng tàu để ghép đáy theo vệt chạy.")
        key = _signature([cfg.model_dump(), geometry, survey.metadata["version"], route["assumptionVersion"], sorted(required), footprint, "bed-matching-v2"])
        with _LOCK:
            if key not in _CACHE:
                result = _build(route, cfg, geometry, survey, required, vessel=vessel)
                result["assumptionVersion"] = key
                if len(_CACHE) >= 8:
                    _CACHE.pop(next(iter(_CACHE)))
                _CACHE[key] = result
            return deepcopy(_CACHE[key])
    except (OSError, ValueError, BathymetryError) as exc:
        return _unavailable(route, str(exc))


def _rows_for_hull(samples, left_km, right_km, hull_half_km=0.):
    return [s for s in samples if s.get("cellEndKm", s["chainageKm"]) >= left_km - hull_half_km - 1e-8
            and s.get("cellStartKm", s["chainageKm"]) <= right_km + hull_half_km + 1e-8]


def complete_simulated_bed(route: dict) -> dict:
    """Fill the scenario copy with the same chainage interpolation as the cutaway."""
    samples = route.get("sampledProfile", {}).get("sampledBed", {}).get("samples", [])
    supported = [s for s in samples if s["elevationM"] is not None and s["shallowestElevationM"] is not None]
    if not route.get("surveyIntegration", {}).get("datumAligned") or len(supported) < 2 or len(samples) == len(supported):
        return route
    knots = [s["chainageKm"] for s in supported]
    elevations = [s["elevationM"] for s in supported]
    shallowest = [s["shallowestElevationM"] for s in supported]
    stations = np.array([s["chainageKm"] for s in samples])
    envelope = np.interp(stations, knots, shallowest)
    hull_half = route.get("sampledProfile", {}).get("sampledBed", {}).get("vesselLengthM", 0.) / 2000
    rows = [{**s, "filledShallowestM": float(envelope[i])} for i, s in enumerate(samples)]
    nodes = []
    for node in route["nodes"]:
        km = node["distanceFromStartKm"]
        nodes.append({**node, "channelBedElevationM": float(np.interp(km, knots, elevations)),
                      "assessmentBedElevationM": max(s["filledShallowestM"] for s in _rows_for_hull(rows, km, km, hull_half)) if hull_half else float(np.interp(km, knots, shallowest)),
                      "simulatedBed": node["channelBedElevationM"] is None,
                      "assessmentEligible": True, "bathymetryIssue": None})
    segments = []
    for segment, left, right in zip(route["segments"], nodes, nodes[1:]):
        selected = _rows_for_hull(rows, left["distanceFromStartKm"], right["distanceFromStartKm"], hull_half)
        segments.append({**segment, "channelBedElevationM": max(s["filledShallowestM"] for s in selected),
                         "simulatedBed": segment["channelBedElevationM"] is None,
                         "assessmentEligible": True, "bathymetryIssue": None})
    missing = len(samples) - len(supported)
    return {**route, "segments": segments, "nodes": nodes,
            "dataNotice": route["dataNotice"] + f" Kịch bản dùng {missing} mẫu đáy giả định, nội suy theo lý trình và giữ cao độ gần nhất ở hai đầu.",
            "assumptionVersion": _signature([route["assumptionVersion"], "linear-shallow-envelope-v2"])}


def _build(base: dict, cfg: IntegrationConfig, source: dict, survey, required=STATIONS, *, vessel=None) -> dict:
    if source.get("routeId") != base["id"] or source.get("surveyedNavigationCenterline") is not False:
        raise ValueError("Hình học tham chiếu không hợp lệ")
    latlon = np.asarray(source["geometry"], dtype=float)
    if latlon.ndim != 2 or latlon.shape[1] != 2 or not 2 <= len(latlon) <= 20000 or not np.isfinite(latlon).all():
        raise ValueError("Tọa độ hình học không hợp lệ")
    if (np.abs(latlon[:, 0]) > 90).any() or (np.abs(latlon[:, 1]) > 180).any():
        raise ValueError("Tọa độ ngoài WGS84")
    forward = Transformer.from_crs(4326, 32648, always_xy=True)
    reverse = Transformer.from_crs(32648, 4326, always_xy=True)
    xy = np.column_stack(forward.transform(latlon[:, 1], latlon[:, 0]))
    distances = np.r_[0., np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
    length = float(distances[-1])
    if not 1000 <= length <= 500000 or (np.diff(distances) <= 0).any():
        raise ValueError("Chiều dài hoặc thứ tự đỉnh tuyến không hợp lệ")
    # Projection roundoff must not produce a second endpoint a few nanometres away.
    node_m = np.r_[np.arange(0., length - 1e-6, cfg.node_step_m), length]
    corridor = cfg.bed_matching == "VESSEL_CORRIDOR_TIN"
    step_m = cfg.corridor_step_m if corridor else cfg.sample_step_m
    sample_m = np.unique(np.r_[np.arange(0., length - 1e-6, step_m), node_m, distances if corridor else [], length])
    sample_xy = np.column_stack([np.interp(sample_m, distances, xy[:, i]) for i in (0, 1)])
    lon, lat = reverse.transform(sample_xy[:, 0], sample_xy[:, 1])
    point_xy = np.column_stack(forward.transform(survey.geographic[:, 0], survey.geographic[:, 1]))
    tree = cKDTree(point_xy)
    nearest_distance, indexes = tree.query(sample_xy)
    if corridor:
        from .corridor_bed import sample_corridor
        corridor_samples = sample_corridor(survey, source["geometry"], sample_m,
            width_m=vessel["widthM"], support_m=cfg.search_radius_m)
        supports = [[] for _ in sample_m]
    else:
        supports = tree.query_ball_point(sample_xy, cfg.search_radius_m)
    samples = []
    for i, support in enumerate(supports):
        present = bool(support)
        samples.append({"chainageKm": float(sample_m[i] / 1000), "latitude": float(lat[i]), "longitude": float(lon[i]),
                        "elevationM": float(survey.coordinates[indexes[i], 2]) if present else None,
                        "shallowestElevationM": float(np.max(survey.coordinates[support, 2])) if present else None,
                        "nearestDistanceM": float(nearest_distance[i]), "supportCount": len(support),
                        "recordId": int(survey.record_ids[indexes[i]]) if present else None})
        if corridor:
            samples[-1].update(corridor_samples[i])
    alignment = cfg.water_alignment
    aligned = bool(alignment and alignment.target_datum == survey.source.vertical_datum and required.issubset(alignment.stations))
    reference_stations = set(alignment.stations) & required if alignment and alignment.target_datum == survey.source.vertical_datum else set()
    unverified = sorted(required - reference_stations)
    if aligned:
        datum_issue = None
    elif alignment and alignment.target_datum != survey.source.vertical_datum:
        datum_issue = "Mốc đích của chuyển mốc nước không khớp mốc cao độ đáy."
    elif reference_stations:
        datum_issue = (f"Đã đối chiếu {len(reference_stations)}/{len(required)} mốc trạm theo tài liệu tham chiếu. "
                       f"Còn thiếu căn cứ chuyển mốc: {', '.join(STATION_NAMES[key] for key in unverified)}. "
                       "Chưa ghép mặt nước dự báo với đáy Hòn Dấu để tính UKC.")
    else:
        datum_issue = "Chưa xác minh chuyển mốc cao độ của đủ các trạm model yêu cầu sang Hòn Dấu."
    offsets = {key: alignment.stations[key].offset_to_bed_datum_m for key in required} if aligned else None
    hull_half = vessel["lengthM"] / 2000 if corridor else 0.
    nodes = []
    for i, distance in enumerate(node_m):
        sample = samples[int(np.searchsorted(sample_m, distance))]
        under_hull = _rows_for_hull(samples, distance/1000, distance/1000, hull_half)
        assessment = (max(s["shallowestElevationM"] for s in under_hull)
                      if all(s["shallowestElevationM"] is not None for s in under_hull) else None)
        nodes.append({"id": f"survey-node-{i + 1:03}", "routeId": base["id"], "index": i, "sequence": i + 1,
                      "name": base["startName"] if i == 0 else base["destinationName"] if i == len(node_m) - 1 else f"Km {distance / 1000:.1f}",
                      "latitude": sample["latitude"], "longitude": sample["longitude"],
                      "distanceFromStartKm": float(distance / 1000),
                      "stationId": "cd" if i == 0 else "ct" if i == len(node_m) - 1 else None,
                      "position3D": {"x": float(distance / length * 118 - 59), "y": 0, "z": 0},
                      "channelBedElevationM": sample["elevationM"], "assessmentBedElevationM": assessment if corridor else sample["shallowestElevationM"],
                      "bathymetrySource": "SURVEY_POINTS", "riverWidthScene": 7., "baseWaterLevelM": 0.,
                      "assessmentEligible": aligned and assessment is not None,
                      "bathymetryIssue": datum_issue or (None if assessment is not None else "Thiếu điểm khảo sát hỗ trợ đáy dưới vệt chạy tàu." if corridor else "Không có điểm khảo sát trong bán kính cho phép.")})
    segments = []
    for i, (left, right) in enumerate(zip(nodes[:-1], nodes[1:])):
        rows = _rows_for_hull(samples, left["distanceFromStartKm"], right["distanceFromStartKm"], hull_half)
        covered = all(s["elevationM"] is not None for s in rows)
        segments.append({"id": f"survey-segment-{i + 1:03}", "routeId": base["id"], "index": i, "sequence": i + 1,
                         "name": f"{left['name']} → {right['name']}", "startNodeId": left["id"], "endNodeId": right["id"],
                         "lengthKm": right["distanceFromStartKm"] - left["distanceFromStartKm"],
                         "minSpeedKmh": 6., "maxSpeedKmh": 14., "defaultSpeedKmh": 12.,
                         "channelBedElevationM": max(s["shallowestElevationM"] for s in rows) if covered else None,
                         "classification": "UNKNOWN", "bathymetrySource": "SURVEY_POINTS", "requiredUKCM": 0.,
                         "assessmentEligible": aligned and covered, "coveragePercent": 100 * sum(s["elevationM"] is not None for s in rows) / len(rows),
                         "bathymetryIssue": datum_issue or (None if covered else "Đoạn có khoảng trống khảo sát; không ngoại suy đáy.")})
    intervals = [(sample_m[i + 1] - sample_m[i]) for i in range(len(samples) - 1)
                 if samples[i]["elevationM"] is not None and samples[i + 1]["elevationM"] is not None]
    supported = sum(s["elevationM"] is not None for s in samples)
    coverage = float(sum(intervals) / length * 100)
    if corridor:
        coverage = float(sum(s["cellEndKm"]-s["cellStartKm"] for s in samples if s["elevationM"] is not None) / (length/1000) * 100)
    notice = ("Hình học HydroRIVERS tham chiếu; đáy là điểm đo năm 2018, mốc Hòn Dấu. "
              f"Độ phủ lý trình xấp xỉ {coverage:.1f}% với bước tối đa {step_m:g} m. "
              + (f"Đáy ghép TIN có hỗ trợ trong {cfg.search_radius_m:g} m, lấy điểm cao nhất trên dải rộng {vessel['widthM']:g} m và kiểm tra chiều dài tàu {vessel['lengthM']:g} m. " if corridor else f"Bán kính tra cứu điểm nông nhất {cfg.search_radius_m:g} m. ") +
              "Chưa có mặt cắt ngang đo đạc liên tục, luồng hàng hải chính thức hoặc vận tốc dòng chảy. Mặt cắt tái dựng chỉ phục vụ hiển thị. Tốc độ và bề rộng cảnh là giả định. "
              + (datum_issue + " Chưa tính độ sâu/UKC." if datum_issue else "UKC nghiên cứu dùng đáy theo cấu hình ghép và cận dưới dự báo; chưa xác nhận an toàn khai thác."))
    profile = {"waterDatum": survey.source.vertical_datum if aligned else "UNVERIFIED_FORECAST_DATUM",
               "waterDatumSource": "Documented per-station offsets in simulation_survey.json" if aligned else "Chưa xác minh",
               "bed": None, "bridges": [], "vesselHeight": None,
               "sampledBed": {"datum": survey.source.vertical_datum, "source": survey.source.name,
                              "sourceUrl": survey.source.source_url, "surveyYear": survey.source.survey_year,
                              "radiusM": cfg.search_radius_m, "stepM": step_m, "samples": samples,
                              "matchingMethod": cfg.bed_matching,
                              "vesselWidthM": vessel["widthM"] if corridor else None,
                              "vesselLengthM": vessel["lengthM"] if corridor else 0.}}
    return {**base, "geometry": latlon.tolist(), "geometryVersion": source.get("version"), "geometryChainageKm": (distances / 1000).tolist(),
            "totalLengthKm": length / 1000, "nodes": nodes, "segments": segments, "bathymetrySource": "SURVEY_POINTS",
            "dataNotice": notice, "sampledProfile": profile,
            "surveyIntegration": {"available": True, "issue": datum_issue, "datumAligned": aligned,
                                  "assessmentEligible": aligned and coverage >= 100 - 1e-8,
                                  "coveragePercent": coverage, "sampleCount": len(samples), "supportedSampleCount": supported,
                                  "bedMatchingMethod": cfg.bed_matching,
                                  "footprintWidthM": vessel["widthM"] if corridor else None,
                                  "geometrySource": source["geometrySource"], "geometrySourceUrl": source["sourceUrl"],
                                  "surveyedNavigationCenterline": False, "gaugeSnapDistanceM": source.get("gaugeSnapDistanceM"),
                                  "surveyYear": survey.source.survey_year, "sourceUrl": survey.source.source_url,
                                  "license": survey.source.license, "datum": survey.source.vertical_datum,
                                  "surveyVersion": survey.metadata["version"], "waterOffsets": offsets,
                                  "datumReferenceStationCount": len(reference_stations), "datumRequiredStationCount": len(required),
                                  "unverifiedDatumStations": [STATION_NAMES[key] for key in unverified]}}
