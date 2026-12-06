import json
from types import SimpleNamespace

import numpy as np
import pytest
from pyproj import Transformer

from backend.app.reconstructed_sections import reconstruct


def fixture(*, gap=False, duplicate=False):
    reverse = Transformer.from_crs(32648, 4326, always_xy=True)
    x, y = np.meshgrid(np.arange(499800., 500201., 50), np.arange(999900., 1001101., 50))
    xy = np.column_stack((x.ravel(), y.ravel()))
    if gap:
        xy = xy[(xy[:, 1] < 1000400) | (xy[:, 1] > 1000600)]
    z = -10 + .01 * (xy[:, 0] - 500000) + .002 * (xy[:, 1] - 1000000)
    coordinates = np.column_stack((xy, z))
    if duplicate:
        coordinates = np.vstack((coordinates, [500000, 1000500, -4.]))
    lon, lat = reverse.transform(*coordinates[:, :2].T)
    route_lon, route_lat = reverse.transform([500000, 500000], [1000000, 1001000])
    survey = SimpleNamespace(coordinates=coordinates, geographic=np.column_stack((lon, lat)), record_ids=np.arange(len(coordinates)),
        source=SimpleNamespace(vertical_datum='fixture datum', name='synthetic plane', source_url='https://example.org', survey_year=2018))
    geometry = [[float(a), float(b)] for a, b in zip(route_lat, route_lon)]
    return survey, geometry


def build(**kwargs):
    survey, geometry = fixture(**kwargs)
    return reconstruct(survey, geometry, along_step_m=250, half_width_m=300, lateral_step_m=50, support_m=100, max_edge_m=100)


def test_tin_reproduces_a_known_sloping_plane_without_extrapolation():
    result = build()
    middle = next(row for row in result['sections'] if abs(row['chainageKm'] - .5) < 1e-8)
    for offset, value in zip(result['offsetsM'], middle['elevationsM']):
        if abs(offset) <= 150:
            assert value == pytest.approx(-9 - .01 * offset, abs=1e-6)
        elif abs(offset) > 200:
            assert value is None
    assert result['method'] == 'BOUNDED_LINEAR_TIN'
    assert result['usedInAssessment'] is False
    assert 0 < result['coveragePercent'] < 100
    json.dumps(result, allow_nan=False)


def test_large_gaps_and_long_triangles_remain_missing():
    result = build(gap=True)
    middle = next(row for row in result['sections'] if abs(row['chainageKm'] - .5) < 1e-8)
    assert all(value is None for value in middle['elevationsM'])
    assert any(value is not None for value in result['sections'][0]['elevationsM'])


def test_duplicate_soundings_keep_shallower_elevation():
    result = build(duplicate=True)
    middle = next(row for row in result['sections'] if abs(row['chainageKm'] - .5) < 1e-8)
    center = result['offsetsM'].index(0)
    assert middle['elevationsM'][center] == pytest.approx(-4, abs=1e-6)
