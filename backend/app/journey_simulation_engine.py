"""Sequential journey simulation engine for the research prototype.

All engineering/business calculations live here. React receives only the
result contract and never calculates squat, UKC, speed recommendations or
downstream arrival times.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from .mock_journey_data import (
    MOCK_DATA_NOTICE,
    NODES,
    SEGMENTS,
    get_forecast_run,
    get_route,
    get_vessel,
    get_water_level,
)


def calculate_travel_time(length_km: float, speed_kmh: float) -> float:
    if speed_kmh <= 0:
        raise ValueError("Tốc độ phải lớn hơn 0")
    return length_km / speed_kmh * 60


def calculate_cumulative_travel_time(segment_minutes: list[float]) -> list[float]:
    total = 0.0
    values = [0.0]
    for minutes in segment_minutes:
        total += minutes
        values.append(total)
    return values


def calculate_arrival_times(departure: datetime, cumulative_minutes: list[float]) -> list[datetime]:
    return [departure + timedelta(minutes=minutes) for minutes in cumulative_minutes]


def get_draft(vessel: dict[str, Any], _segment: dict[str, Any]) -> float | None:
    value = vessel.get("draftM")
    return float(value) if value is not None else None


def calculate_available_depth(water_level_m: float, bed_elevation_m: float) -> float:
    return water_level_m - bed_elevation_m


def calculate_squat(
    *, vessel: dict[str, Any], segment: dict[str, Any], speed_kmh: float, water_depth_m: float
) -> float | None:
    """Replaceable mock technical model; squat rises quadratically with speed."""
    draft = get_draft(vessel, segment)
    if draft is None or water_depth_m <= 0:
        return None
    vessel_factor = (draft / 2.0) ** 1.2 * (float(vessel["widthM"]) / 10.0) ** 0.25
    depth_factor = (3.0 / max(water_depth_m, 1.0)) ** 1.25
    return round(0.00062 * speed_kmh**2 * vessel_factor * depth_factor, 4)


def calculate_ukc(*, available_depth_m: float, draft_m: float, squat_m: float) -> float:
    return round(available_depth_m - draft_m - squat_m, 4)


def evaluate_segment_condition(
    *, ukc_m: float | None, required_ukc_m: float | None, adjusted: bool = False
) -> str:
    if ukc_m is None or required_ukc_m is None:
        return "INSUFFICIENT_DATA"
    if ukc_m < required_ukc_m:
        return "RESTRICTED"
    if adjusted or ukc_m < required_ukc_m + 0.15:
        return "WARNING"
    return "SAFE"


def _speed_candidates(
    segment: dict[str, Any], vessel: dict[str, Any], speed_step: float
) -> list[float]:
    upper = min(float(segment["maxSpeedKmh"]), float(vessel["maxSpeedKmh"]))
    lower = max(float(segment["minSpeedKmh"]), float(vessel["minSpeedKmh"]))
    values: list[float] = []
    speed = upper
    while speed >= lower - 1e-8:
        values.append(round(max(lower, speed), 2))
        speed -= speed_step
    if not values or values[-1] != round(lower, 2):
        values.append(round(lower, 2))
    return values


def _evaluate_candidate(
    *,
    segment: dict[str, Any],
    vessel: dict[str, Any],
    start_time: datetime,
    speed_kmh: float,
    forecast_run_id: str,
    required_ukc: float,
) -> dict[str, Any]:
    travel_minutes = calculate_travel_time(float(segment["lengthKm"]), speed_kmh)
    arrival = start_time + timedelta(minutes=travel_minutes)
    water_level = get_water_level(str(segment["endNodeId"]), arrival, forecast_run_id)
    draft = get_draft(vessel, segment)
    bed = segment.get("channelBedElevationM")
    if water_level is None or draft is None or bed is None:
        return {
            "speedKmh": speed_kmh,
            "travelTimeMinutes": round(travel_minutes, 2),
            "arrivalTime": arrival.isoformat(),
            "waterLevelM": water_level,
            "availableDepthM": None,
            "draftM": draft,
            "squatM": None,
            "ukcM": None,
            "requiredUKCM": required_ukc,
            "passes": False,
            "status": "INSUFFICIENT_DATA",
        }
    available_depth = calculate_available_depth(float(water_level), float(bed))
    squat = calculate_squat(
        vessel=vessel,
        segment=segment,
        speed_kmh=speed_kmh,
        water_depth_m=available_depth,
    )
    ukc = None if squat is None else calculate_ukc(
        available_depth_m=available_depth,
        draft_m=draft,
        squat_m=squat,
    )
    return {
        "speedKmh": speed_kmh,
        "travelTimeMinutes": round(travel_minutes, 2),
        "arrivalTime": arrival.isoformat(),
        "waterLevelM": round(float(water_level), 3),
        "availableDepthM": round(available_depth, 3),
        "draftM": round(draft, 3),
        "squatM": squat,
        "ukcM": ukc,
        "requiredUKCM": required_ukc,
        "passes": ukc is not None and ukc >= required_ukc,
        "status": "SAFE" if ukc is not None and ukc >= required_ukc else "RESTRICTED",
    }


def find_recommended_speed(
    *,
    segment: dict[str, Any],
    vessel: dict[str, Any],
    start_time: datetime,
    forecast_run_id: str,
    required_ukc: float,
    speed_step: float,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    candidates = _speed_candidates(segment, vessel, speed_step)
    initial_speed = min(
        float(segment["defaultSpeedKmh"]),
        float(segment["maxSpeedKmh"]),
        float(vessel["maxSpeedKmh"]),
    )
    initial = _evaluate_candidate(
        segment=segment,
        vessel=vessel,
        start_time=start_time,
        speed_kmh=initial_speed,
        forecast_run_id=forecast_run_id,
        required_ukc=required_ukc,
    )
    evaluations = [
        _evaluate_candidate(
            segment=segment,
            vessel=vessel,
            start_time=start_time,
            speed_kmh=speed,
            forecast_run_id=forecast_run_id,
            required_ukc=required_ukc,
        )
        for speed in candidates
    ]
    feasible = next((item for item in evaluations if item["passes"]), None)
    if feasible is not None:
        return initial, feasible, evaluations
    missing = next((item for item in evaluations if item["status"] == "INSUFFICIENT_DATA"), None)
    return initial, missing or evaluations[-1], evaluations


def recalculate_downstream(
    *,
    route: dict[str, Any],
    vessel: dict[str, Any],
    departure_time: datetime,
    forecast_run_id: str,
    required_ukc: float,
    speed_step: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Evaluate ordered segments; each selected speed shifts every later timestamp."""
    segment_results: list[dict[str, Any]] = []
    node_results: list[dict[str, Any]] = []
    first_node = NODES[0]
    first_level = get_water_level(first_node["id"], departure_time, forecast_run_id)
    first_depth = (
        calculate_available_depth(first_level, float(first_node["channelBedElevationM"]))
        if first_level is not None
        else None
    )
    first_ukc = (
        round(first_depth - float(vessel["draftM"]), 4)
        if first_depth is not None and vessel.get("draftM") is not None
        else None
    )
    first_status = evaluate_segment_condition(ukc_m=first_ukc, required_ukc_m=required_ukc)
    node_results.append(
        {
            "nodeId": first_node["id"],
            "sequence": first_node["sequence"],
            "name": first_node["name"],
            "latitude": first_node["latitude"],
            "longitude": first_node["longitude"],
            "position3D": first_node["position3D"],
            "arrivalTime": departure_time.isoformat(),
            "cumulativeTravelTimeMinutes": 0.0,
            "distanceFromStartKm": first_node["distanceFromStartKm"],
            "waterLevelM": round(first_level, 3) if first_level is not None else None,
            "channelBedElevationM": first_node["channelBedElevationM"],
            "availableDepthM": round(first_depth, 3) if first_depth is not None else None,
            "vesselDraftM": vessel.get("draftM"),
            "squatM": 0.0 if first_depth is not None else None,
            "ukcM": first_ukc,
            "requiredUKCM": required_ukc,
            "status": first_status,
            "reason": "Điểm khởi hành của kịch bản mô phỏng.",
            "dataMode": "MOCK",
        }
    )

    current_time = departure_time
    cumulative_minutes = 0.0
    for segment, end_node in zip(SEGMENTS, NODES[1:]):
        initial, selected, candidate_evaluations = find_recommended_speed(
            segment=segment,
            vessel=vessel,
            start_time=current_time,
            forecast_run_id=forecast_run_id,
            required_ukc=required_ukc,
            speed_step=speed_step,
        )
        adjusted = float(selected["speedKmh"]) < float(initial["speedKmh"]) - 1e-8
        status = evaluate_segment_condition(
            ukc_m=selected["ukcM"], required_ukc_m=required_ukc, adjusted=adjusted
        )
        if selected["status"] == "INSUFFICIENT_DATA":
            status = "INSUFFICIENT_DATA"
        time_increase = max(
            0.0,
            float(selected["travelTimeMinutes"]) - float(initial["travelTimeMinutes"]),
        )
        if status == "RESTRICTED":
            reason = f"Không tìm được tốc độ khả thi trong giới hạn cấu hình cho {segment['name']}."
        elif status == "INSUFFICIENT_DATA":
            reason = "Chưa đủ cơ sở đánh giá do thiếu mực nước, cao độ đáy hoặc thông số tàu."
        elif adjusted:
            reason = "Giảm tốc để đáp ứng UKC theo kịch bản mô phỏng."
        elif status == "WARNING":
            reason = "UKC đạt ngưỡng kịch bản nhưng biên dự phòng còn thấp."
        else:
            reason = "Phù hợp theo kịch bản mô phỏng tại tốc độ đề xuất."
        result = {
            **segment,
            "initialSpeedKmh": initial["speedKmh"],
            "recommendedSpeedKmh": selected["speedKmh"],
            "averageSpeedKmh": selected["speedKmh"],
            "travelTimeMinutes": selected["travelTimeMinutes"],
            "arrivalTime": selected["arrivalTime"],
            "waterLevelM": selected["waterLevelM"],
            "availableDepthM": selected["availableDepthM"],
            "draftM": selected["draftM"],
            "initialSquatM": initial["squatM"],
            "squatM": selected["squatM"],
            "initialUKCM": initial["ukcM"],
            "ukcM": selected["ukcM"],
            "requiredUKCM": required_ukc,
            "status": status,
            "speedAdjusted": adjusted,
            "timeIncreaseMinutes": round(time_increase, 2),
            "reason": reason,
            "candidateEvaluations": candidate_evaluations,
            "dataMode": "MOCK",
        }
        segment_results.append(result)
        current_time = datetime.fromisoformat(str(selected["arrivalTime"]))
        cumulative_minutes += float(selected["travelTimeMinutes"])
        node_results.append(
            {
                "nodeId": end_node["id"],
                "sequence": end_node["sequence"],
                "name": end_node["name"],
                "latitude": end_node["latitude"],
                "longitude": end_node["longitude"],
                "position3D": end_node["position3D"],
                "arrivalTime": selected["arrivalTime"],
                "cumulativeTravelTimeMinutes": round(cumulative_minutes, 2),
                "distanceFromStartKm": end_node["distanceFromStartKm"],
                "waterLevelM": selected["waterLevelM"],
                "channelBedElevationM": end_node["channelBedElevationM"],
                "availableDepthM": selected["availableDepthM"],
                "vesselDraftM": selected["draftM"],
                "squatM": selected["squatM"],
                "ukcM": selected["ukcM"],
                "requiredUKCM": required_ukc,
                "status": status,
                "reason": reason,
                "dataMode": "MOCK",
            }
        )
    return segment_results, node_results


def build_speed_profile(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "segmentId": item["id"],
            "segment": item["name"],
            "lengthKm": item["lengthKm"],
            "initialSpeedKmh": item["initialSpeedKmh"],
            "recommendedSpeedKmh": item["recommendedSpeedKmh"],
            "travelTimeMinutes": item["travelTimeMinutes"],
            "waterLevelM": item["waterLevelM"],
            "availableDepthM": item["availableDepthM"],
            "draftM": item["draftM"],
            "squatM": item["squatM"],
            "ukcM": item["ukcM"],
            "requiredUKCM": item["requiredUKCM"],
            "status": item["status"],
        }
        for item in segments
    ]


def build_journey_timeline(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "nodeId": item["nodeId"],
            "name": item["name"],
            "time": item["arrivalTime"],
            "distanceKm": item["distanceFromStartKm"],
            "waterLevelM": item["waterLevelM"],
            "status": item["status"],
        }
        for item in nodes
    ]


def build_warnings(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    for item in segments:
        if item["status"] == "SAFE":
            continue
        warnings.append(
            {
                "id": f"warning-{item['id']}",
                "segmentId": item["id"],
                "severity": item["status"],
                "title": (
                    "Điều chỉnh tốc độ"
                    if item["speedAdjusted"]
                    else "Hạn chế hành trình"
                    if item["status"] == "RESTRICTED"
                    else "Chưa đủ dữ liệu"
                    if item["status"] == "INSUFFICIENT_DATA"
                    else "Cảnh báo UKC"
                ),
                "message": item["reason"],
                "arrivalTime": item["arrivalTime"],
            }
        )
    return warnings


def build_simulation_summary(
    *, route: dict[str, Any], departure: datetime, segments: list[dict[str, Any]], nodes: list[dict[str, Any]]
) -> dict[str, Any]:
    total_minutes = sum(float(item["travelTimeMinutes"]) for item in segments)
    speeds = [float(item["recommendedSpeedKmh"]) for item in segments]
    ukcs = [float(item["ukcM"]) for item in segments if item["ukcM"] is not None]
    warning_count = sum(item["status"] == "WARNING" for item in segments)
    restricted_count = sum(item["status"] == "RESTRICTED" for item in segments)
    insufficient_count = sum(item["status"] == "INSUFFICIENT_DATA" for item in segments)
    overall = (
        "RESTRICTED"
        if restricted_count
        else "INSUFFICIENT_DATA"
        if insufficient_count
        else "CAUTION"
        if warning_count
        else "SUITABLE"
    )
    return {
        "departure": departure.isoformat(),
        "eta": nodes[-1]["arrivalTime"],
        "totalDistanceKm": route["totalLengthKm"],
        "totalTravelTimeMinutes": round(total_minutes, 2),
        "averageSpeedKmh": round(float(route["totalLengthKm"]) / (total_minutes / 60), 2),
        "minimumUKCM": round(min(ukcs), 3) if ukcs else None,
        "minimumSpeedKmh": min(speeds) if speeds else None,
        "maximumSpeedKmh": max(speeds) if speeds else None,
        "warningCount": warning_count,
        "restrictedCount": restricted_count,
        "insufficientDataCount": insufficient_count,
        "speedAdjustmentCount": sum(bool(item["speedAdjusted"]) for item in segments),
        "overallStatus": overall,
    }


def run_simulation(
    *,
    route_id: str,
    vessel_id: str,
    departure_time: datetime,
    forecast_run_id: str,
    configuration: dict[str, Any],
) -> dict[str, Any]:
    route = get_route(route_id)
    vessel = get_vessel(vessel_id)
    forecast_run = get_forecast_run(forecast_run_id)
    if route is None:
        raise ValueError("Không tìm thấy tuyến mô phỏng")
    if vessel is None:
        raise ValueError("Không tìm thấy phương tiện mô phỏng")
    if forecast_run is None:
        raise ValueError("Không tìm thấy lượt dự báo GNN-LSTM")
    if departure_time.tzinfo is None or departure_time.utcoffset() is None:
        raise ValueError("departureTime phải có múi giờ")
    required_ukc = float(configuration.get("requiredUKC", 0.30))
    speed_step = float(configuration.get("speedStep", 2.0))
    if not 0.05 <= required_ukc <= 2.0:
        raise ValueError("requiredUKC phải nằm trong khoảng 0,05–2,0 m")
    if not 0.5 <= speed_step <= 5.0:
        raise ValueError("speedStep phải nằm trong khoảng 0,5–5 km/h")

    segments, nodes = recalculate_downstream(
        route=route,
        vessel=vessel,
        departure_time=departure_time,
        forecast_run_id=forecast_run_id,
        required_ukc=required_ukc,
        speed_step=speed_step,
    )
    summary = build_simulation_summary(
        route=route, departure=departure_time, segments=segments, nodes=nodes
    )
    simulation_id = f"sim-{uuid.uuid4().hex[:12]}"
    return {
        "id": simulation_id,
        "simulationId": simulation_id,
        "model": "GNN-LSTM",
        "dataMode": "MOCK",
        "dataNotice": MOCK_DATA_NOTICE,
        "route": route,
        "vessel": vessel,
        "forecastRun": forecast_run,
        "departureTime": departure_time.isoformat(),
        "eta": summary["eta"],
        "totalDistanceKm": route["totalLengthKm"],
        "totalTravelTimeMinutes": summary["totalTravelTimeMinutes"],
        "averageSpeedKmh": summary["averageSpeedKmh"],
        "minimumUKC": summary["minimumUKCM"],
        "segments": segments,
        "nodes": nodes,
        "timeline": build_journey_timeline(nodes),
        "speedProfile": build_speed_profile(segments),
        "warnings": build_warnings(segments),
        "summary": summary,
        "configuration": {
            "requiredUKC": required_ukc,
            "speedStep": speed_step,
            "simulationMode": str(configuration.get("simulationMode", "DEMO")),
        },
        "dataQuality": {
            "forecast": "MOCK",
            "bathymetry": "MOCK",
            "vessel": "MOCK",
            "squat": "MOCK",
            "ukcRule": "SCENARIO",
        },
        "downstreamRecalculated": True,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
    }


def run_mock_simulation(
    *, route_id: str, vessel_id: str, departure_time: datetime
) -> dict[str, Any]:
    """Backward-compatible shortcut for previous local integrations."""
    from .mock_journey_data import FORECAST_RUN

    return run_simulation(
        route_id=route_id,
        vessel_id=vessel_id,
        departure_time=departure_time,
        forecast_run_id=str(FORECAST_RUN["id"]),
        configuration={"requiredUKC": 0.30, "speedStep": 2.0, "simulationMode": "DEMO"},
    )
