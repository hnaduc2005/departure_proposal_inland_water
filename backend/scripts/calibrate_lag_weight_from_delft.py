"""Calibrate lag-weight interior parameters for route r1 from Delft3D FM daily files.

Run from the repository root:
  python -m backend.scripts.calibrate_lag_weight_from_delft --delft-dir data/delft \
      --artifact lstm2_tidal_route_v1.zip \
      --output backend/data/interpolation/route_interp_params_r1_delft_dec2025.json

Inputs are the public daily files marinemekong.com/data/delft_daily_nc/delft_YYYYMMDD.nc
(D-Flow FM, UGRID). Their time axis was found to be about 7 h late against MRC gauges
(local time labelled as UTC), so --time-shift-hours defaults to -7. Check it again for
new files: cross-correlate a gauge face with MRC observations before reusing the shift.

For each 1 km chainage the script fits, on the first --train-days days,
  eta(x,t) = w_cd * eta_cd(t - tau_cd) + (1 - w_cd) * eta_ct(t - tau_ct)
by grid search over the lags and least squares on w_cd in [0, 1], then reports the RMSE on
the remaining days. Endpoints are the Delft faces nearest the route ends, so the fit is a
twin experiment inside the model; it is not a validation against interior gauges.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import zipfile

import netCDF4
import numpy as np
from pyproj import Transformer
from scipy.spatial import cKDTree


def route_geometry(artifact: Path) -> np.ndarray:
    with zipfile.ZipFile(artifact) as archive:
        field = json.loads(archive.read("route_field.json"))
    return np.asarray(field["geometry_latlon"], dtype=float)


def load_series(files: list[Path], geometry: np.ndarray, step_km: float):
    to_utm = Transformer.from_crs(4326, 32648, always_xy=True)
    xy = np.column_stack(to_utm.transform(geometry[:, 1], geometry[:, 0]))
    chainage = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))]
    km = np.arange(0.0, chainage[-1] / 1000 + 1e-9, step_km)
    if km[-1] < chainage[-1] / 1000 - 1e-6:
        km = np.r_[km, chainage[-1] / 1000]
    points = np.column_stack([np.interp(km * 1000, chainage, xy[:, 0]), np.interp(km * 1000, chainage, xy[:, 1])])
    first = netCDF4.Dataset(files[0])
    faces_xy = np.column_stack(to_utm.transform(first["mesh2d_face_x"][:].data, first["mesh2d_face_y"][:].data))
    depth = first["mesh2d_waterdepth"][:].data
    _, candidates = cKDTree(faces_xy).query(points, k=12)
    faces = np.array([next(f for f in row if depth[:, f].min() > 0.3) for row in candidates])
    levels, times = [], []
    for path in files:
        data = netCDF4.Dataset(path)
        if data.dimensions["mesh2d_nFaces"].size != len(faces_xy):
            raise ValueError(f"{path.name}: mesh differs from {files[0].name}")
        levels.append(data["mesh2d_s1"][:, faces].data)
        units = data["time"].units  # "seconds since 2022-01-01T00:00:00+00:00"
        origin = np.datetime64(units.split("since ")[1][:19])
        times.append(origin + data["time"][:].data.astype("timedelta64[s]"))
    return km, np.vstack(levels), np.concatenate(times)


def fit(km, levels, train_steps, taus):
    count = len(levels)
    hours = np.arange(count, dtype=float)
    train = hours < train_steps
    test = ~train
    test[: int(max(taus)) + 1] = False
    shifted = lambda y, tau: np.interp(hours - tau, hours, y, left=np.nan, right=np.nan)
    cd = {tau: shifted(levels[:, 0], tau) for tau in taus}
    ct = {tau: shifted(levels[:, -1], tau) for tau in taus}
    nodes = []
    for index in range(1, len(km) - 1):
        target, best = levels[:, index], None
        for a in taus:
            for b in taus:
                diff, rest = cd[a] - ct[b], target - ct[b]
                ok = train & np.isfinite(diff)
                weight = float(np.clip(np.sum(diff[ok] * rest[ok]) / np.sum(diff[ok] ** 2), 0, 1))
                error = float(np.sqrt(np.mean((ct[b][ok] + weight * diff[ok] - target[ok]) ** 2)))
                if best is None or error < best[0]:
                    best = (error, a, b, weight)
        _, a, b, weight = best
        prediction = ct[b] + weight * (cd[a] - ct[b])
        ok = test & np.isfinite(prediction)
        nodes.append({"chainage_km": round(float(km[index]), 3), "w_CD": round(weight, 3), "tau_CD_h": float(a),
                      "w_CT": round(1 - weight, 3), "tau_CT_h": float(b),
                      "twin_rmse_m": round(float(np.sqrt(np.mean((prediction[ok] - target[ok]) ** 2))), 3)})
    return nodes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--delft-dir", required=True)
    parser.add_argument("--artifact", default="lstm2_tidal_route_v1.zip")
    parser.add_argument("--output", required=True)
    parser.add_argument("--time-shift-hours", type=float, default=-7.0)
    parser.add_argument("--train-days", type=float, default=7.0)
    parser.add_argument("--step-km", type=float, default=1.0)
    args = parser.parse_args()
    files = sorted(Path(args.delft_dir).glob("*delft_*.nc"), key=lambda p: re.search(r"delft_(\d{8})", p.name).group(1))
    by_day = {}
    for path in files:
        by_day.setdefault(re.search(r"delft_(\d{8})", path.name).group(1), path)
    files = [by_day[day] for day in sorted(by_day)]
    if len(files) < 10:
        raise SystemExit("Need at least 10 daily files to separate the main constituents")
    km, levels, times = load_series(files, route_geometry(Path(args.artifact)), args.step_km)
    steps = np.diff(times).astype("timedelta64[m]").astype(int)
    if not np.all(steps == 60):
        raise SystemExit("Daily files must form one continuous hourly series")
    times = times + np.timedelta64(int(args.time_shift_hours * 60), "m")
    nodes = fit(km, levels, int(args.train_days * 24), np.arange(-1.5, 4.01, 0.25))
    rmse = [node["twin_rmse_m"] for node in nodes]
    payload = {
        "schema_version": "route_lag_weight_v1", "route_id": "r1",
        "method": "eta(x,t)=w_CD*eta_CD(t - tau_CD) + w_CT*eta_CT(t - tau_CT), w_CD+w_CT=1",
        "calibration_source": f"Delft3D FM daily files {sorted(by_day)[0]}..{sorted(by_day)[-1]}, "
                              f"first {args.train_days:g} days fit, rest test",
        "time_correction": f"Delft time labels shifted {args.time_shift_hours:+g} h",
        "period_utc": [str(times[0]), str(times[-1])],
        "season_validity": "period of the input files only",
        "real_world_interior_validation": False,
        "twin_test_rmse_m": {"mean": round(float(np.mean(rmse)), 3), "max": round(float(np.max(rmse)), 3)},
        "note": "Negative tau_CD uses the Chau Doc value later in time (inside the LSTM horizon).",
        "nodes": nodes,
    }
    Path(args.output).write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"output": args.output, "nodes": len(nodes), "twin_test_rmse_m": payload["twin_test_rmse_m"]}))


if __name__ == "__main__":
    main()
