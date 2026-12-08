from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from backend.app.lag_weight_interpolation import (
    DEFAULT_CONFIG, METHOD_NAME, LagWeightInterpolation, load_lag_weight_interpolation)

T0 = datetime(2025, 12, 15, tzinfo=timezone.utc)
FALLBACK = {"predicted": 9.0, "lower": 8.0, "upper": 10.0}


def params(nodes):
    return {"schema_version": "route_lag_weight_v1", "route_id": "r1", "nodes": nodes}


def node(km, w_cd, tau_cd=0.0, tau_ct=0.0):
    return {"chainage_km": km, "w_CD": w_cd, "w_CT": 1 - w_cd, "tau_CD_h": tau_cd, "tau_CT_h": tau_ct}


def series(cd_level, ct_level, slope_per_h=0.0, start=T0 - timedelta(hours=24), end=T0 + timedelta(hours=24)):
    def value_at(station, when):
        if not start <= when <= end:
            return None
        base = cd_level if station == "cd" else ct_level
        level = base + slope_per_h * (when - T0).total_seconds() / 3600
        return level, level - 0.1, level + 0.1
    return value_at


def test_shipped_parameters_load_and_are_consistent():
    interp = load_lag_weight_interpolation(DEFAULT_CONFIG)
    assert interp is not None
    assert interp.metadata["realWorldInteriorValidation"] is False
    weights = [n.w_cd for n in interp.nodes]
    assert all(0 <= w <= 1 for w in weights)
    # Chau Doc influence must fade downstream overall.
    assert weights[0] > 0.9 and weights[-1] < 0.05


def test_anchors_reproduce_gauges_and_weights_mix_levels():
    interp = LagWeightInterpolation(params([node(10, 0.8), node(50, 0.3)]), max_subtidal_cd_m=5)
    value_at = series(2.0, 1.0)
    at_cd, _ = interp.reading(0.0, 100.0, T0, value_at, FALLBACK)
    at_ct, _ = interp.reading(100.0, 100.0, T0, value_at, FALLBACK)
    mid, method = interp.reading(30.0, 100.0, T0, value_at, FALLBACK)
    assert at_cd["predicted"] == pytest.approx(2.0) and at_ct["predicted"] == pytest.approx(1.0)
    assert method == METHOD_NAME
    assert mid["predicted"] == pytest.approx(1.0 + 0.55 * 1.0)  # w_cd interpolated between 0.8 and 0.3
    assert mid["lower"] <= mid["predicted"] <= mid["upper"]


def test_lags_read_the_shifted_times():
    interp = LagWeightInterpolation(params([node(10, 0.5, tau_cd=-1.0, tau_ct=2.0), node(20, 0.4)]), max_subtidal_cd_m=5)
    result, _ = interp.reading(10.0, 100.0, T0, series(0.0, 0.0, slope_per_h=1.0), FALLBACK)
    # Chau Doc at t+1 h (=+1) and Can Tho at t-2 h (=-2), equally weighted.
    assert result["predicted"] == pytest.approx(0.5 * 1.0 + 0.5 * -2.0)


def test_flood_level_and_forecast_edges_fall_back_to_tidal_field():
    interp = LagWeightInterpolation(params([node(10, 0.5), node(20, 0.4)]), max_subtidal_cd_m=1.9)
    flood, method = interp.reading(10.0, 100.0, T0, series(2.5, 1.0), FALLBACK)
    assert flood == FALLBACK and method == "TIDAL_FIELD_FALLBACK"
    edge, method = interp.reading(10.0, 100.0, T0, series(1.0, 0.5, start=T0, end=T0 + timedelta(hours=3)), FALLBACK)
    assert edge == FALLBACK and method == "TIDAL_FIELD_FALLBACK"


def test_invalid_parameters_are_rejected_and_disabled_config_returns_none(tmp_path):
    with pytest.raises(ValueError):
        LagWeightInterpolation(params([node(10, 1.4), node(20, 0.2)]), max_subtidal_cd_m=1.9)
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"enabled": False, "parameter_file": "x.json", "max_subtidal_chau_doc_m": 1.9}))
    assert load_lag_weight_interpolation(config) is None
    assert load_lag_weight_interpolation(tmp_path / "missing.json") is None
