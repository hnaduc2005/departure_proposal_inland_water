"""Build the hybrid artifact from existing trained weights; no model.fit call.

Run from the repository root: python -m backend.scripts.build_lstm2_route_model
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import zipfile

import numpy as np
import pandas as pd

from backend.app.lstm2_route_runtime import ENGINE_NAME, load_temporal_bytes, inspect_hybrid_artifact


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


def iso(ns):
    return pd.Timestamp(int(ns), tz="UTC").isoformat()


def spaced(starts, spacing=96):
    result = []
    for start in starts:
        if not result or start - result[-1] >= spacing:
            result.append(int(start))
    return np.asarray(result, dtype=int)


def batch_predict(runtime, levels, starts):
    result = []
    for index in range(0, len(starts), 16):
        history = np.stack([levels[s:s+288] for s in starts[index:index+16]])
        result.append(runtime.predict_batch(history))
    return np.concatenate(result)


def metrics(actual, predicted):
    error = predicted - actual
    denominator = float(np.sum((actual - actual.mean())**2))
    return {"mae_m": float(np.abs(error).mean()), "rmse_m": float(np.sqrt((error**2).mean())),
            "r2": 1-float(np.sum(error**2))/denominator if denominator else None,
            "sample_values": int(actual.size)}


def build(args):
    source = Path(args.temporal).read_bytes()
    preprocessing = Path(args.data).read_bytes()
    temporal = load_temporal_bytes(source)
    with zipfile.ZipFile(io.BytesIO(source)) as z:
        source_manifest = json.loads(z.read("model_manifest.json"))
        _expected = source_manifest["source_preprocessed_zip_sha256"]
        if hashlib.sha256(preprocessing).hexdigest() != _expected:
            raise ValueError("Preprocessed ZIP differs from the actual training input")
        saved_test = np.load(io.BytesIO(z.read("test_predictions.npz")), allow_pickle=False)
        test_origins, test_reference = saved_test["forecast_origin_utc_ns"], saved_test["prediction_m"]
    with zipfile.ZipFile(io.BytesIO(preprocessing)) as z:
        archive = np.load(io.BytesIO(z.read("lstm2_preprocessed.npz")), allow_pickle=False)
        data = {k: archive[k] for k in archive.files}
    time = data["timestamps_utc_ns"]
    levels = data["levels_m"]
    train_end, validation_end = int(data["train_end"]), int(data["validation_end"])
    train_time = time[train_end-1]
    # Four resolved tidal constituents. Annual/semiannual and linear nuisance
    # terms absorb the slowly varying discharge background in the fit only.
    periods = np.asarray([12.4206012, 12., 23.9344721, 25.8193387])
    omega = 2*np.pi/periods
    epoch = pd.Timestamp("2020-01-01T00:00:00Z")
    selection = np.flatnonzero((time <= train_time) & (time >= train_time - 366*24*3600*10**9))[::4]
    hours = (time[selection] - epoch.value)/3.6e12
    angles = np.outer(hours, omega)
    nuisance = np.column_stack([np.ones(len(hours)), (hours-hours.mean())/(366*24),
                                np.cos(2*np.pi*hours/(365.2425*24)), np.sin(2*np.pi*hours/(365.2425*24)),
                                np.cos(4*np.pi*hours/(365.2425*24)), np.sin(4*np.pi*hours/(365.2425*24))])
    design = np.column_stack([nuisance, np.cos(angles), np.sin(angles)])
    amplitudes, phases, counts, errors = [], [], [], []
    for station in range(2):
        valid = np.isfinite(levels[selection, station]) & data["observed"][selection, station]
        if valid.sum() < 1000:
            raise ValueError("Insufficient observed training data for the harmonic fit")
        x, y = design[valid], levels[selection[valid], station]
        coefficient = np.linalg.lstsq(x, y, rcond=None)[0]
        residual = y-x@coefficient
        covariance = np.linalg.pinv(x.T@x) * float(residual@residual)/(len(y)-x.shape[1])
        a, b = coefficient[6:10], coefficient[10:14]
        amplitudes.append(np.hypot(a, b))
        phases.append(np.arctan2(-b, a))
        errors.append(np.sqrt(np.maximum(np.diag(covariance)[6:10], np.diag(covariance)[10:14])))
        counts.append(int(valid.sum()))
    amplitudes, phases = np.asarray(amplitudes), np.asarray(phases)
    keep = np.all(amplitudes > np.maximum(.005, 3*np.asarray(errors)), axis=0)
    if not keep.any():
        raise ValueError("No constituent is resolved at both gauges; cannot assert a tidal phase field")
    amplitudes, phases = amplitudes[:, keep], phases[:, keep]
    phases[1] = phases[0] + np.angle(np.exp(1j*(phases[1]-phases[0])))
    geometry = json.loads(Path(args.route).read_text(encoding="utf-8-sig"))
    field = {"schema_version": "route_tidal_v1", "route_id": "r1", "method": "amplitude_phase_residual_1d",
             "geometry_latlon": geometry["geometry"], "geometry_source": geometry["geometrySource"],
             "surveyed_navigation_centerline": False, "geometry_sha256": hashlib.sha256(encode(geometry["geometry"])).hexdigest(),
             "epoch_utc": epoch.isoformat(), "fit_start_utc": iso(time[selection[0]]), "fit_end_utc": iso(train_time),
             "fit_partition": "train_observed_only", "fit_observations": counts,
             "constituents": np.asarray(["M2", "S2", "K1", "O1"])[keep].tolist(),
             "omega_rad_hour": omega[keep].tolist(), "amplitude_m": amplitudes.tolist(), "phase_rad": phases.tolist(),
             "phase_branch_assumption": "shortest phase difference; interior propagation not identified by two gauges",
             "interior_observation_validation": False}
    validation_starts = spaced(data["validation_window_start"])
    print(f"Reusing trained weights; evaluating {len(validation_starts)} validation windows", flush=True)
    val_pred = batch_predict(temporal, levels, validation_starts)
    val_actual = np.stack([levels[s+288:s+384] for s in validation_starts])
    widths = np.quantile(np.abs(val_pred-val_actual), .95, axis=0)
    # Verify the independent NumPy adapter against every supplied Keras test
    # prediction, using exactly its original input window and timestamps.
    test_ends = np.searchsorted(time, test_origins)
    if not np.array_equal(time[test_ends], test_origins):
        raise ValueError("Saved test timestamps do not match training data")
    test_starts = test_ends-287
    print(f"Checking runtime parity on {len(test_starts)} saved test windows", flush=True)
    test_pred = batch_predict(temporal, levels, test_starts)
    max_error = float(np.max(np.abs(test_pred-test_reference)))
    if max_error > 2e-5:
        raise ValueError(f"NumPy/Keras parity failed: {max_error} m")
    actual = np.stack([levels[s+288:s+384] for s in test_starts])
    if not np.array_equal(actual, saved_test["actual_m"]):
        raise ValueError("Saved actual targets differ from preprocessing source")
    report = {"runtime_parity_max_abs_m": max_error, "keras_test_windows": len(test_starts),
              "validation_windows": len(validation_starts), "overall": metrics(actual, test_pred),
              "spatial_accuracy": "unverified_no_intermediate_observations", "stations": {}}
    for j, name in enumerate(("CHAU_DOC", "CAN_THO")):
        persistence = np.stack([np.repeat(levels[s+287, j], 96) for s in test_starts])
        seasonal = np.stack([levels[s+192:s+288, j] for s in test_starts])
        report["stations"][name] = {"lstm": metrics(actual[:, :, j], test_pred[:, :, j]),
            "persistence": metrics(actual[:, :, j], persistence), "repeat_24h": metrics(actual[:, :, j], seasonal),
            "endpoint_test_envelope_coverage": float((np.abs(test_pred[:, :, j]-actual[:, :, j]) <= widths[:, j]).mean())}
    uncertainty = {"endpoint_absolute_error_q95_m": widths.tolist(), "fit_partition": "validation_only",
        "note": "Validation also used for early stopping; empirical envelope, not a formal conformal guarantee",
        "interior_method": "weighted_endpoint_width_plus_absolute_tidal_vs_linear_difference",
        "interior_coverage_verified": False}
    members = {"temporal.zip": source, "route_field.json": encode(field), "uncertainty.json": encode(uncertainty),
               "datum_evidence.json": Path(args.datum).read_bytes(), "validation_report.json": encode(report)}
    manifest = {"schema_version": "lstm2_route_model_v1", "engine": ENGINE_NAME, "kind": "SPATIOTEMPORAL",
        "version": "1.0.0", "dataset_version": "mrc_2stations_20180425_20261119",
        "required_station_ids": ["cd", "ct"], "input_window_steps": 288, "forecast_horizon_steps": 96,
        "time_step_minutes": 15, "unit": "m", "route_ids": ["r1"],
        "calibration_start_utc": iso(time[validation_starts[0]+288]),
        "calibration_end_utc": iso(time[validation_end-1]),
        "source_temporal_sha256": hashlib.sha256(source).hexdigest(),
        "source_preprocessed_sha256": hashlib.sha256(preprocessing).hexdigest(),
        "temporal_weights_retrained": False, "vertical_datum_verification": "documentary_reference_not_benchmark_certification",
        "benchmark_test": report,
        "files": {name: {"bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()} for name, value in members.items()}}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in members.items():
            z.writestr(name, content)
        z.writestr("manifest.json", encode(manifest))
    inspect_hybrid_artifact(output.read_bytes())
    output.with_suffix(".validation.json").write_bytes(encode(report))
    print(json.dumps({"artifact": str(output), "parity_max_abs_m": max_error, "metrics": report["overall"]}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temporal", default="outputs/lstm_2stations_model.zip")
    parser.add_argument("--data", default="preprocessed_2stations.zip")
    parser.add_argument("--route", default="backend/data/survey_routes/r1.json")
    parser.add_argument("--datum", default="backend/data/water_datum_evidence.json")
    parser.add_argument("--output", default="outputs/lstm2_tidal_route_v1.zip")
    build(parser.parse_args())
