"""Shared forecast snapshot and assumed route for every journey consumer.

Only route geometry/bathymetry/speed limits are assumed. Forecasts and vessel
profiles come from the operational database; missing values stay missing.
"""
from __future__ import annotations

import hashlib
import json
import math
from bisect import bisect_left
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import config
from .data_policy import forecast_query
from .mock_journey_data import NODES, SEGMENTS
from .models import ForecastRun, ForecastValue, ModelVersion, Route, Station, SystemSetting, Vessel

ASSUMED_BED_DEEPENING_M = 2.3

NOTICE = (
    "Dự báo từ model và dữ liệu quan trắc; vị trí trung gian được ước lượng IDW. "
    "Hình học, đáy luồng và giới hạn tốc độ là giả định nghiên cứu. "
    "Đáy luồng giả định sâu thêm 2,3 m so với bộ ban đầu; cao độ đáy nhập riêng được ưu tiên. "
    "UKC dùng cận dưới thấp nhất hai đầu đoạn trong thời gian di chuyển và công thức squat giả định, "
    "không phải xác nhận an toàn khai thác."
)


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def active_forecast_model(db: Session) -> ModelVersion | None:
    return db.scalar(select(ModelVersion).where(
        ModelVersion.kind.in_(("SPATIOTEMPORAL", "TEMPORAL")),
        ModelVersion.active.is_(True), ModelVersion.status == "operational",
    ).order_by((ModelVersion.kind == "SPATIOTEMPORAL").desc(), ModelVersion.updated_at.desc()))


def latest_shared_forecast(db: Session) -> ForecastRun | None:
    model = active_forecast_model(db)
    if model is None:
        return None
    return db.scalar(forecast_query().where(ForecastRun.model_id == model.id)
                     .order_by(ForecastRun.generated_at.desc()).limit(1))


def historical_forecast(db: Session, departure: datetime, forecast_id: str | None = None) -> ForecastRun | None:
    """Reconstruct the current model from observations strictly before departure.

    A pinned historical run is retained when opening a recommendation in the
    simulator, even when its forecast origin precedes the selected departure.
    Ordinary live run IDs sent by older clients are never used for past dates.
    """
    from .forecasting import create_forecast_run, floor_to_step
    model = active_forecast_model(db)
    if model is None:
        return None
    if forecast_id:
        pinned = db.get(ForecastRun, forecast_id)
        if pinned and pinned.status.startswith("historical_"):
            if utc(pinned.generated_at) >= departure:
                raise ValueError("Dự báo lịch sử phải được dựng từ dữ liệu trước giờ khởi hành")
            return pinned
    origin = floor_to_step(departure) - timedelta(minutes=15)
    horizon = (model.forecast_horizon_steps or 96) * model.time_step_minutes // 60
    run = db.scalar(select(ForecastRun).where(
        ForecastRun.model_id == model.id, ForecastRun.generated_at == origin,
        ForecastRun.horizon_hours == horizon,
        ForecastRun.status.in_(("historical_completed", "historical_partial")),
    ).order_by(ForecastRun.id).limit(1))
    return run or create_forecast_run(db, generated_at=origin, horizon_hours=horizon, historical=True)


def assumed_route(db: Session, route_id: str) -> dict[str, Any]:
    row = db.get(Route, route_id)
    if row is None or not row.active or route_id != "r1":
        raise ValueError("Không tìm thấy tuyến Châu Đốc – Cần Thơ đang hoạt động")
    nodes, segments = deepcopy(NODES), deepcopy(SEGMENTS)
    scale = float(row.distance_km) / float(nodes[-1]["distanceFromStartKm"])
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("Chiều dài tuyến phải lớn hơn 0")
    for node in nodes:
        node["distanceFromStartKm"] *= scale
        # Apply once to the assumed blueprint, before any operator-entered bed.
        node["channelBedElevationM"] = round(node["channelBedElevationM"] - ASSUMED_BED_DEEPENING_M, 4)
        node["bathymetrySource"] = "ASSUMED"
        node["stationId"] = "cd" if node is nodes[0] else "ct" if node is nodes[-1] else None
        # Explicit operator-entered endpoint bed elevations take precedence.
        for waypoint in row.waypoints:
            if node["stationId"] and waypoint.station_id == node["stationId"]:
                node["minimumWaterLevelM"] = waypoint.minimum_water_level_m
                node["minimumClearanceM"] = waypoint.minimum_clearance_m
                if waypoint.bottom_elevation_m is not None:
                    node["channelBedElevationM"] = waypoint.bottom_elevation_m
    for index, segment in enumerate(segments):
        segment["lengthKm"] = nodes[index + 1]["distanceFromStartKm"] - nodes[index]["distanceFromStartKm"]
        segment["channelBedElevationM"] = max(nodes[index]["channelBedElevationM"], nodes[index + 1]["channelBedElevationM"])
        segment["bathymetrySource"] = "ASSUMED"
        segment["requiredUKCM"] = max(nodes[index].get("minimumClearanceM") or 0, nodes[index + 1].get("minimumClearanceM") or 0)
        thresholds = [n["minimumWaterLevelM"] for n in nodes[index:index + 2] if n.get("minimumWaterLevelM") is not None]
        segment["minimumWaterLevelM"] = max(thresholds) if thresholds else None
    signature = hashlib.sha256(json.dumps({"nodes": nodes, "segments": segments}, sort_keys=True).encode()).hexdigest()[:16]
    return {"id": row.id, "name": row.name, "riverName": "Sông Hậu", "river": "Sông Hậu",
            "startName": row.origin, "destinationName": row.destination, "origin": row.origin,
            "destination": row.destination, "totalLengthKm": row.distance_km,
            "bathymetrySource": "ASSUMED", "assumptionVersion": signature,
            "geometry": [[n["latitude"], n["longitude"]] for n in nodes], "nodes": nodes, "segments": segments}


def vessel_profile(row: Vessel) -> dict[str, Any]:
    return {"id": row.id, "name": row.name, "type": row.vessel_type,
            "lengthM": row.length_m, "widthM": row.width_m, "draftM": row.draft_m,
            "minSpeedKmh": min(6.0, row.speed_kmh), "maxSpeedKmh": row.speed_kmh,
            "defaultSpeedKmh": row.speed_kmh, "speedKmh": row.speed_kmh,
            "requiredUKCM": row.minimum_under_keel_clearance_m,
            "sourceUrl": row.source_url, "sourceNote": row.source_note,
            "dataSource": row.configuration_basis.upper()}


class ForecastSnapshot:
    def __init__(self, db: Session, run: ForecastRun | None, *, now: datetime | None = None):
        self.run = run
        self.historical = bool(run and run.status.startswith("historical_"))
        try:
            diagnostics = json.loads(run.diagnostics_json or "{}") if run else {}
        except (ValueError, TypeError):
            diagnostics = {}
        self.model = db.get(ModelVersion, run.model_id) if run else active_forecast_model(db)
        self.series: dict[str, list[tuple[datetime, float, float | None, float | None]]] = {}
        self.times: dict[str, list[datetime]] = {}
        self.stations = {row.id: row for row in db.scalars(select(Station).where(Station.active.is_(True)))}
        self.issue: str | None = None
        self.start: datetime | None = None
        self.end: datetime | None = None
        current = utc(now or (run.generated_at if self.historical else datetime.now(timezone.utc)))
        if run is None:
            self.issue = "Chưa có dự báo của model đang kích hoạt. Cần cập nhật quan trắc và chạy pipeline."
        else:
            for value in db.scalars(select(ForecastValue).where(ForecastValue.forecast_run_id == run.id).order_by(ForecastValue.target_at)):
                self.series.setdefault(value.station_id, []).append((utc(value.target_at), value.predicted_level_m, value.lower_bound_m, value.upper_bound_m))
            all_times = [point[0] for points in self.series.values() for point in points]
            self.times = {station_id: [point[0] for point in points] for station_id, points in self.series.items()}
            if all_times:
                self.start = max(points[0][0] for points in self.series.values())
                self.end = min(points[-1][0] for points in self.series.values())
            active = active_forecast_model(db)
            if active is None or active.id != run.model_id:
                self.issue = "Lượt dự báo thuộc model cũ; cần chạy lại pipeline với model đang kích hoạt."
            elif run.status not in {"completed", "partial", "historical_completed", "historical_partial"} or not all_times:
                self.issue = run.error_message or "Lượt dự báo chưa có kết quả hợp lệ."
            elif not {"tc", "cd", "vn", "mt", "ct"}.issubset(self.series):
                self.issue = "Thiếu dự báo đồng bộ của năm trạm."
            elif self.end < current:
                self.issue = "Dự báo đã hết hạn; không dùng để đánh giá hành trình hiện tại."
            elif utc(run.generated_at) > current + timedelta(minutes=1):
                self.issue = "Thời gian tạo dự báo nằm trong tương lai."
            elif current - utc(run.generated_at) > timedelta(minutes=config.pipeline_stale_after_minutes):
                self.issue = "Lượt dự báo đã cũ; cần cập nhật pipeline."
            elif run.data_cutoff_at is None or current - utc(run.data_cutoff_at) > timedelta(minutes=config.station_stale_after_minutes):
                self.issue = "Quan trắc đầu vào đã cũ hoặc thiếu mốc dữ liệu."
        self.metadata = {
            "mode": "HISTORICAL" if self.historical else "LIVE",
            "computedAt": diagnostics.get("created_at_utc"),
            "referenceTime": utc(run.generated_at).isoformat() if run else None,
            "id": run.id if run else "", "modelId": self.model.id if self.model else None,
            "modelName": self.model.name if self.model else "Chưa có model",
            "modelVersion": self.model.version if self.model else None,
            "engine": self.model.engine if self.model else None,
            "forecastStartTime": self.start.isoformat() if self.start else None,
            "forecastEndTime": self.end.isoformat() if self.end else None,
            "horizonMinutes": run.horizon_hours * 60 if run else 0,
            "timestepMinutes": self.model.time_step_minutes if self.model else 15,
            "createdAt": utc(run.generated_at).isoformat() if run else None,
            "dataCutoffAt": utc(run.data_cutoff_at).isoformat() if run and run.data_cutoff_at else None,
            "status": run.status.upper() if run else "UNAVAILABLE", "dataSource": "MODEL",
            "sourceStations": [s.name for s in self.stations.values()],
            "available": self.issue is None, "unavailableReason": self.issue,
            "spatialMethod": "IDW_1_D2", "assessmentBasis": "LOWER_BOUND",
        }

    def _station_reading(self, station_id: str, at: datetime) -> tuple[float, float | None, float | None] | None:
        points = self.series.get(station_id, [])
        times = self.times.get(station_id, [])
        index = bisect_left(times, at)
        if index < len(points) and times[index] == at:
            values = points[index][1:]
            if any(value is not None and not math.isfinite(value) for value in values):
                return None
            if values[1] is not None and values[1] > values[0] or values[2] is not None and values[2] < values[0]:
                return None
            return values
        if index == 0 or index == len(points):
            return None
        left, right = points[index - 1], points[index]
        for point in (left, right):
            if any(value is not None and not math.isfinite(value) for value in point[1:]):
                return None
            if point[2] is not None and point[2] > point[1] or point[3] is not None and point[3] < point[1]:
                return None
        interval = (right[0] - left[0]).total_seconds()
        if interval > self.metadata["timestepMinutes"] * 60 + 1 or interval <= 0:
            return None
        ratio = (at - left[0]).total_seconds() / interval
        return tuple(None if a is None or b is None else a + (b - a) * ratio for a, b in zip(left[1:], right[1:]))

    def reading(self, node: dict[str, Any], at: datetime) -> dict[str, float | None]:
        missing = {"predicted": None, "lower": None, "upper": None}
        if self.issue:
            return missing
        target = utc(at)
        if node.get("stationId"):
            value = self._station_reading(node["stationId"], target)
            return dict(zip(("predicted", "lower", "upper"), value)) if value else missing
        weighted = [0.0, 0.0, 0.0]
        bounds_valid = [True, True, True]
        total = 0.0
        for station_id in ("tc", "cd", "vn", "mt", "ct"):
            station = self.stations.get(station_id)
            value = self._station_reading(station_id, target)
            if station is None or value is None:
                return missing
            lat1, lat2 = math.radians(node["latitude"]), math.radians(station.latitude)
            dlat = lat2 - lat1
            dlon = math.radians(station.longitude - node["longitude"])
            angle = math.sin(dlat / 2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2)**2
            distance = 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(angle)))
            weight = 1.0 / max(0.1, distance)**2
            total += weight
            for index, entry in enumerate(value):
                if entry is None or not math.isfinite(entry):
                    bounds_valid[index] = False
                else:
                    weighted[index] += weight * entry
        return {key: weighted[i] / total if bounds_valid[i] else None for i, key in enumerate(("predicted", "lower", "upper"))}


class JourneyContext:
    def __init__(self, db: Session, route_id: str, vessel_id: str, forecast_id: str | None = None,
                 *, snapshot: ForecastSnapshot | None = None, departure_time: datetime | None = None):
        self.route = assumed_route(db, route_id)
        vessel = db.get(Vessel, vessel_id)
        if vessel is None or not vessel.active:
            raise ValueError("Không tìm thấy phương tiện đang hoạt động")
        self.vessel = vessel_profile(vessel)
        self.version = hashlib.sha256(json.dumps({"route": self.route["assumptionVersion"], "vessel": self.vessel}, sort_keys=True).encode()).hexdigest()[:16]
        historical = departure_time is not None and utc(departure_time) < datetime.now(timezone.utc)
        if snapshot is not None:
            run = snapshot.run
        elif historical:
            run = historical_forecast(db, utc(departure_time), forecast_id)
        elif forecast_id:
            run = db.get(ForecastRun, forecast_id)
            if run is None:
                raise ValueError("Không tìm thấy lượt dự báo đã chọn")
            if run.status.startswith("historical_"):
                raise ValueError("Không dùng dự báo tái dựng lịch sử cho hành trình hiện tại hoặc tương lai")
        else:
            run = latest_shared_forecast(db) if snapshot is None else snapshot.run
        self.snapshot = snapshot or ForecastSnapshot(db, run)
        self.forecast = self.snapshot.metadata
        settings = db.get(SystemSetting, 1)
        self.required_ukc = vessel.minimum_under_keel_clearance_m if vessel.minimum_under_keel_clearance_m is not None else settings.safety_margin_m if settings else 0.3
        self.by_id = {node["id"]: node for node in self.route["nodes"]}
        self._readings: dict[tuple[str, datetime], dict[str, float | None]] = {}

    def water_level(self, node_id: str, at: datetime, _run_id: str) -> dict[str, float | None]:
        key = (node_id, utc(at))
        if key not in self._readings:
            self._readings[key] = self.snapshot.reading(self.by_id[node_id], at)
        return self._readings[key]


def evaluate_journey(db: Session, *, route_id: str, vessel_id: str, departure_time: datetime,
                     forecast_id: str | None = None, required_ukc: float | None = None,
                     speed_step: float = 2.0, context: JourneyContext | None = None,
                     expected_context_version: str | None = None) -> dict[str, Any]:
    from .journey_simulation_engine import run_simulation
    if departure_time.tzinfo is None or departure_time.utcoffset() is None:
        raise ValueError("Giờ khởi hành phải có múi giờ")
    context = context or JourneyContext(db, route_id, vessel_id, forecast_id, departure_time=departure_time)
    if expected_context_version and context.version != expected_context_version:
        raise ValueError("Thông số tuyến hoặc phương tiện đã thay đổi. Hãy chạy lại phân tích trước khi chuyển sang mô phỏng.")
    return run_simulation(route_id=route_id, vessel_id=vessel_id, departure_time=departure_time,
                          forecast_run_id=context.forecast["id"], context=context,
                          configuration={"requiredUKC": required_ukc if required_ukc is not None else context.required_ukc,
                                         "speedStep": speed_step, "simulationMode": "HISTORICAL" if context.snapshot.historical else "LIVE"})
