"""Reproduce the source-reference audit and identity export for two MRC gauges.

This is a documentary/research normalization, not a benchmark survey or a
certification of every sensor epoch. It never estimates a datum from a mean
bias or changes observations, model artifacts, or the operational database.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import zipfile

import numpy as np
import pandas as pd

PROJECT = Path(__file__).resolve().parents[2]
NAMES = {"tc": ("TAN_CHAU", "019803"), "cd": ("CHAU_DOC", "039801"),
         "vn": ("VAM_NAO", "980601"), "mt": ("MY_THUAN", "019804"), "ct": ("CAN_THO", "039803")}
PMFM = "https://pmfm.mrcmekong.org/about-pmfm/hydrological-stations/"
INVENTORY = "https://timeseries.api.mrcmekong.org/api/v1/ts/inventory/timeSeriesList"
METADATA_BASE = "https://api.mrcmekong.org/api/v1/time-series/telemetry/recent/station/"
HULL_PAPER = "https://doi.org/10.1088/1748-9326/ac06fc"


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare(reference: pd.Series, source: pd.Series, *, source_shift_h=0):
    shifted = source.copy()
    shifted.index = shifted.index + pd.Timedelta(hours=source_shift_h)
    paired = pd.concat([reference.rename("reference"), shifted.rename("source")], axis=1, sort=True).dropna()
    error = paired.reference - paired.source
    return {"source_clock_shift_hours_for_comparison_only": source_shift_h, "paired_count": len(paired),
            "first_local": paired.index.min().isoformat(), "last_local": paired.index.max().isoformat(),
            "median_reference_minus_source_m": float(error.median()),
            "p05_m": float(error.quantile(.05)), "p95_m": float(error.quantile(.95)),
            "rmse_m": float(np.sqrt(np.mean(error ** 2))), "correlation": float(paired.corr().iloc[0, 1]),
            "datum_offset_fitted": False}


def build(project: Path, output: Path):
    raw = output / "raw"
    inventory = json.loads((raw / "mrc_timeseries_inventory.json").read_text(encoding="utf-8"))
    checked_at = datetime.now(timezone.utc).isoformat()
    entries = []
    sources = [{"url": PMFM, "file": "raw/mrc_pmfm_stations.html", "sha256": digest(raw / "mrc_pmfm_stations.html")},
               {"url": INVENTORY, "file": "raw/mrc_timeseries_inventory.json", "sha256": digest(raw / "mrc_timeseries_inventory.json")}]
    for internal_id, (station, code) in NAMES.items():
        path = raw / f"mrc_station_{code}.json"
        metadata = json.loads(path.read_text(encoding="utf-8"))
        if metadata.get("stationId") != code or metadata.get("country") != "Viet Nam":
            raise ValueError(f"Station identity mismatch: {code}")
        series = [row for row in inventory if row.get("stationCode") == code and row.get("parameter") == "Water Level" and row.get("label") == "Telemetry"]
        if len(series) != 1 or series[0]["unit"] != "m" or series[0]["utcOffset"] != 7:
            raise ValueError(f"Ambiguous series or units: {code}")
        zero = metadata.get("meanSeaLevel")
        # Null/absent is unknown. In particular, Vam Nao must not become zero.
        supported = zero is not None and float(zero) == 0.
        entries.append({"internal_id": internal_id, "station_code": station, "mrc_station_code": code,
                        "series_id": series[0]["uniqueId"], "series_identifier": series[0]["identifier"],
                        "unit": "m", "utc_offset_hours": 7,
                        "metadata_zero_gauge_m_msl": zero,
                        "offset_to_hon_dau_m": 0. if supported else None,
                        "target_datum": "Hon Dau mean sea level" if supported else None,
                        "status": "REFERENCE_SUPPORTED_IDENTITY" if supported else "UNVERIFIED_MISSING_ZERO_GAUGE",
                        "basis": "MRC station meanSeaLevel=0 plus Vietnamese Hondau convention in MRC PMFM; research reference, not a sensor benchmark history" if supported
                                 else "MRC current station response omits meanSeaLevel; inventory has no vertical datum. Missing is not zero.",
                        "validity": "Public metadata snapshot; no complete benchmark/sensor-change log for 2018-2026",
                        "metadata_url": METADATA_BASE + code})
        sources.append({"url": METADATA_BASE + code, "file": f"raw/{path.name}", "sha256": digest(path)})
    evidence = {"checked_at_utc": checked_at, "target_datum": "Hon Dau mean sea level",
                "formula": "water_level_hon_dau_m = water_level_native_m + offset_to_hon_dau_m",
                "verification_level": "documentary_reference_and_empirical_corroboration_not_benchmark_certification",
                "stations": entries, "sources": sources,
                "five_station_alignment_complete": all(e["offset_to_hon_dau_m"] is not None for e in entries),
                "historical_epoch_log_available": False,
                "hull_reference_paper": {"doi": HULL_PAPER, "section": "2.2 Contemporary bathymetric survey",
                                         "role": "Hourly Vietnamese agency gauge records used to reference 2018 soundings to Hon Dau"},
                "ha_tien_offset_applied": False}

    # Countercheck in the overlapping year, using explicit UTC in fresh JSON/CSV.
    original = project / "outputs/mekong_interpolation_dataset_20261120/normalized/water_levels_all_sources.parquet"
    data = pd.read_parquet(original)
    hull = data.loc[data.source_id.eq("hull_water_level_2016_2018")]
    fresh = data.loc[data.source_id.eq("mrc_api_20261120")].copy()
    fresh["correct_local"] = pd.to_datetime(fresh.timestamp_utc, utc=True).dt.tz_convert("Asia/Ho_Chi_Minh").dt.tz_localize(None)
    ref = hull.loc[hull.station_code.eq("CAN_THO")].set_index("timestamp_local").water_level_m
    native = fresh.loc[fresh.station_code.eq("CAN_THO")].set_index("correct_local").water_level_m
    comparisons = {"fresh_can_tho_against_hull": [compare(ref, native, source_shift_h=shift) for shift in (-7, -1, 0, 1, 7)],
                   "legacy_clock_diagnostic": {},
                   "note": "Hull clock treated as UTC+7 for comparison; legacy naive times are tested as hypotheses only. Correlation/bias cannot certify a vertical datum or a sensor epoch."}
    for station in ("VAM_NAO", "MY_THUAN", "CAN_THO"):
        ref = hull.loc[hull.station_code.eq(station)].set_index("timestamp_local").water_level_m
        legacy = data.loc[data.source_id.eq("project_historical_water_level") & data.station_code.eq(station)].set_index("timestamp_local").water_level_m
        comparisons["legacy_clock_diagnostic"][station] = [compare(ref, legacy, source_shift_h=shift) for shift in (0, 7)]
    write_json(output / "comparison_statistics.json", comparisons)
    write_json(output / "datum_evidence.json", evidence)

    # Export a new dataset, preserving all source rows, native values and masks.
    source_dir = project / "outputs/mrc_2stations_20180425_20261120"
    source_csv = source_dir / "water_levels_2stations_20180425_20261120.csv"
    exported = pd.read_csv(source_csv)
    required = {"CHAU_DOC", "CAN_THO"}
    if set(exported.station_code) != required:
        raise ValueError("Unexpected station selection")
    for station in required:
        entry = next(e for e in entries if e["station_code"] == station)
        if entry["status"] != "REFERENCE_SUPPORTED_IDENTITY":
            raise ValueError(f"No reference-backed identity for {station}")
    exported["water_level_native_m"] = exported.water_level
    exported["datum_offset_m"] = 0.
    exported["water_level_hon_dau_m"] = exported.water_level_native_m + exported.datum_offset_m
    exported["vertical_datum"] = "Hon Dau mean sea level"
    exported["datum_status"] = "REFERENCE_SUPPORTED_IDENTITY_HISTORY_NOT_CERTIFIED"
    exported["datum_evidence_id"] = "mrc_metadata_pmfm_audit_20261120"
    # Existing water_level remains compatible with the two-station notebook.
    if not np.array_equal(exported.water_level_native_m.to_numpy(), exported.water_level_hon_dau_m.to_numpy(), equal_nan=True):
        raise ValueError("Identity conversion changed native numbers")
    normalized = output / "normalized"
    normalized.mkdir(exist_ok=True)
    counts = {}
    for station, filename in (("CHAU_DOC", "chau_doc_hon_dau_reference.csv"), ("CAN_THO", "can_tho_hon_dau_reference.csv")):
        subset = exported.loc[exported.station_code.eq(station)]
        subset.to_csv(normalized / filename, index=False)
        counts[station] = len(subset)
    exported.to_parquet(normalized / "water_levels_2stations_hon_dau_reference.parquet", index=False)
    write_json(output / "export_quality.json", {
        "source_file": str(source_csv.relative_to(project)), "source_sha256": digest(source_csv),
        "rows": len(exported), "rows_per_station": counts, "source_rows_preserved": True,
        "original_values_preserved": True, "offset_m": 0., "ha_tien_correction_applied": False,
        "filled_missing_values": 0, "resampled": False, "historical_sensor_datum_changes_certified": False,
        "intended_use": "Research training; not a benchmark-certified navigation water surface"})
    return evidence, counts


def package(output: Path):
    target = output.with_suffix(".zip")
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(output.rglob("*")):
            # Application JS is diagnostic material, not a datum authority.
            if path.is_file() and path.suffix != ".js":
                archive.write(path, path.relative_to(output))
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, default=PROJECT)
    parser.add_argument("--output", type=Path, default=PROJECT / "outputs/water_datum_audit_20261120")
    args = parser.parse_args()
    evidence, counts = build(args.project.resolve(), args.output.resolve())
    archive = package(args.output.resolve())
    print(json.dumps({"stations_exported": counts, "five_station_alignment_complete": evidence["five_station_alignment_complete"],
                      "zip": str(archive)}, ensure_ascii=True))
