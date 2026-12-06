from datetime import datetime, timedelta, timezone
import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.app.decisions import run_decision
from backend.app.journey_context import ForecastSnapshot, assumed_route, evaluate_journey, latest_shared_forecast, utc
from backend.app.journey_simulation_api import SimulationRunRequest, run_journey_simulation, reset_simulation
from backend.app.models import Base, DecisionOption, ForecastRun, ForecastValue, ModelVersion, Station, Vessel
from backend.app.schemas import DecisionRequest
from backend.app.seed import seed_reference_data


def test_simulation_request_only_accepts_chau_doc_can_tho_route():
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="routeId"):
        SimulationRunRequest(routeId="another-route", vesselId="v1", departureTime=datetime.now(timezone.utc))


@pytest.fixture
def scenario(monkeypatch, tmp_path):
    # Legacy assumption tests never depend on a workstation's selected survey.
    monkeypatch.setattr("backend.app.survey_route.SURVEY_CONFIG", tmp_path / "unconfigured.json")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        seed_reference_data(db)
        db.get(ModelVersion, "baseline_temporal_v1").active = False
        db.add(ModelVersion(id="joint-test", name="Test joint forecast", kind="SPATIOTEMPORAL",
                            engine="torch_gnn_lstm_v1", version="1.2.0", active=True, status="operational"))
        vessel = db.get(Vessel, "v1")
        vessel.width_m, vessel.length_m, vessel.draft_m, vessel.speed_kmh = 10, 60, 2, 12
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        now = now.replace(minute=now.minute - now.minute % 15)
        run = ForecastRun(id="forecast-test", model_id="joint-test", generated_at=now,
                          data_cutoff_at=now, horizon_hours=24, status="completed")
        db.add(run)
        db.flush()
        for index, station_id in enumerate(("tc", "cd", "vn", "mt", "ct")):
            for step in range(1, 97):
                level = 2.8 + index * 0.04 + step * 0.001
                db.add(ForecastValue(forecast_run_id=run.id, station_id=station_id,
                                    target_at=now + timedelta(minutes=step * 15), predicted_level_m=level,
                                    lower_bound_m=level - .2, upper_bound_m=level + .2))
        db.commit()
        yield db, run, now + timedelta(minutes=30)
    engine.dispose()


def test_simulation_and_decision_share_every_arrival_level_and_ukc(scenario):
    db, run, departure = scenario
    simulation = run_journey_simulation(SimulationRunRequest(routeId="r1", vesselId="v1",
                                        departureTime=departure, forecastRunId=run.id), db)
    decision = run_decision(db, DecisionRequest(route_id="r1", vessel_id="v1", forecast_run_id=run.id,
                            search_start_at=departure, search_end_at=departure + timedelta(minutes=1), step_minutes=30))
    option = db.scalar(select(DecisionOption).where(DecisionOption.decision_run_id == decision.id))
    assert decision.forecast_run_id == simulation["forecastRun"]["id"]
    assert utc(option.eta_at) == datetime.fromisoformat(simulation["eta"])
    assert simulation["totalDistanceKm"] == 118
    assert simulation["vessel"]["draftM"] == 2
    assert simulation["dataQuality"]["forecast"] == "MODEL"
    for check, node in zip(json.loads(option.checks_json), simulation["nodes"], strict=True):
        assert check["arrival_at"] == node["arrivalTime"]
        assert check["predicted_level_m"] == node["waterLevelM"]
        assert check["ukc_m"] == node["ukcM"]
        margin = node["ukcM"] - node["requiredUKCM"]
        if node.get("minimumWaterLevelM") is not None:
            margin = min(margin, node["assessmentWaterLevelM"] - node["minimumWaterLevelM"])
        assert check["safety_margin_m"] == pytest.approx(margin)
    assert reset_simulation(simulation["id"]) is simulation


def test_custom_vessel_recommendation_replays_same_inputs_without_updating_saved_vessel(scenario):
    from backend.app.decisions import evaluate_departures
    from backend.app.schemas import JourneyVesselParameters, SimulationDecisionRequest

    db, run, departure = scenario
    parameters = JourneyVesselParameters(lengthM=75, widthM=13, draftM=2.7, speedKmh=10, airDraftM=4.2)
    request = SimulationDecisionRequest(route_id="r1", vessel_id="v1", forecast_run_id=run.id,
        search_start_at=departure, search_end_at=departure + timedelta(minutes=30),
        required_ukc_m=.4, speed_step_kmh=1, fill_bed_gaps=True, vessel_parameters=parameters)
    _, options, _ = evaluate_departures(db, request)
    for option in options:
        checks = json.loads(option.checks_json)
        simulation = run_journey_simulation(SimulationRunRequest(routeId="r1", vesselId="v1",
            departureTime=option.departure_at, forecastRunId=run.id, pinForecast=True,
            contextVersion=checks[0]["context_version"], vesselParameters=parameters,
            configuration={"requiredUKC": .4, "speedStep": 1, "fillBedGaps": True}), db)
        assert simulation["vesselParameters"] == parameters.model_dump()
        assert simulation["vessel"]["lengthM"] == 75
        assert simulation["vessel"]["widthM"] == 13
        assert simulation["vessel"]["draftM"] == 2.7
        assert simulation["vessel"]["maxSpeedKmh"] == 10
        assert simulation["vessel"]["airDraftM"] == 4.2
        assert simulation["dataQuality"]["vessel"] == "OPERATOR_INPUT"
        assert option.eta_at == datetime.fromisoformat(simulation["eta"])
        for check, node in zip(checks, simulation["nodes"], strict=True):
            assert check["arrival_at"] == node["arrivalTime"]
            assert check["ukc_m"] == node["ukcM"]
            assert node["vesselDraftM"] == 2.7
    db.commit()
    db.expire_all()
    saved = db.get(Vessel, "v1")
    assert (saved.length_m, saved.width_m, saved.draft_m, saved.speed_kmh) == (60, 10, 2, 12)


def test_replay_rejects_changed_or_omitted_custom_vessel_parameters(scenario):
    from backend.app.schemas import JourneyVesselParameters

    db, run, departure = scenario
    parameters = JourneyVesselParameters(lengthM=75, widthM=13, draftM=2.7, speedKmh=10)
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure,
                              vessel_parameters=parameters)
    for changed in (None, parameters.model_copy(update={"draftM": 3})):
        with pytest.raises(ValueError, match="đã thay đổi"):
            evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure,
                             forecast_id=run.id, expected_context_version=result["contextVersion"],
                             vessel_parameters=changed)


def test_bridge_constraints_rank_departures_and_replay_the_same_checks(scenario, monkeypatch):
    from backend.app.decisions import evaluate_departures
    from backend.app.schemas import JourneyVesselParameters, SimulationDecisionRequest

    db, run, departure = scenario
    route = assumed_route(db, "r1")
    route["surveyIntegration"] = {"datum": "test-datum", "waterOffsets": dict.fromkeys(("tc", "cd", "vn", "mt", "ct"), 0)}
    monkeypatch.setattr("backend.app.journey_context.simulation_route", lambda *args: route)
    bridge = {"id": "test-bridge", "name": "Cầu thử", "datum": "test-datum", "source": "test",
              "chainageKm": 1, "deckLengthM": 20, "spanWidthM": 75, "soffitElevationM": 14,
              "minimumAirGapM": .5, "requiredLateralClearanceM": 2, "assumed": True}
    profile = {"waterDatum": "test-datum", "bridges": [bridge], "vesselHeight": None}
    monkeypatch.setattr("backend.app.journey_context.load_longitudinal_profile", lambda *args: (profile, None))

    parameters = JourneyVesselParameters(lengthM=60, widthM=10, draftM=1.5, speedKmh=12, airDraftM=8)
    probe = SimulationDecisionRequest(vessel_id="v1", forecast_run_id=run.id, search_start_at=departure,
        search_end_at=departure + timedelta(hours=3), step_minutes=60, check_bridges=True, vessel_parameters=parameters)
    _, options, _ = evaluate_departures(db, probe)
    assert len(options) == 4 and all(option.feasible for option in options)
    middle = [json.loads(option.checks_json)[-1]["assessment_level_m"] for option in options[1:3]]
    threshold = 14 - .5 - sum(middle) / 2
    request = probe.model_copy(update={"vessel_parameters": parameters.model_copy(update={"airDraftM": threshold})})
    ranked, options, _ = evaluate_departures(db, request)
    assert [option.feasible for option in options] == [True, True, False, False]
    assert [option.rank for option in options] == [1, 2, None, None]
    assert ranked.selected_departure_at == departure
    assert options[2].bottleneck_name == "Cầu thử" and "hở đỉnh" in options[2].rejection_reason
    for option in options:
        checks = json.loads(option.checks_json)
        replay = run_journey_simulation(SimulationRunRequest(vesselId="v1", forecastRunId=run.id, pinForecast=True,
            departureTime=option.departure_at, contextVersion=checks[0]["context_version"],
            vesselParameters=request.vessel_parameters, configuration={"checkBridges": True}), db)
        assert replay["bridgeChecks"] == [checks[-1]["bridge_check"]]
        assert datetime.fromisoformat(replay["eta"]) == option.eta_at
        assert replay["configuration"]["checkBridges"] is True

    _, deadline_options, _ = evaluate_departures(db, request.model_copy(update={"deadline_at": options[0].eta_at}))
    assert [option.feasible for option in deadline_options] == [True, False, False, False]
    assert "hạn cập bến" in deadline_options[1].rejection_reason

    profile["defaultVesselHeight"] = {"airDraftM": 5., "source": "Giả lập"}
    for supplied in (None, parameters.model_copy(update={"airDraftM": None}), parameters):
        _, results, _ = evaluate_departures(db, probe.model_copy(update={"vessel_parameters": supplied}))
        check = json.loads(results[0].checks_json)[-1]
        replay = run_journey_simulation(SimulationRunRequest(vesselId="v1", forecastRunId=run.id, pinForecast=True,
            departureTime=results[0].departure_at, contextVersion=check["context_version"], vesselParameters=supplied,
            includeLongitudinalProfile=True, configuration={"checkBridges": True}), db)
        height = supplied.airDraftM if supplied and supplied.airDraftM else 5.
        assert replay["bridgeChecks"][0] == check["bridge_check"]
        assert check["bridge_check"]["airDraftM"] == replay["longitudinalProfile"]["vesselHeight"]["airDraftM"] == height
        assert replay["vessel"]["airDraftAssumed"] == (height == 5.)
        assert check["bridge_check"]["status"] == "SAFE"


@pytest.mark.parametrize("invalid", [
    {"lengthM": 0}, {"widthM": -1}, {"widthM": 61}, {"draftM": 21},
    {"speedKmh": 101}, {"draftM": float("nan")}, {"lengthM": float("inf")}, {"airDraftM": 0},
])
def test_journey_endpoints_validate_custom_vessel_parameters(invalid):
    from pydantic import ValidationError
    from backend.app.schemas import SimulationDecisionRequest

    parameters = {"lengthM": 60, "widthM": 10, "draftM": 2, "speedKmh": 12, **invalid}
    departure = datetime.now(timezone.utc)
    with pytest.raises(ValidationError):
        SimulationRunRequest(vesselId="v1", departureTime=departure, vesselParameters=parameters)
    with pytest.raises(ValidationError):
        SimulationDecisionRequest(vessel_id="v1", search_start_at=departure,
            search_end_at=departure + timedelta(hours=1), vessel_parameters=parameters)


def test_forecast_temporal_interpolation_and_no_extrapolation(scenario):
    db, run, departure = scenario
    snapshot = ForecastSnapshot(db, run)
    node = assumed_route(db, "r1")["nodes"][0]
    left = snapshot.reading(node, departure)
    right = snapshot.reading(node, departure + timedelta(minutes=15))
    middle = snapshot.reading(node, departure + timedelta(minutes=7, seconds=30))
    assert middle["predicted"] == pytest.approx((left["predicted"] + right["predicted"]) / 2)
    assert middle["lower"] < middle["predicted"]
    assert snapshot.reading(node, snapshot.end + timedelta(seconds=1))["predicted"] is None


def test_playback_samples_follow_the_exact_simulation_snapshot(scenario):
    db, run, departure = scenario
    request = dict(routeId="r1", vesselId="v1", departureTime=departure, forecastRunId=run.id)
    original = run_journey_simulation(SimulationRunRequest(**request), db)
    result = run_journey_simulation(SimulationRunRequest(**request, includePlaybackHydrology=True), db)
    assert "playbackHydrology" not in original
    assert result["segments"] == original["segments"]
    hydrology = result["playbackHydrology"]
    times = [datetime.fromisoformat(timestamp) for timestamp in hydrology["timestamps"]]
    assert times == sorted(set(times)) and departure in times
    assert set(hydrology["stations"]) == {"cd", "ct", "mt", "tc", "vn"}
    snapshot = ForecastSnapshot(db, run)
    sample_index = times.index(departure)
    for node in result["route"]["nodes"]:
        expected = snapshot.reading(node, departure)
        assert hydrology["nodes"][node["id"]][sample_index] == [expected["predicted"], expected["lower"], expected["upper"]]
    assert hydrology["stations"]["cd"] == hydrology["nodes"][result["route"]["nodes"][0]["id"]]

    run.data_cutoff_at -= timedelta(days=1)
    db.commit()
    unavailable = run_journey_simulation(SimulationRunRequest(**request, includePlaybackHydrology=True), db)
    assert unavailable["playbackHydrology"] is None


def test_deeper_assumed_route_is_stable_and_respects_explicit_bed(scenario):
    from backend.app.models import Route
    db, _, _ = scenario
    route = assumed_route(db, "r1")
    beds = [node["channelBedElevationM"] for node in route["nodes"]]
    assert (min(beds), max(beds)) == pytest.approx((-3.85, -3.19))
    assert beds[3] == pytest.approx(-3.19)  # Preserve the Vam Nao bottleneck.
    assert assumed_route(db, "r1") == route  # Never deepen again on each request.

    db.get(Route, "r1").waypoints[0].bottom_elevation_m = -2.0
    db.commit()
    overridden = assumed_route(db, "r1")
    assert overridden["nodes"][0]["channelBedElevationM"] == -2.0
    assert overridden["segments"][0]["channelBedElevationM"] == -2.0
    assert overridden["nodes"][3]["channelBedElevationM"] == beds[3]
    assert overridden["assumptionVersion"] != route["assumptionVersion"]


def test_switching_model_never_relabels_previous_model_forecast(scenario):
    db, run, departure = scenario
    db.get(ModelVersion, "joint-test").active = False
    db.get(ModelVersion, "baseline_temporal_v1").active = True
    db.commit()
    assert latest_shared_forecast(db) is None
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure, forecast_id=run.id)
    assert result["dataQuality"]["forecast"] == "UNAVAILABLE"
    assert all(node["waterLevelM"] is None for node in result["nodes"])
    assert result["summary"]["overallStatus"] == "INSUFFICIENT_DATA"


@pytest.mark.parametrize(("fault", "reason_text"), [
    ("expired", "Dự báo đã hết hạn"),
    ("stale_input", "Quan trắc đầu vào đã cũ"),
    ("stale_run", "dự báo đã cũ"),
    ("missing_width", "Thiếu chiều rộng tàu"),
    ("missing_bounds", "Thiếu cận dưới mực nước dự báo"),
    ("short_horizon", "Thời gian đi qua vượt quá thời hạn dự báo"),
])
def test_missing_or_stale_data_cannot_produce_feasible_journey(scenario, fault, reason_text):
    db, run, departure = scenario
    if fault == "expired":
        for value in db.scalars(select(ForecastValue)):
            value.target_at -= timedelta(days=30)
    elif fault == "stale_input":
        run.data_cutoff_at -= timedelta(days=1)
    elif fault == "stale_run":
        run.generated_at -= timedelta(hours=2)
    elif fault == "missing_width":
        db.get(Vessel, "v1").width_m = None
    elif fault == "short_horizon":
        for value in db.scalars(select(ForecastValue).where(ForecastValue.target_at > departure + timedelta(minutes=15))):
            db.delete(value)
    else:
        for value in db.scalars(select(ForecastValue)):
            value.lower_bound_m = None
    db.commit()
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure)
    assert result["summary"]["overallStatus"] == "INSUFFICIENT_DATA"
    decision = run_decision(db, DecisionRequest(route_id="r1", vessel_id="v1", search_start_at=departure,
                            search_end_at=departure + timedelta(minutes=1), step_minutes=30))
    assert decision.status == "insufficient_data"
    assert decision.selected_departure_at is None
    option = db.scalar(select(DecisionOption).where(DecisionOption.decision_run_id == decision.id))
    assert reason_text in option.rejection_reason


def test_assessment_uses_lower_bound_even_if_central_prediction_is_high(scenario):
    db, run, departure = scenario
    for value in db.scalars(select(ForecastValue)):
        value.lower_bound_m = -2
    db.commit()
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure)
    assert result["nodes"][0]["waterLevelM"] > 2
    assert result["summary"]["overallStatus"] == "RESTRICTED"


@pytest.mark.parametrize("lower_level,needs_slowing", [(.55, False), (.47, True)])
def test_feasible_decision_preserves_ukc_and_speed_warnings(scenario, lower_level, needs_slowing):
    from backend.app.main import _decision_out
    db, run, departure = scenario
    db.get(Vessel, "v1").draft_m = 3.3
    for value in db.scalars(select(ForecastValue)):
        value.lower_bound_m = lower_level
    db.commit()
    simulation = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure)
    assert simulation["summary"]["overallStatus"] == "CAUTION"
    assert bool(simulation["summary"]["speedAdjustmentCount"]) is needs_slowing
    decision = run_decision(db, DecisionRequest(route_id="r1", vessel_id="v1", search_start_at=departure,
                            search_end_at=departure + timedelta(minutes=1), step_minutes=30))
    option = _decision_out(db, decision).options[0]
    assert decision.status == "completed"
    assert option.feasible and option.rank == 1 and option.status == "caution"
    for check, node in zip(option.checks, simulation["nodes"], strict=True):
        assert (check.status == "caution") == (node["status"] == "WARNING")


def test_gap_in_one_station_is_not_interpolated_across_multiple_steps(scenario):
    db, run, departure = scenario
    removed = db.scalar(select(ForecastValue).where(ForecastValue.station_id == "cd", ForecastValue.target_at == departure))
    db.delete(removed)
    db.commit()
    snapshot = ForecastSnapshot(db, run)
    node = assumed_route(db, "r1")["nodes"][0]
    assert snapshot.reading(node, departure)["predicted"] is None
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure)
    assert result["summary"]["overallStatus"] == "INSUFFICIENT_DATA"


def test_spatial_forecasts_match_shared_node_estimates(scenario):
    from backend.app.forecasting import _create_spatial_forecasts
    from backend.app.models import SpatialForecast
    db, run, departure = scenario
    stations = {station.id: station for station in db.scalars(select(Station))}
    values = list(db.scalars(select(ForecastValue).where(ForecastValue.target_at == departure)))
    _create_spatial_forecasts(db, run, {departure: [(stations[v.station_id], v.predicted_level_m) for v in values]})
    db.commit()
    snapshot = ForecastSnapshot(db, run)
    nodes = {f"{node['latitude']:.6f}:{node['longitude']:.6f}": node for node in assumed_route(db, "r1")["nodes"]}
    for value in db.scalars(select(SpatialForecast)):
        assert value.estimated_level_m == pytest.approx(snapshot.reading(nodes[value.node_key], departure)["predicted"], abs=0.00005)


def test_changed_vessel_configuration_cannot_silently_replay_old_analysis(scenario):
    db, run, departure = scenario
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure)
    db.get(Vessel, "v1").draft_m += .2
    db.commit()
    with pytest.raises(ValueError, match="đã thay đổi"):
        evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure,
                         expected_context_version=result["contextVersion"])


def test_dip_between_node_arrivals_is_checked(scenario):
    db, run, departure = scenario
    for point in db.scalars(select(ForecastValue).where(ForecastValue.target_at == departure + timedelta(minutes=15))):
        point.lower_bound_m = -2
    db.commit()
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure)
    assert result["segments"][0]["waterLevelM"] > 2
    assert result["segments"][0]["assessmentWaterLevelM"] == pytest.approx(-2)
    assert result["segments"][0]["status"] == "RESTRICTED"


def test_latest_decision_invalidates_when_profile_changes_and_serializes_utc(scenario):
    from backend.app.main import latest_decision, _decision_out, _forecast_out
    db, run, departure = scenario
    decision = run_decision(db, DecisionRequest(route_id="r1", vessel_id="v1", search_start_at=departure,
                            search_end_at=departure + timedelta(minutes=1), step_minutes=30))
    assert latest_decision(db) is not None
    assert _decision_out(db, decision).options[0].departure_at.utcoffset() == timedelta(0)
    assert _forecast_out(db, run).values[0].target_at.utcoffset() == timedelta(0)
    db.get(Vessel, "v1").draft_m += .1
    db.commit()
    assert latest_decision(db) is None


def test_operator_waypoint_threshold_is_shared_by_simulation_and_decision(scenario):
    from backend.app.models import Route
    db, run, departure = scenario
    route = db.get(Route, "r1")
    route.waypoints[0].minimum_water_level_m = 4.0
    db.commit()
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure)
    assert result["nodes"][0]["status"] == "RESTRICTED"
    decision = run_decision(db, DecisionRequest(route_id="r1", vessel_id="v1", search_start_at=departure,
                            search_end_at=departure + timedelta(minutes=1), step_minutes=30))
    assert decision.status == "no_feasible_option"
    option = db.scalar(select(DecisionOption).where(DecisionOption.decision_run_id == decision.id))
    assert json.loads(option.checks_json)[0]["required_level_m"] == 4.0
    assert option.minimum_safety_margin_m < 0


def _historical_observations(db, *, missing_station=None):
    from backend.app.models import Observation
    departure = datetime(2026, 9, 3, tzinfo=timezone.utc)
    origin = departure - timedelta(minutes=15)
    db.get(ModelVersion, "joint-test").active = False
    db.get(ModelVersion, "baseline_temporal_v1").active = True
    db.get(ForecastRun, "forecast-test").model_id = "baseline_temporal_v1"
    for station_id in ("tc", "cd", "vn", "mt", "ct"):
        if station_id == missing_station:
            continue
        for step in range(16):
            db.add(Observation(station_id=station_id, observed_at=origin - timedelta(minutes=(15-step)*15),
                               water_level_m=4.5 + step*.001, quality_status="valid", source="test-history"))
        # If future observations leak into inference, this spike changes its output.
        db.add(Observation(station_id=station_id, observed_at=departure + timedelta(hours=1),
                           water_level_m=99, quality_status="valid", source="test-future"))
    db.commit()
    return departure


def test_old_departure_reconstructs_causal_forecast_without_expiry_or_future_leakage(scenario):
    db, live, _ = scenario
    departure = _historical_observations(db)
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure,
                              forecast_id=live.id, include_playback_hydrology=True)  # Ignore a stale UI default for another date.
    metadata = result["forecastRun"]
    assert metadata["mode"] == "HISTORICAL"
    assert metadata["available"] is True
    assert datetime.fromisoformat(metadata["dataCutoffAt"]) < departure
    assert result["dataMode"] == "HISTORICAL_WITH_ASSUMPTIONS"
    assert all(node["waterLevelM"] is not None and node["waterLevelM"] < 10 for node in result["nodes"])
    assert result["summary"]["overallStatus"] in {"SUITABLE", "CAUTION"}
    assert departure.isoformat() in result["playbackHydrology"]["timestamps"]
    assert max(value[0] for value in result["playbackHydrology"]["stations"]["cd"] if value[0] is not None) < 10
    assert latest_shared_forecast(db).id == live.id


def test_historical_recommendation_and_simulation_share_cache_and_timeline(scenario):
    from sqlalchemy import func
    db, live, _ = scenario
    departure = _historical_observations(db)
    decision = run_decision(db, DecisionRequest(route_id="r1", vessel_id="v1", search_start_at=departure,
                            search_end_at=departure + timedelta(hours=1), step_minutes=30))
    assert decision.status == "completed"
    count = db.scalar(select(func.count()).select_from(ForecastRun))
    option = db.scalar(select(DecisionOption).where(DecisionOption.decision_run_id == decision.id, DecisionOption.rank == 1))
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=utc(option.departure_at), forecast_id=decision.forecast_run_id)
    assert result["forecastRun"]["id"] == decision.forecast_run_id
    assert datetime.fromisoformat(result["eta"]) == utc(option.eta_at)
    assert db.scalar(select(func.count()).select_from(ForecastRun)) == count
    assert all(check["ukc_m"] == node["ukcM"] for check, node in zip(json.loads(option.checks_json), result["nodes"], strict=True))


def test_historical_missing_station_remains_insufficient(scenario):
    db, _, _ = scenario
    departure = _historical_observations(db, missing_station="vn")
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure)
    assert result["forecastRun"]["mode"] == "HISTORICAL"
    assert result["forecastRun"]["available"] is False
    assert result["summary"]["overallStatus"] == "INSUFFICIENT_DATA"
    assert all(node["waterLevelM"] is None for node in result["nodes"])


def test_historical_runs_are_excluded_from_live_reconciliation_and_future_journeys(scenario):
    from backend.app.forecasting import evaluate_due_forecasts
    db, _, future_departure = scenario
    departure = _historical_observations(db)
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure)
    assert evaluate_due_forecasts(db) == 0
    with pytest.raises(ValueError, match="lịch sử"):
        evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=future_departure,
                         forecast_id=result["forecastRun"]["id"])


def test_sourced_reference_profiles_update_only_untouched_legacy_records(scenario):
    from backend.app.seed import VESSEL_REFERENCE_URL, MRC_VESSEL_URL, JICA_VESSEL_URL
    db, _, _ = scenario
    old = db.get(Vessel, "v2")
    old.name, old.source_url, old.draft_m = "Hồ sơ tham chiếu sà lan 1.500 DWT", VESSEL_REFERENCE_URL, 3.0
    old.length_m = old.width_m = None
    old.capacity_teu = 120
    custom = db.get(Vessel, "v3")
    custom.name, custom.source_url, custom.draft_m = "Hồ sơ tham chiếu sà lan 2.000 DWT", VESSEL_REFERENCE_URL, 3.8
    custom.length_m = custom.width_m = None
    custom.capacity_teu = 160
    custom.minimum_under_keel_clearance_m = .5
    db.commit()
    seed_reference_data(db)
    db.commit()
    assert (old.length_m, old.width_m, old.draft_m, old.capacity_teu) == (60, 11.5, 3.6, 73)
    assert old.source_url == JICA_VESSEL_URL
    assert custom.width_m is None and custom.minimum_under_keel_clearance_m == .5


def test_known_exposed_bed_is_restricted_not_missing_data(scenario):
    db, run, departure = scenario
    for point in db.scalars(select(ForecastValue)):
        point.lower_bound_m = -5
    db.commit()
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure)
    assert result["summary"]["overallStatus"] == "RESTRICTED"
    assert result["summary"]["insufficientDataCount"] == 0
    decision = run_decision(db, DecisionRequest(route_id="r1", vessel_id="v1", search_start_at=departure,
                            search_end_at=departure + timedelta(minutes=1), step_minutes=30))
    assert decision.status == "no_feasible_option"


def test_rejected_scenario_does_not_invent_successful_speed_adjustments(scenario):
    db, run, departure = scenario
    for point in db.scalars(select(ForecastValue)):
        point.lower_bound_m = -2
    db.commit()
    result = evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure)
    assert result["summary"]["overallStatus"] == "RESTRICTED"
    assert result["summary"]["speedAdjustmentCount"] == 0
    assert all(segment["recommendedSpeedKmh"] == segment["initialSpeedKmh"] for segment in result["segments"])
