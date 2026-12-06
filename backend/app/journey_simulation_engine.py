"""Sequential journey simulation engine for the research prototype.

All engineering/business calculations live here. React receives only the
result contract and never calculates squat, UKC, speed recommendations or
downstream arrival times.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .mock_journey_data import (
    MOCK_DATA_NOTICE,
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
    if draft is None or water_depth_m <= 0 or not vessel.get("widthM"):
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
    upper = min(float(segment["maxSpeedKmh"]), float(vessel["maxSpeedKmh"]),
                float(segment["defaultSpeedKmh"]), float(vessel["defaultSpeedKmh"]))
    lower = max(float(segment["minSpeedKmh"]), float(vessel["minSpeedKmh"]))
    if lower > upper:
        return []
    values: list[float] = []
    speed = upper
    while speed >= lower - 1e-8:
        values.append(round(max(lower, speed), 2))
        speed -= speed_step
    if not values or values[-1] != round(lower, 2):
        values.append(round(lower, 2))
    return values


def _clearance_input_issue(location, bed, level, assessment_level, draft):
    if bed is None or location.get("assessmentEligible") is False:
        return location.get("bathymetryIssue") or "Thiếu cao độ đáy để tính UKC."
    if draft is None:
        return "Thiếu mớn nước của tàu để tính UKC."
    if level is None:
        return "Thiếu mực nước dự báo tại thời điểm đi qua."
    if assessment_level is None:
        return "Thiếu cận dưới mực nước dự báo trong thời gian đi qua."
    return None


def _evaluate_candidate(
    *,
    segment: dict[str, Any],
    vessel: dict[str, Any],
    start_time: datetime,
    speed_kmh: float,
    forecast_run_id: str,
    required_ukc: float,
    water_level_provider: Callable = get_water_level,
) -> dict[str, Any]:
    required_ukc = max(required_ukc, float(segment.get("requiredUKCM") or 0))
    travel_minutes = calculate_travel_time(float(segment["lengthKm"]), speed_kmh)
    arrival = start_time + timedelta(minutes=travel_minutes)
    raw_level = water_level_provider(str(segment["endNodeId"]), arrival, forecast_run_id)
    reading = raw_level if isinstance(raw_level, dict) else {"predicted": raw_level, "lower": raw_level, "upper": raw_level}
    water_level = reading["predicted"]
    assessment_level = reading["lower"]
    # A conservative envelope over both endpoints and every forecast knot
    # bounds the whole assumed segment, including dips between arrival times.
    if isinstance(raw_level, dict):
        times = [start_time, arrival]
        cursor = start_time.replace(minute=(start_time.minute // 15) * 15, second=0, microsecond=0) + timedelta(minutes=15)
        while cursor < arrival:
            times.append(cursor)
            cursor += timedelta(minutes=15)
        sampled = []
        for at in times:
            start_reading = water_level_provider(str(segment["startNodeId"]), at, forecast_run_id)
            end_reading = water_level_provider(str(segment["endNodeId"]), at, forecast_run_id)
            left, right = start_reading["lower"], end_reading["lower"]
            sampled.append(None if left is None or right is None else min(left, right))
        assessment_level = min(sampled) if all(value is not None for value in sampled) else None
    draft = get_draft(vessel, segment)
    bed = segment.get("channelBedElevationM")
    issue = _clearance_input_issue(segment, bed, water_level, assessment_level, draft)
    if issue:
        return {
            "speedKmh": speed_kmh,
            "travelTimeMinutes": round(travel_minutes, 2),
            "arrivalTime": arrival.isoformat(),
            "waterLevelM": water_level,
            "lowerWaterLevelM": reading["lower"], "upperWaterLevelM": reading["upper"],
            "assessmentWaterLevelM": assessment_level,
            "availableDepthM": None,
            "draftM": draft,
            "squatM": None,
            "ukcM": None,
            "requiredUKCM": required_ukc,
            "passes": False,
            "status": "INSUFFICIENT_DATA",
            "reason": issue,
        }
    available_depth = calculate_available_depth(float(assessment_level), float(bed))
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
    threshold = segment.get("minimumWaterLevelM")
    passes = ukc is not None and ukc >= required_ukc and (threshold is None or assessment_level >= threshold)
    reason = None
    if available_depth <= 0:
        reason = "Cận dưới mực nước nằm dưới cao độ đáy của đoạn."
    elif squat is None:
        reason = "Thiếu chiều rộng tàu để tính độ lún khi chạy."
    return {
        "speedKmh": speed_kmh,
        "travelTimeMinutes": round(travel_minutes, 2),
        "arrivalTime": arrival.isoformat(),
        "waterLevelM": round(float(water_level), 3),
        "lowerWaterLevelM": reading["lower"], "upperWaterLevelM": reading["upper"],
        "assessmentWaterLevelM": assessment_level,
        "availableDepthM": round(available_depth, 3),
        "draftM": round(draft, 3),
        "squatM": squat,
        "ukcM": ukc,
        "requiredUKCM": required_ukc,
        "passes": passes,
        "status": "RESTRICTED" if available_depth <= 0 else "INSUFFICIENT_DATA" if ukc is None else "SAFE" if passes else "RESTRICTED",
        "reason": reason,
    }


def find_recommended_speed(
    *,
    segment: dict[str, Any],
    vessel: dict[str, Any],
    start_time: datetime,
    forecast_run_id: str,
    required_ukc: float,
    speed_step: float,
    water_level_provider: Callable = get_water_level,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    candidates = _speed_candidates(segment, vessel, speed_step)
    initial_speed = min(
        float(segment["defaultSpeedKmh"]),
        float(segment["maxSpeedKmh"]),
        float(vessel["maxSpeedKmh"]),
        float(vessel["defaultSpeedKmh"]),
    )
    initial = _evaluate_candidate(
        segment=segment,
        vessel=vessel,
        start_time=start_time,
        speed_kmh=initial_speed,
        forecast_run_id=forecast_run_id,
        required_ukc=required_ukc,
        water_level_provider=water_level_provider,
    )
    evaluations = [
        _evaluate_candidate(
            segment=segment,
            vessel=vessel,
            start_time=start_time,
            speed_kmh=speed,
            forecast_run_id=forecast_run_id,
            required_ukc=required_ukc,
            water_level_provider=water_level_provider,
        )
        for speed in candidates
    ]
    if not evaluations:
        initial["passes"] = False
        initial["status"] = "INSUFFICIENT_DATA"
        initial["ukcM"] = None
        initial["reason"] = initial["reason"] or "Giới hạn tốc độ của tàu và đoạn luồng không giao nhau."
        return initial, initial, [initial]
    feasible = next((item for item in evaluations if item["passes"]), None)
    if feasible is not None:
        return initial, feasible, evaluations
    # Without a feasible replacement, retain the configured speed for the
    # rejected scenario. Slowing anyway invents an adjustment that did not
    # satisfy UKC and can push later ETAs outside the forecast horizon.
    return initial, initial, evaluations


def recalculate_downstream(
    *,
    route: dict[str, Any],
    vessel: dict[str, Any],
    departure_time: datetime,
    forecast_run_id: str,
    required_ukc: float,
    speed_step: float,
    water_level_provider: Callable = get_water_level,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Evaluate ordered segments; each selected speed shifts every later timestamp."""
    segment_results: list[dict[str, Any]] = []
    node_results: list[dict[str, Any]] = []
    route_nodes = route["nodes"]
    first_node = route_nodes[0]
    raw_first = water_level_provider(first_node["id"], departure_time, forecast_run_id)
    first_reading = raw_first if isinstance(raw_first, dict) else {"predicted": raw_first, "lower": raw_first, "upper": raw_first}
    first_level = first_reading["predicted"]
    first_assessment = first_reading["lower"]
    first_bed = first_node.get("assessmentBedElevationM", first_node.get("channelBedElevationM"))
    first_draft = get_draft(vessel, first_node)
    first_issue = _clearance_input_issue(first_node, first_bed, first_level, first_assessment, first_draft)
    first_depth = (
        calculate_available_depth(first_assessment, float(first_bed))
        if first_assessment is not None and first_bed is not None and first_node.get("assessmentEligible") is not False
        else None
    )
    first_ukc = (
        round(first_depth - first_draft, 4)
        if first_depth is not None and first_draft is not None
        else None
    )
    first_required_ukc = max(required_ukc, first_node.get("minimumClearanceM") or 0)
    first_status = evaluate_segment_condition(ukc_m=first_ukc, required_ukc_m=first_required_ukc)
    if first_assessment is not None and first_node.get("minimumWaterLevelM") is not None and first_assessment < first_node["minimumWaterLevelM"]:
        first_status = "RESTRICTED"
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
            "lowerWaterLevelM": first_reading["lower"], "upperWaterLevelM": first_reading["upper"],
            "assessmentWaterLevelM": first_assessment, "assessmentBedElevationM": first_bed,
            "channelBedElevationM": first_node["channelBedElevationM"],
            "availableDepthM": round(first_depth, 3) if first_depth is not None else None,
            "vesselDraftM": vessel.get("draftM"),
            "squatM": 0.0 if first_depth is not None else None,
            "ukcM": first_ukc,
            "requiredUKCM": first_required_ukc,
            "minimumWaterLevelM": first_node.get("minimumWaterLevelM"),
            "status": first_status,
            "reason": first_issue or "Điểm khởi hành của kịch bản mô phỏng.",
            "dataMode": "MOCK",
        }
    )

    current_time = departure_time
    cumulative_minutes = 0.0
    for segment, end_node in zip(route["segments"], route_nodes[1:]):
        initial, selected, candidate_evaluations = find_recommended_speed(
            segment=segment,
            vessel=vessel,
            start_time=current_time,
            forecast_run_id=forecast_run_id,
            required_ukc=required_ukc,
            speed_step=speed_step,
            water_level_provider=water_level_provider,
        )
        adjusted = float(selected["speedKmh"]) < float(initial["speedKmh"]) - 1e-8
        status = evaluate_segment_condition(
            ukc_m=selected["ukcM"], required_ukc_m=selected["requiredUKCM"], adjusted=adjusted
        )
        if selected["status"] == "INSUFFICIENT_DATA":
            status = "INSUFFICIENT_DATA"
        elif selected["status"] == "RESTRICTED":
            status = "RESTRICTED"
        time_increase = max(
            0.0,
            float(selected["travelTimeMinutes"]) - float(initial["travelTimeMinutes"]),
        )
        if status == "RESTRICTED":
            reason = selected.get("reason") or f"Không tìm được tốc độ khả thi trong giới hạn cấu hình cho {segment['name']}."
            if selected["ukcM"] is not None and selected["ukcM"] < selected["requiredUKCM"]:
                reason += (f" UKC đánh giá cả đoạn {selected['ukcM']:.3f} m < yêu cầu {selected['requiredUKCM']:.3f} m"
                           f" (cận dưới mực nước {selected['assessmentWaterLevelM']:.3f} m;"
                           f" đáy cao nhất {segment['channelBedElevationM']:.3f} m;"
                           f" mớn nước {selected['draftM']:.3f} m; squat {selected['squatM']:.3f} m).")
        elif status == "INSUFFICIENT_DATA":
            reason = selected["reason"]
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
            "lowerWaterLevelM": selected["lowerWaterLevelM"], "upperWaterLevelM": selected["upperWaterLevelM"],
            "assessmentWaterLevelM": selected["assessmentWaterLevelM"],
            "availableDepthM": selected["availableDepthM"],
            "draftM": selected["draftM"],
            "initialSquatM": initial["squatM"],
            "squatM": selected["squatM"],
            "initialUKCM": initial["ukcM"],
            "ukcM": selected["ukcM"],
            "requiredUKCM": selected["requiredUKCM"],
            "status": status,
            "speedAdjusted": adjusted,
            "timeIncreaseMinutes": round(time_increase, 2),
            "reason": reason,
            "candidateEvaluations": candidate_evaluations,
            "dataMode": "MOCK",
        }
        segment_results.append(result)
        current_time = datetime.fromisoformat(str(selected["arrivalTime"]))
        cumulative_minutes = (current_time - departure_time).total_seconds() / 60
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
                "lowerWaterLevelM": selected["lowerWaterLevelM"], "upperWaterLevelM": selected["upperWaterLevelM"],
                "assessmentWaterLevelM": selected["assessmentWaterLevelM"],
                "assessmentBedElevationM": segment["channelBedElevationM"],
                "channelBedElevationM": end_node["channelBedElevationM"],
                "availableDepthM": selected["availableDepthM"],
                "vesselDraftM": selected["draftM"],
                "squatM": selected["squatM"],
                "ukcM": selected["ukcM"],
                "requiredUKCM": selected["requiredUKCM"],
                "minimumWaterLevelM": segment.get("minimumWaterLevelM"),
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
    *, route: dict[str, Any], departure: datetime, segments: list[dict[str, Any]], nodes: list[dict[str, Any]], bridge_checks=()
) -> dict[str, Any]:
    total_minutes = (datetime.fromisoformat(nodes[-1]["arrivalTime"]) - departure).total_seconds() / 60
    speeds = [float(item["recommendedSpeedKmh"]) for item in segments]
    ukcs = [float(item["ukcM"]) for item in segments if item["ukcM"] is not None]
    evaluated = [nodes[0], *segments, *bridge_checks]
    warning_count = sum(item["status"] == "WARNING" for item in evaluated)
    restricted_count = sum(item["status"] == "RESTRICTED" for item in evaluated)
    insufficient_count = sum(item["status"] == "INSUFFICIENT_DATA" for item in evaluated)
    overall = (
        "INSUFFICIENT_DATA"
        if insufficient_count
        else "RESTRICTED"
        if restricted_count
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
    context: Any = None,
) -> dict[str, Any]:
    route = context.route if context else get_route(route_id)
    vessel = context.vessel if context else get_vessel(vessel_id)
    forecast_run = context.forecast if context else get_forecast_run(forecast_run_id)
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
        water_level_provider=context.water_level if context else get_water_level,
    )
    bridge_checks = context.bridge_checks(nodes, departure_time) if context else []
    summary = build_simulation_summary(route=route, departure=departure_time, segments=segments, nodes=nodes, bridge_checks=bridge_checks)
    simulation_id = f"sim-{uuid.uuid4().hex[:12]}"
    result = {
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
        "bridgeChecks": bridge_checks,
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
    if context:
        from .journey_context import NOTICE
        result.update(model=forecast_run["modelName"], dataMode="LIVE_WITH_ASSUMPTIONS", dataNotice=route.get("dataNotice", NOTICE),
                      forecastIssue=context.snapshot.issue, assumptionVersion=route["assumptionVersion"], contextVersion=context.version)
        if context.snapshot.historical:
            result["dataMode"] = "HISTORICAL_WITH_ASSUMPTIONS"
        result["dataQuality"] = {"forecast": "MODEL" if not context.snapshot.issue else "UNAVAILABLE",
                                 "bathymetry": route["bathymetrySource"], "vessel": vessel["dataSource"],
                                 "squat": "ASSUMED_FORMULA", "ukcRule": "LOWER_BOUND_SCENARIO"}
        for item in [*segments, *nodes]:
            item["dataMode"] = result["dataMode"]
            item["bathymetrySource"] = route["bathymetrySource"]
    return result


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
