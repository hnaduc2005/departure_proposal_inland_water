"""Lag-weight interior water level for the two-gauge route (Chau Doc -> Can Tho).

eta(x, t) = w_cd(x) * eta_cd(t - tau_cd(x)) + w_ct(x) * eta_ct(t - tau_ct(x)), w_cd + w_ct = 1

Weights and lags per chainage are calibrated offline (see
backend/scripts/calibrate_lag_weight_from_delft.py). The calibration source is a
15-day Delft3D FM hindcast for the dry season; no gauge on the route interior has
verified it. The method therefore runs only when the subtidal level at Chau Doc
is below a configured threshold and falls back to the tidal field otherwise.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
from typing import Callable

SCHEMA_VERSION = "route_lag_weight_v1"
METHOD_NAME = "LAG_WEIGHT_DELFT_CALIBRATED"
DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "data" / "interpolation" / "lag_weight_config.json"

# value_at(station_id, time) -> (predicted, lower, upper) or None
ValueAt = Callable[[str, datetime], tuple[float, float | None, float | None] | None]


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class LagWeightNode:
    chainage_km: float
    w_cd: float
    tau_cd_h: float
    tau_ct_h: float

    @property
    def w_ct(self) -> float:
        return 1.0 - self.w_cd


class LagWeightInterpolation:
    def __init__(self, params: dict, *, max_subtidal_cd_m: float, subtidal_window_h: float = 12.5,
                 source_file: str | None = None):
        _check(params.get("schema_version") == SCHEMA_VERSION, "Unsupported lag-weight schema")
        _check(params.get("route_id") == "r1", "Lag-weight parameters are only defined for route r1")
        nodes = []
        for item in params.get("nodes", []):
            w_cd, w_ct = float(item["w_CD"]), float(item["w_CT"])
            tau_cd, tau_ct = float(item["tau_CD_h"]), float(item["tau_CT_h"])
            values = (float(item["chainage_km"]), w_cd, w_ct, tau_cd, tau_ct)
            _check(all(math.isfinite(v) for v in values), "Non-finite lag-weight parameter")
            _check(0.0 <= w_cd <= 1.0 and abs(w_cd + w_ct - 1.0) <= 2e-3, "Weights must lie in [0,1] and sum to 1")
            _check(abs(tau_cd) <= 6 and abs(tau_ct) <= 6, "Lag outside +-6 h")
            nodes.append(LagWeightNode(float(item["chainage_km"]), w_cd, tau_cd, tau_ct))
        _check(len(nodes) >= 2, "At least two calibrated nodes are required")
        nodes.sort(key=lambda node: node.chainage_km)
        _check(all(b.chainage_km > a.chainage_km for a, b in zip(nodes, nodes[1:])), "Duplicate chainage")
        _check(math.isfinite(max_subtidal_cd_m), "Invalid subtidal threshold")
        self.params = params
        self.nodes = nodes
        self.max_subtidal_cd_m = float(max_subtidal_cd_m)
        self.subtidal_window = timedelta(hours=subtidal_window_h)
        self.source_file = source_file
        self.metadata = {
            "method": METHOD_NAME,
            "calibrationSource": params.get("calibration_source"),
            "seasonValidity": params.get("season_validity"),
            "realWorldInteriorValidation": bool(params.get("real_world_interior_validation", False)),
            "maxSubtidalChauDocM": self.max_subtidal_cd_m,
            "parameterFile": source_file,
        }

    def parameters(self, chainage_km: float, length_km: float) -> LagWeightNode:
        """Linear interpolation of the calibrated parameters; anchors are exact gauges."""
        first, last = self.nodes[0], self.nodes[-1]
        if chainage_km <= 1e-9:
            return LagWeightNode(chainage_km, 1.0, 0.0, 0.0)
        if chainage_km >= length_km - 1e-9:
            return LagWeightNode(chainage_km, 0.0, 0.0, 0.0)
        if chainage_km <= first.chainage_km:
            left, right = LagWeightNode(0.0, 1.0, 0.0, first.tau_ct_h), first
        elif chainage_km >= last.chainage_km:
            left, right = last, LagWeightNode(length_km, 0.0, last.tau_cd_h, 0.0)
        else:
            index = next(i for i, node in enumerate(self.nodes) if node.chainage_km >= chainage_km)
            left, right = self.nodes[index - 1], self.nodes[index]
        span = right.chainage_km - left.chainage_km
        ratio = 0.0 if span <= 0 else (chainage_km - left.chainage_km) / span
        mix = lambda a, b: a + (b - a) * ratio
        return LagWeightNode(chainage_km, mix(left.w_cd, right.w_cd), mix(left.tau_cd_h, right.tau_cd_h),
                             mix(left.tau_ct_h, right.tau_ct_h))

    def subtidal_cd(self, at: datetime, value_at: ValueAt) -> float | None:
        """Mean Chau Doc prediction over +-12.5 h (one diurnal cycle) as a discharge proxy."""
        samples = []
        step = timedelta(minutes=30)
        cursor = at - self.subtidal_window
        while cursor <= at + self.subtidal_window:
            value = value_at("cd", cursor)
            if value is not None and value[0] is not None and math.isfinite(value[0]):
                samples.append(value[0])
            cursor += step
        expected = int(2 * self.subtidal_window / step) + 1
        # Require most of the window; near the forecast edges the gate is undecidable.
        return sum(samples) / len(samples) if len(samples) >= 0.6 * expected else None

    def reading(self, chainage_km: float, length_km: float, at: datetime, value_at: ValueAt,
                fallback: dict[str, float | None]) -> tuple[dict[str, float | None], str]:
        """Return the reading and the method actually used for it."""
        subtidal = self.subtidal_cd(at, value_at)
        if subtidal is None or subtidal > self.max_subtidal_cd_m:
            return fallback, "TIDAL_FIELD_FALLBACK"
        node = self.parameters(chainage_km, length_km)
        cd = value_at("cd", at - timedelta(hours=node.tau_cd_h))
        ct = value_at("ct", at - timedelta(hours=node.tau_ct_h))
        if cd is None or ct is None:
            return fallback, "TIDAL_FIELD_FALLBACK"
        result = {}
        for index, key in enumerate(("predicted", "lower", "upper")):
            a, b = cd[index], ct[index]
            result[key] = None if a is None or b is None else node.w_cd * a + node.w_ct * b
        # Keep the previous estimate inside the research envelope: the spread between
        # the two interior methods is model-form uncertainty, not a calibrated interval.
        previous = fallback.get("predicted")
        if previous is not None and result["predicted"] is not None:
            spread = abs(result["predicted"] - previous)
            if result["lower"] is not None:
                result["lower"] -= spread
            if result["upper"] is not None:
                result["upper"] += spread
        return result, METHOD_NAME


def load_lag_weight_interpolation(config_path: Path | str = DEFAULT_CONFIG) -> LagWeightInterpolation | None:
    """Disabled, missing or invalid configuration yields None (tidal field only)."""
    path = Path(config_path)
    if not path.exists():
        return None
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
        if not config.get("enabled", False):
            return None
        params_path = (path.parent / config["parameter_file"]).resolve()
        params = json.loads(params_path.read_text(encoding="utf-8"))
        return LagWeightInterpolation(params, max_subtidal_cd_m=float(config["max_subtidal_chau_doc_m"]),
                                      subtidal_window_h=float(config.get("subtidal_window_h", 12.5)),
                                      source_file=params_path.name)
    except (OSError, KeyError, TypeError, ValueError):
        return None
