import json

from backend.app.longitudinal_profile import load_longitudinal_profile


def test_profile_loads_only_the_selected_vessel_height(tmp_path):
    document = {
        "routeId": "r1", "routeLengthKm": 1.0,
        "waterDatum": "fixture datum", "waterDatumSource": "test reference",
        "bed": {"datum": "fixture datum", "source": "test sections", "sections": [
            {"chainageKm": 0.0, "points": [[-10, 1], [0, -3], [10, 1]]},
            {"chainageKm": 1.0, "points": [[-10, 1], [0, -2], [10, 1]]},
        ]},
        "bridges": [{"id": "test", "name": "Fixture", "source": "test drawing", "datum": "fixture datum",
                     "chainageKm": 0.52, "deckLengthM": 12, "spanWidthM": 30, "soffitElevationM": 8}],
        "vesselHeights": {"v1": {"airDraftM": 4.5, "source": "test vessel"}},
    }
    route = {"id": "r1", "totalLengthKm": 1.0}
    assert load_longitudinal_profile(route, "v1", directory=tmp_path) == (None, None)
    (tmp_path / "r1.json").write_text(json.dumps(document), encoding="utf-8")
    data, issue = load_longitudinal_profile(route, "v1", directory=tmp_path)
    assert issue is None
    assert data["bridges"][0]["soffitElevationM"] == 8
    assert data["bridges"][0]["minimumAirGapM"] is None
    assert data["vesselHeight"]["airDraftM"] == 4.5
    assert "vesselHeights" not in data
    assert load_longitudinal_profile(route, "unknown", directory=tmp_path)[0]["vesselHeight"] is None
    assert load_longitudinal_profile({**route, "totalLengthKm": 2.0}, "v1", directory=tmp_path)[1]

    document["bed"]["sections"][0]["points"] = [[0, -3], [10, 1]]
    (tmp_path / "r1.json").write_text(json.dumps(document), encoding="utf-8")
    data, issue = load_longitudinal_profile(route, "v1", directory=tmp_path)
    assert data is None and issue
