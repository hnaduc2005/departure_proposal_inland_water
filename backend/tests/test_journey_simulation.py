from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from backend.app.journey_simulation_engine import run_mock_simulation
from backend.app.main import app
from backend.app.mock_journey_data import (
    FORECAST_RUN,
    MOCK_DATA_NOTICE,
    NODES,
    forecast_values,
    get_water_level,
    simulation_config,
)


DEPARTURE = datetime.fromisoformat("2026-09-21T08:00:00+07:00")


def test_mock_config_has_consistent_route_graph() -> None:
    config = simulation_config()
    route = config["routes"][0]

    assert config["dataMode"] == "MOCK"
    assert config["dataNotice"] == MOCK_DATA_NOTICE
    assert config["model"] == "GNN-LSTM"
    assert len(config["vessels"]) == 3
    assert len(route["nodes"]) == 12
    assert len(route["segments"]) == 11
    assert sum(item["lengthKm"] for item in route["segments"]) == pytest.approx(
        route["totalLengthKm"]
    )
    assert all(
        segment["startNodeId"] == route["nodes"][index]["id"]
        and segment["endNodeId"] == route["nodes"][index + 1]["id"]
        for index, segment in enumerate(route["segments"])
    )


def test_gnn_lstm_mock_is_timestamped_spatial_and_deterministic() -> None:
    values = forecast_values(str(FORECAST_RUN["id"]))
    assert len(values) == 97 * 12
    first_timestamp = FORECAST_RUN["forecastStartTime"]
    first_slice = [item for item in values if item["timestamp"] == first_timestamp]
    assert len(first_slice) == 12
    assert len({item["waterLevel"] for item in first_slice}) > 5
    assert values == forecast_values(str(FORECAST_RUN["id"]))


def test_water_level_interpolates_between_forecast_steps() -> None:
    node_id = str(NODES[3]["id"])
    at_0900 = datetime.fromisoformat("2026-09-21T09:00:00+07:00")
    at_0915 = at_0900 + timedelta(minutes=15)
    at_0907 = at_0900 + timedelta(minutes=7, seconds=30)
    low = get_water_level(node_id, at_0900, str(FORECAST_RUN["id"]))
    high = get_water_level(node_id, at_0915, str(FORECAST_RUN["id"]))
    middle = get_water_level(node_id, at_0907, str(FORECAST_RUN["id"]))
    assert low is not None and high is not None and middle is not None
    assert middle == pytest.approx((low + high) / 2, abs=1e-4)


def test_engine_reduces_speed_at_bottleneck_and_recalculates_downstream() -> None:
    result = run_mock_simulation(
        route_id="r1", vessel_id="vessel-01", departure_time=DEPARTURE
    )
    bottleneck = result["segments"][2]

    assert result["downstreamRecalculated"] is True
    assert bottleneck["classification"] == "BOTTLENECK"
    assert bottleneck["initialSpeedKmh"] == 12
    assert bottleneck["recommendedSpeedKmh"] == 8
    assert bottleneck["initialUKCM"] < bottleneck["requiredUKCM"]
    assert bottleneck["ukcM"] >= bottleneck["requiredUKCM"]
    assert bottleneck["initialSquatM"] > bottleneck["squatM"]
    assert bottleneck["timeIncreaseMinutes"] > 0
    assert result["nodes"][-1]["arrivalTime"] == result["eta"]
    assert result["summary"]["speedAdjustmentCount"] >= 1


def test_candidate_squat_increases_with_speed() -> None:
    result = run_mock_simulation(
        route_id="r1", vessel_id="vessel-01", departure_time=DEPARTURE
    )
    candidates = result["segments"][2]["candidateEvaluations"]
    ordered = sorted(candidates, key=lambda item: item["speedKmh"])
    assert all(
        ordered[index]["squatM"] < ordered[index + 1]["squatM"]
        for index in range(len(ordered) - 1)
    )


def test_fail_case_does_not_force_safe_status() -> None:
    result = run_mock_simulation(
        route_id="r1", vessel_id="vessel-02", departure_time=DEPARTURE
    )
    assert result["summary"]["restrictedCount"] > 0
    assert result["summary"]["overallStatus"] == "RESTRICTED"
    assert any("Không tìm được tốc độ khả thi" in item["message"] for item in result["warnings"])
    for segment in result["segments"]:
        if segment["ukcM"] is not None and segment["ukcM"] < segment["requiredUKCM"]:
            assert f"UKC đánh giá cả đoạn {segment['ukcM']:.3f} m" in segment["reason"]
            assert f"squat {segment['squatM']:.3f} m" in segment["reason"]


def test_journey_api_routes_are_registered() -> None:
    paths = {route.path for route in app.routes}
    assert "/api/simulation/config" in paths
    assert "/api/simulation/run" in paths
    assert "/api/simulation/{simulation_id}" in paths
    assert "/api/simulation/{simulation_id}/reset" in paths
    assert "/api/simulation/water-level" in paths
    assert "/api/routes/{route_id}" in paths
    assert "/api/routes/{route_id}/nodes" in paths
    assert "/api/routes/{route_id}/segments" in paths
    assert "/api/forecast/runs" in paths
    assert "/api/forecast/{run_id}" in paths
