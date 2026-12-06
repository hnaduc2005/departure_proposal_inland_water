import json

import pytest
import shapefile
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pyproj import CRS

from backend.app import bathymetry, bathymetry_api


def write_survey(path, first_elevation=-5):
    # Central meridian of WGS84 / UTM 48N: (500000, 0) = (105 E, 0 N).
    with shapefile.Writer(str(path), shapeType=shapefile.POINTZ) as writer:
        writer.field("BED_M", "F", 18, 5)
        for x, elevation in ((500000, first_elevation), (501000, -7), (502000, None)):
            writer.pointz(x, 0, 99)  # Geometry Z is deliberately different from the configured attribute.
            writer.record(elevation)
    path.with_suffix(".prj").write_text(CRS.from_epsg(32648).to_wkt(), encoding="utf-8")
    path.with_suffix(".CPG").write_text("UTF-8", encoding="utf-8")


@pytest.fixture
def survey_config(tmp_path):
    shape = tmp_path / "survey.shp"
    write_survey(shape)
    config = tmp_path / "source.json"
    config.write_text(json.dumps({
        "path": "survey.shp", "name": "Test survey", "elevation_field": "BED_M",
        "vertical_datum": "Test datum", "vertical_datum_source": "Fixture survey documentation",
        "survey_year": 2018, "source_url": "https://example.org/survey", "license": "Test fixture",
    }), encoding="utf-8")
    return config, shape


def test_reads_attribute_elevation_reprojects_and_rejects_missing_values(survey_config):
    config, _ = survey_config
    survey = bathymetry.load_survey(config)
    assert survey.metadata["record_count"] == 3
    assert survey.metadata["valid_point_count"] == 2
    assert survey.metadata["rejected_record_count"] == 1
    first = survey.point(0)
    assert first["longitude"] == pytest.approx(105, abs=1e-9)
    assert first["latitude"] == pytest.approx(0, abs=1e-9)
    assert first["bed_elevation_m"] == -5
    assert survey.metadata["vertical_datum"] == "Test datum"
    assert survey.metadata["used_in_assessment"] is False
    assert bathymetry.load_survey(config) is survey


def test_bounded_nearest_search_does_not_extrapolate(survey_config):
    config, _ = survey_config
    survey = bathymetry.load_survey(config)
    result = survey.nearest(0, 105, 1)
    assert result["found"] and result["distance_m"] == 0
    assert result["point"]["bed_elevation_m"] == -5
    assert result["interpolated"] is False
    missing = survey.nearest(0, 106, 200)
    assert missing["point"] is None and not missing["found"]
    assert missing["distance_m"] > 200
    with pytest.raises(bathymetry.BathymetryError):
        survey.nearest(0, float("nan"))


def test_bbox_sampling_reports_true_coverage_and_empty_areas(survey_config):
    config, _ = survey_config
    survey = bathymetry.load_survey(config)
    sample = survey.points(limit=1)
    assert sample["matched_count"] == 2 and sample["returned_count"] == 1 and sample["sampled"]
    subset = survey.points(bbox=(104.999, -0.001, 105.001, 0.001))
    assert subset["matched_count"] == 1 and subset["points"][0]["record_id"] == 0
    empty = survey.points(bbox=(100, 1, 101, 2))
    assert empty == {"matched_count": 0, "returned_count": 0, "sampled": False, "points": []}
    with pytest.raises(bathymetry.BathymetryError):
        survey.points(bbox=(106, 0, 105, 1))


def test_cache_reloads_changed_source_files(survey_config):
    config, shape = survey_config
    original = bathymetry.load_survey(config)
    write_survey(shape, first_elevation=-12)
    updated = bathymetry.load_survey(config)
    assert updated is not original and updated.point(0)["bed_elevation_m"] == -12
    assert updated.metadata["version"] != original.metadata["version"]


def test_missing_projection_and_unknown_elevation_field_fail_explicitly(survey_config):
    config, shape = survey_config
    document = json.loads(config.read_text())
    document["elevation_field"] = "UNKNOWN"
    config.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(bathymetry.BathymetryError, match="UNKNOWN"):
        bathymetry.load_survey(config)
    shape.with_suffix(".prj").unlink()
    with pytest.raises(bathymetry.BathymetryError, match=r"\.prj"):
        bathymetry.load_survey(config)


def test_api_validates_queries_and_exposes_survey_without_database(survey_config, monkeypatch):
    config, _ = survey_config
    monkeypatch.setattr(bathymetry_api, "load_survey", lambda: bathymetry.load_survey(config))
    app = FastAPI()
    app.include_router(bathymetry_api.router)
    with TestClient(app) as client:
        status = client.get("/api/bathymetry")
        assert status.status_code == 200 and status.json()["available"]
        assert status.json()["sample"]["matched_count"] == 2
        result = client.get("/api/bathymetry/nearest", params={"latitude": 0, "longitude": 105, "radius_m": 1})
        assert result.json()["point"]["bed_elevation_m"] == -5
        assert client.get("/api/bathymetry/nearest", params={"latitude": 91, "longitude": 105}).status_code == 422
        assert client.get("/api/bathymetry/points", params={"west": 104, "south": -1, "east": 106, "north": 1, "limit": 1}).json()["sampled"]
        assert client.get("/api/bathymetry/points", params={"west": 106, "south": 0, "east": 105, "north": 1}).status_code == 422


def test_unavailable_source_returns_readable_status_without_hiding_query_failure(monkeypatch):
    def unavailable():
        raise bathymetry.BathymetryError("Missing survey")
    monkeypatch.setattr(bathymetry_api, "load_survey", unavailable)
    assert bathymetry_api.survey_status() == {"available": False, "issue": "Missing survey", "dataset": None, "sample": None}
    app = FastAPI()
    app.include_router(bathymetry_api.router)
    with TestClient(app) as client:
        assert client.get("/api/bathymetry/nearest?latitude=0&longitude=105").status_code == 422
