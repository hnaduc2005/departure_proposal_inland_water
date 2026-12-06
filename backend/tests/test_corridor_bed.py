from types import SimpleNamespace

import numpy as np
import pytest
from pyproj import Transformer

from backend.app.corridor_bed import SurveySurface, sample_corridor


def grid_surface(extra=(), *, gap=False):
    x, y = np.meshgrid(np.arange(0., 301., 25.), np.arange(-100., 101., 25.))
    xy = np.column_stack((x.ravel(), y.ravel()))
    if gap:
        xy = xy[(xy[:, 0] <= 75) | (xy[:, 0] >= 225)]
    z = -10 + .01*xy[:, 0] + .02*xy[:, 1]
    if extra:
        xy = np.vstack((xy, np.array(extra)[:, :2]))
        z = np.r_[z, np.array(extra)[:, 2]]
    return SurveySurface(xy, z, support_m=60)


def test_corridor_recovers_plane_max_over_full_width_and_length():
    surface = grid_surface()
    patch = surface.strip(np.array([100., 0.]), np.array([150., 0.]), 10.)
    assert patch["elevationM"] == pytest.approx(-10 + .01*150 + .02*5)
    assert surface.point(np.array([125., 0.])) == pytest.approx(-8.75)


def test_shallow_point_outside_strip_does_not_become_its_floor():
    surface = grid_surface([(125., 75., 2.)])
    patch = surface.strip(np.array([100., 0.]), np.array([150., 0.]), 10.)
    assert patch["elevationM"] == pytest.approx(-8.4)
    wide = surface.strip(np.array([100., 0.]), np.array([150., 0.]), 160.)
    assert wide["elevationM"] == pytest.approx(2.)


def test_narrow_measured_shoal_inside_strip_is_not_missed_between_query_points():
    surface = grid_surface([(127., 3., -1.)])
    patch = surface.strip(np.array([100., 0.]), np.array([150., 0.]), 10.)
    assert patch["elevationM"] == pytest.approx(-1.)


def test_gaps_and_extrapolation_do_not_acquire_a_depth():
    surface = grid_surface(gap=True)
    assert surface.strip(np.array([100., 0.]), np.array([150., 0.]), 10.) is None
    assert surface.strip(np.array([100., 99.]), np.array([150., 99.]), 10.) is None
    assert surface.point(np.array([400., 0.])) is None


def test_duplicates_keep_shallower_soundings_and_collinear_support_cannot_fill_width():
    surface = grid_surface([(125., 0., -2.)])
    assert surface.point(np.array([125., 0.])) == pytest.approx(-2.)
    line = SurveySurface(np.array([[0., 0.], [50., 0.], [100., 0.]]), [-5., -5., -5.], support_m=100)
    assert line.strip(np.array([20., 0.]), np.array([80., 0.]), 10.) is None


def test_sampling_uses_metric_width_and_retains_missing_coverage():
    reverse = Transformer.from_crs(32648, 4326, always_xy=True)
    x, y = np.meshgrid(500000 + np.arange(0., 301., 25.), 1180000 + np.arange(-100., 101., 25.))
    coordinates = np.column_stack((x.ravel(), y.ravel(), np.full(x.size, -10.)))
    lon, lat = reverse.transform(*coordinates[:, :2].T)
    survey = SimpleNamespace(coordinates=coordinates, geographic=np.column_stack((lon, lat)), metadata={"version": "plane-test"})
    lon, lat = reverse.transform([500025., 500275.], [1180000., 1180000.])
    geometry = [[float(a), float(b)] for a, b in zip(lat, lon)]
    rows = sample_corridor(survey, geometry, np.arange(0., 251., 50.), width_m=10., support_m=60.)
    assert all(s["elevationM"] == pytest.approx(-10.) and s["shallowestElevationM"] == pytest.approx(-10.) for s in rows)
    assert rows[0]["cellStartKm"] == 0
    assert rows[-1]["cellEndKm"] == pytest.approx(.25)
    assert all(s["recordId"] is None for s in rows)  # Interpolation never masquerades as a measured record.
