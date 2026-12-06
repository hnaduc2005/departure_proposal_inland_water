import json
from datetime import timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from pyproj import Transformer
from sqlalchemy import select

from backend.app.bathymetry import BathymetryError
from backend.app.decisions import run_decision
from backend.app.journey_context import JourneyContext, evaluate_journey
from backend.app.journey_simulation_api import SimulationRunRequest, run_journey_simulation
from backend.app.models import DecisionOption, DecisionRun
from backend.app.schemas import DecisionRequest, SimulationDecisionRequest
from backend.tests.test_shared_journey import scenario


@pytest.fixture
def source(tmp_path, monkeypatch):
    reverse = Transformer.from_crs(32648, 4326, always_xy=True)
    xy = np.column_stack((500000 + np.arange(0, 3001, 250), np.full(13, 1180000.)))
    coordinates = np.column_stack((xy, np.full(13, -4.)))
    lon, lat = reverse.transform(*xy[[0, -1]].T)
    geometry = {"routeId": "r1", "surveyedNavigationCenterline": False,
                "geometrySource": "Fixture network", "sourceUrl": "https://example.org/river",
                "geometry": [[float(y), float(x)] for x, y in zip(lon, lat)]}
    (tmp_path / "route.json").write_text(json.dumps(geometry))
    cfg = {"enabled": True, "route_id": "r1", "geometry_file": "route.json",
           "sample_step_m": 250, "node_step_m": 1000, "search_radius_m": 10, "water_alignment": None}
    path = tmp_path / "simulation_survey.json"
    source = SimpleNamespace(vertical_datum="Hon Dau mean sea level", survey_year=2018,
                             name="Synthetic survey", source_url="https://example.org/survey", license="test")

    def configure(*, aligned=False, gap=False, shoal=False, offset=0.0):
        values = coordinates.copy()
        if gap:
            values = np.delete(values, 6, axis=0)  # Missing 1.5 km blocks its segment.
        if shoal:
            values = np.vstack((values, [500500, 1180005, 2.5]))
        lon, lat = reverse.transform(*values[:, :2].T)
        survey = SimpleNamespace(coordinates=values, geographic=np.column_stack((lon, lat)),
                                 record_ids=np.arange(len(values)), source=source,
                                 metadata={"version": f"fixture-{gap}-{shoal}-{offset}"})
        monkeypatch.setattr("backend.app.survey_route.load_survey", lambda: survey)
        cfg["water_alignment"] = {"verified": True, "target_datum": source.vertical_datum,
            "stations": {station: {"offset_to_bed_datum_m": offset, "evidence": "Documented fixture transformation"}
                         for station in ("tc", "cd", "vn", "mt", "ct")}} if aligned else None
        path.write_text(json.dumps(cfg), encoding="utf-8")
        monkeypatch.setattr("backend.app.survey_route.SURVEY_CONFIG", path)
        return cfg, path

    return configure


def run(db, forecast, departure):
    return run_journey_simulation(SimulationRunRequest(routeId="r1", vesselId="v1", forecastRunId=forecast.id,
        departureTime=departure, includeLongitudinalProfile=True, includePlaybackHydrology=True), db)


def test_visible_soundings_cannot_produce_depth_without_datum_alignment(scenario, source):
    db, forecast, departure = scenario
    source()
    result = run(db, forecast, departure)
    assert result["route"]["bathymetrySource"] == "SURVEY_POINTS"
    assert result["totalDistanceKm"] == pytest.approx(3, abs=1e-8)
    assert result["route"]["surveyIntegration"]["coveragePercent"] == 100
    assert result["longitudinalProfile"]["bed"] is None  # Not fabricated cross sections.
    assert len(result["longitudinalProfile"]["sampledBed"]["samples"]) >= 13
    assert all(n["waterLevelM"] is not None for n in result["nodes"])
    assert all(n["availableDepthM"] is None and n["ukcM"] is None for n in result["nodes"])
    assert result["summary"]["overallStatus"] == "INSUFFICIENT_DATA"
    decision = run_decision(db, DecisionRequest(route_id="r1", vessel_id="v1", forecast_run_id=forecast.id,
        search_start_at=departure, search_end_at=departure + timedelta(minutes=1), step_minutes=30))
    assert decision.status == "insufficient_data"
    assert not db.scalar(select(DecisionOption).where(DecisionOption.decision_run_id == decision.id)).feasible


def test_verified_offsets_shift_snapshot_and_bounds_once_in_every_consumer(scenario, source):
    db, forecast, departure = scenario
    source(aligned=True, offset=1.25)
    context = JourneyContext(db, "r1", "v1", forecast.id)
    node = context.route["nodes"][1]
    raw = context.snapshot.reading(node, departure)
    aligned = context.water_level(node["id"], departure, forecast.id)
    for key in ("predicted", "lower", "upper"):
        assert aligned[key] == pytest.approx(raw[key] + 1.25)
    result = run(db, forecast, departure)
    assert result["longitudinalProfile"]["waterDatum"] == "Hon Dau mean sea level"
    assert result["nodes"][0]["waterLevelM"] == round(context.snapshot.reading(context.route["nodes"][0], departure)["predicted"] + 1.25, 3)
    assert all(n["ukcM"] is not None for n in result["nodes"])
    assert result["playbackHydrology"]["nodes"][node["id"]][1][0] == pytest.approx(aligned["predicted"])
    assert result["playbackHydrology"]["stations"]["cd"][1][0] == pytest.approx(context.snapshot.reading({"stationId": "cd"}, departure)["predicted"])
    decision = run_decision(db, DecisionRequest(route_id="r1", vessel_id="v1", forecast_run_id=forecast.id,
        search_start_at=departure, search_end_at=departure + timedelta(minutes=1), step_minutes=30))
    option = db.scalar(select(DecisionOption).where(DecisionOption.decision_run_id == decision.id))
    for check, simulated in zip(json.loads(option.checks_json), result["nodes"], strict=True):
        assert check["ukc_m"] == simulated["ukcM"]
        assert check["predicted_level_m"] == simulated["waterLevelM"]
        assert check["constraint_basis"] == "survey_points"


def test_gaps_do_not_fall_back_to_assumed_bed_and_shoals_use_shallowest_soundings(scenario, source):
    db, forecast, departure = scenario
    source(aligned=True, gap=True, shoal=True)
    result = run(db, forecast, departure)
    first, missing, last = result["segments"]
    assert first["channelBedElevationM"] == 2.5  # Nearby shoal, not the nearest -4 m sounding.
    assert first["availableDepthM"] == pytest.approx(first["assessmentWaterLevelM"] - 2.5, abs=.001)
    assert first["status"] == "RESTRICTED"
    assert missing["channelBedElevationM"] is None and missing["ukcM"] is None
    assert missing["status"] == "INSUFFICIENT_DATA"
    assert last["ukcM"] is not None
    assert result["route"]["surveyIntegration"]["coveragePercent"] < 100


@pytest.mark.parametrize(("shoal", "aligned", "fill", "expected"), [
    (False, True, True, "feasible"), (True, True, True, "rejected"),
    (False, False, True, "insufficient_data"), (False, True, False, "insufficient_data"),
])
def test_simulated_departures_evaluate_and_replay(scenario, source, shoal, aligned, fill, expected):
    from backend.app.main import compare_simulated_departures
    db, forecast, start = scenario
    source(aligned=aligned, gap=True, shoal=shoal)
    query = SimulationDecisionRequest(route_id="r1", vessel_id="v1", forecast_run_id=forecast.id,
        search_start_at=start, search_end_at=start + timedelta(hours=1), step_minutes=30,
        fill_bed_gaps=fill, required_ukc_m=0.45, speed_step_kmh=1)
    run = compare_simulated_departures(query, db)
    assert len(run.options) == 3 and {option.status for option in run.options} == {expected}
    assert db.scalar(select(DecisionRun)) is None
    if expected == "insufficient_data":
        assert run.selected_departure_at is None and run.comparison_departure_at is None
        return
    if expected == "feasible":
        assert run.comparison_departure_at is None and run.selected_departure_at == run.options[0].departure_at
        best = run.options[0]
    else:
        assert run.selected_departure_at is None and all(option.rank is None for option in run.options)
        best = next(option for option in run.options if option.departure_at == run.comparison_departure_at)
        assert best.minimum_safety_margin_m == max(option.minimum_safety_margin_m for option in run.options)
        assert best.minimum_safety_margin_m < 0
        assert all("đáy đánh giá" in option.rejection_reason and "UKC" in option.rejection_reason
                   for option in run.options)
    replay = run_journey_simulation(SimulationRunRequest(routeId="r1", vesselId="v1", forecastRunId=forecast.id,
        departureTime=best.departure_at, contextVersion=best.checks[0].context_version,
        configuration={"requiredUKC": 0.45, "speedStep": 1, "fillBedGaps": fill}), db)
    assert best.eta_at.isoformat() == replay["eta"]
    assert [check.ukc_m for check in best.checks] == [node["ukcM"] for node in replay["nodes"]]
    assert run_journey_simulation(SimulationRunRequest(vesselId="v1", departureTime=start,
        forecastRunId=forecast.id), db)["segments"][1]["ukcM"] is None


def test_alignment_needs_all_station_evidence_and_matching_target(scenario, source):
    db, forecast, departure = scenario
    cfg, path = source(aligned=True)
    cfg["water_alignment"]["stations"].pop("tc")
    path.write_text(json.dumps(cfg))
    incomplete = run(db, forecast, departure)
    assert incomplete["minimumUKC"] is None
    assert incomplete["route"]["surveyIntegration"]["datumReferenceStationCount"] == 4
    assert incomplete["route"]["surveyIntegration"]["unverifiedDatumStations"] == ["Tân Châu"]
    cfg["water_alignment"]["target_datum"] = "different datum"
    path.write_text(json.dumps(cfg))
    assert not JourneyContext(db, "r1", "v1", forecast.id).route["surveyIntegration"]["datumAligned"]


def test_installed_datum_reference_config_never_fills_missing_vam_nao_zero():
    from pathlib import Path
    from backend.app.survey_route import IntegrationConfig
    path = Path(__file__).resolve().parents[1] / "data/simulation_survey.json"
    installed = IntegrationConfig.model_validate_json(path.read_text(encoding="utf-8"))
    assert set(installed.water_alignment.stations) == {"tc", "cd", "mt", "ct"}
    assert all(station.offset_to_bed_datum_m == 0. for station in installed.water_alignment.stations.values())
    assert installed.water_alignment.target_datum == "Hon Dau mean sea level"


def test_corridor_matching_uses_effective_vessel_width_and_preserves_replay(scenario, source, monkeypatch):
    from fastapi import HTTPException
    import backend.app.survey_route as survey_module
    from backend.app.schemas import JourneyVesselParameters
    db, forecast, departure = scenario
    cfg, path = source(aligned=True)
    old = survey_module.load_survey()
    x, y = np.meshgrid(500000 + np.arange(0, 3001, 25), 1180000 + np.arange(-100, 101, 25))
    coordinates = np.column_stack((x.ravel(), y.ravel(), np.full(x.size, -4.)))
    coordinates = np.vstack((coordinates, [500500, 1180040, 2.5]))
    reverse = Transformer.from_crs(32648, 4326, always_xy=True)
    lon, lat = reverse.transform(*coordinates[:, :2].T)
    survey = SimpleNamespace(coordinates=coordinates, geographic=np.column_stack((lon, lat)),
        record_ids=np.arange(len(coordinates)), source=old.source, metadata={"version": "corridor-plane-and-shoal"})
    monkeypatch.setattr("backend.app.survey_route.load_survey", lambda: survey)
    cfg.update(bed_matching="VESSEL_CORRIDOR_TIN", corridor_step_m=50, search_radius_m=100)
    path.write_text(json.dumps(cfg))
    narrow = JourneyVesselParameters(lengthM=120, widthM=10, draftM=2, speedKmh=12)
    wide = narrow.model_copy(update={"widthM": 100})
    def simulate(parameters, **extra):
        return run_journey_simulation(SimulationRunRequest(routeId="r1", vesselId="v1", forecastRunId=forecast.id,
            departureTime=departure, vesselParameters=parameters, **extra), db)
    result = simulate(narrow)
    assert result["route"]["surveyIntegration"]["footprintWidthM"] == 10
    assert result["route"]["sampledProfile"]["sampledBed"]["matchingMethod"] == "VESSEL_CORRIDOR_TIN"
    assert result["segments"][0]["channelBedElevationM"] == pytest.approx(-4.)
    broad = simulate(wide)
    assert broad["segments"][0]["channelBedElevationM"] == pytest.approx(2.5)
    assert broad["summary"]["overallStatus"] == "RESTRICTED"
    assert result["contextVersion"] != broad["contextVersion"]
    assert simulate(narrow, contextVersion=result["contextVersion"])["segments"] == result["segments"]
    with pytest.raises(HTTPException, match="thay đổi"):
        simulate(wide, contextVersion=result["contextVersion"])


def test_two_station_model_uses_only_its_own_datum_references(scenario, source):
    from backend.app.journey_context import simulation_route
    from backend.app.models import ModelVersion
    from backend.app.lstm2_route_runtime import ENGINE_NAME
    db, _, _ = scenario
    cfg, path = source(aligned=True)
    cfg["water_alignment"]["stations"].pop("vn")
    path.write_text(json.dumps(cfg))
    joint = db.get(ModelVersion, "joint-test")
    joint.engine = ENGINE_NAME
    db.flush()
    aligned = simulation_route(db, "r1")["surveyIntegration"]
    from fastapi.encoders import jsonable_encoder
    json.dumps(jsonable_encoder(simulation_route(db, "r1")), allow_nan=False)
    assert aligned["datumAligned"] and aligned["datumRequiredStationCount"] == 2
    assert aligned["waterOffsets"] == {"cd": 0., "ct": 0.}
    joint.engine = "torch_gnn_lstm_v1"
    db.flush()
    legacy = simulation_route(db, "r1")["surveyIntegration"]
    assert not legacy["datumAligned"] and legacy["unverifiedDatumStations"] == ["Vàm Nao"]


def test_version_changes_and_missing_source_blocks_all_assessments(scenario, source, monkeypatch):
    db, forecast, departure = scenario
    source(aligned=True)
    previous = JourneyContext(db, "r1", "v1", forecast.id).version
    source(aligned=True, offset=.5)
    assert JourneyContext(db, "r1", "v1", forecast.id).version != previous
    with pytest.raises(ValueError, match="thay đổi"):
        evaluate_journey(db, route_id="r1", vessel_id="v1", departure_time=departure,
                         forecast_id=forecast.id, expected_context_version=previous)
    def unavailable():
        raise BathymetryError("Missing fixture survey")
    monkeypatch.setattr("backend.app.survey_route.load_survey", unavailable)
    result = run(db, forecast, departure)
    assert not result["route"]["surveyIntegration"]["available"]
    assert all(n["channelBedElevationM"] is None and n["ukcM"] is None for n in result["nodes"])
