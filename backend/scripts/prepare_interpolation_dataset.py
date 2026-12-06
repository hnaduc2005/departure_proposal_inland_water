"""Prepare audited, source-preserving inputs for a two-gauge LSTM and river interpolation.

Raw data is never overwritten. Missing hours, vertical-datum uncertainty and
unobserved interior water levels remain explicit. No pseudo-observations are
manufactured. Run after collect_interpolation_sources.py.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

import numpy as np
import pandas as pd

TIMEZONE = "Asia/Ho_Chi_Minh"
ANCHORS = ["CHAU_DOC", "CAN_THO"]
STAGE_RANGE_M = (-5.0, 6.0)  # Explicit research QC, not a correction to the source.
ALIASES = {"chaudoc": "CHAU_DOC", "cantho": "CAN_THO", "tanchau": "TAN_CHAU",
           "mythuan": "MY_THUAN", "mythaun": "MY_THUAN", "vamnao": "VAM_NAO",
           "vungtau": "VUNG_TAU", "binhdai": "BINH_DAI", "anthuan": "AN_THUAN",
           "bentrai": "BEN_TRAI", "trande": "TRAN_DE"}


def station_code(value: str) -> str:
    key = re.sub("[^a-z]", "", value.lower())
    matches = [code for name, code in ALIASES.items() if name in key]
    if len(set(matches)) != 1:
        raise ValueError(f"Unknown or ambiguous station: {value}")
    return matches[0]


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def normalized_frame(times, values, *, source: str, station: str, sheet: str, rows, columns,
                     variable: str, scale=1.0, original_unit="m", datum="not_verified") -> pd.DataFrame:
    times = pd.to_datetime(pd.Series(times).reset_index(drop=True), errors="coerce")
    values = pd.to_numeric(pd.Series(values).reset_index(drop=True), errors="coerce")
    result = pd.DataFrame({"timestamp_local": times, "station_code": station,
                           variable: values * scale, "original_value": values,
                           "original_unit": original_unit, "source_id": source,
                           "source_sheet": sheet, "source_row_1based": np.asarray(rows),
                           "source_column_1based": np.asarray(columns), "vertical_datum": datum})
    result = result.loc[result.timestamp_local.notna()].copy()
    result["timestamp_utc_assumed"] = result.timestamp_local.dt.tz_localize(TIMEZONE).dt.tz_convert("UTC")
    result["timezone_status"] = "assumed_local_UTC_plus_7_not_declared_in_source"
    result["observed_value_present"] = np.isfinite(result[variable])
    return result


def read_hull_discharge(raw: Path) -> pd.DataFrame:
    parts = []
    with pd.ExcelFile(raw / "hull_discharge_2001_2018.xlsx") as book:
        for sheet in book.sheet_names:
            df = pd.read_excel(book, sheet_name=sheet, header=None)
            # Verified workbook layout: repeated [datetime, Q, blank] year blocks.
            for column in range(0, df.shape[1] - 1, 3):
                if not isinstance(df.iat[0, column], (datetime, pd.Timestamp)):
                    raise ValueError(f"Changed Hull Q layout: {sheet}, column {column}")
                parts.append(normalized_frame(df[column], df[column + 1], source="hull_discharge_2001_2018",
                    station=station_code(sheet), sheet=sheet, rows=np.arange(len(df)) + 1,
                    columns=np.repeat(column + 2, len(df)), variable="discharge_m3_s", original_unit="m3/s",
                    datum="not_applicable"))
            print(f"Normalized discharge: {sheet}", flush=True)
    return pd.concat(parts, ignore_index=True)


def read_hull_water(raw: Path) -> pd.DataFrame:
    parts = []
    with pd.ExcelFile(raw / "hull_water_level_2016_2018.xlsx") as book:
        for sheet in book.sheet_names:
            df = pd.read_excel(book, sheet_name=sheet)
            assert str(df.columns[0]).lower() == "datetime"
            for column in range(1, len(df.columns)):
                parts.append(normalized_frame(df.iloc[:, 0], df.iloc[:, column], source="hull_water_level_2016_2018",
                    station=station_code(str(df.columns[column])), sheet=sheet, rows=np.arange(len(df)) + 2,
                    columns=np.repeat(column + 1, len(df)), variable="water_level_m", original_unit="m"))
    return pd.concat(parts, ignore_index=True)


def read_siwrr(raw: Path, variable: str) -> pd.DataFrame:
    water = variable == "water_level_m"
    source = "siwrr_water_level_2010_2011" if water else "siwrr_discharge_2010_2011"
    parts = []
    with pd.ExcelFile(raw / f"{source}.xls") as book:
        for sheet in book.sheet_names:
            df = pd.read_excel(book, sheet_name=sheet, header=None)
            header = " ".join(str(v) for v in df.iloc[1].dropna())
            if water:
                if not re.search(r"Unit\)\s*:\s*cm", header):
                    raise ValueError(f"Water-level unit not verified in {sheet}")
                if "State" not in header:
                    raise ValueError(f"State datum note missing in {sheet}")
            elif "m3/s" not in header:
                raise ValueError(f"Discharge unit not verified in {sheet}")
            days = pd.to_datetime(df.iloc[3:, 0], errors="coerce")
            for hour in range(24):
                if df.iat[2, hour + 1] != hour:
                    raise ValueError(f"Changed SIWRR hour columns: {sheet}")
                parts.append(normalized_frame(days + pd.to_timedelta(hour, unit="h"), df.iloc[3:, hour + 1],
                    source=source, station=station_code(sheet), sheet=sheet,
                    rows=np.arange(len(days)) + 4, columns=np.repeat(hour + 2, len(days)), variable=variable,
                    scale=0.01 if water else 1, original_unit="cm" if water else "m3/s",
                    datum="State_datum_as_declared_offset_to_Hon_Dau_not_verified" if water else "not_applicable"))
    return pd.concat(parts, ignore_index=True)


def read_project_water(raw: Path) -> pd.DataFrame:
    original = pd.read_csv(raw / "project_historical_water_level.csv")
    frame = normalized_frame(original.timestamp, original.water_level,
        source="project_historical_water_level", station="", sheet="CSV",
        rows=np.arange(len(original)) + 2, columns=np.repeat(3, len(original)), variable="water_level_m")
    frame["station_code"] = original.loc[frame.index, "station_name"].map(station_code)
    frame["source_original"] = original.loc[frame.index, "source"].values
    return frame


def read_latest_mrc(raw: Path) -> pd.DataFrame:
    from export_mrc_two_stations import read_native
    parts = []
    for code in ANCHORS:
        native, stats = read_native(raw / "mrc_api_20261120" / f"{code.lower()}.json", code)
        local = native.timestamp.dt.tz_convert(TIMEZONE).dt.tz_localize(None)
        frame = normalized_frame(local, native.water_level, source="mrc_api_20261120", station=code,
            sheet=stats["series_name"], rows=native.source_record_index.to_numpy() + 1,
            columns=np.repeat(2, len(native)), variable="water_level_m", original_unit="m",
            datum="not_declared_in_API_response")
        frame["timestamp_utc"] = native.timestamp.reset_index(drop=True)
        frame["timestamp_utc_assumed"] = pd.Series(pd.NaT, index=frame.index, dtype="datetime64[ns, UTC]")
        frame["timezone_status"] = "verified_epoch_milliseconds_in_source_JSON"
        parts.append(frame)
    return pd.concat(parts, ignore_index=True)


def extract_eidc(raw: Path, normalized: Path) -> dict:
    destination = raw / "eidc_extracted"
    destination.mkdir(exist_ok=True)
    with zipfile.ZipFile(raw / "eidc_discharge_2005_2015.zip") as archive:
        for info in archive.infolist():
            relative = PurePosixPath(info.filename.replace("\\", "/"))
            if relative.is_absolute() or ".." in relative.parts or ":" in info.filename or info.file_size > 100_000_000:
                raise ValueError("Unsafe EIDC archive member")
            if info.is_dir():
                continue
            path = destination.joinpath(*relative.parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read(info))
    ratings, fluxes = [], []
    for path in sorted((destination / "data").glob("*.csv")):
        if path.stem.lower().endswith("ratings"):
            df = pd.read_csv(path)
            date = pd.to_datetime(dict(year=df.Year, month=df.Month, day=df.Day), errors="coerce")
            # Source has multiple observations per day and NO hour column.
            output = pd.DataFrame({"date_local": date, "station_code": station_code(path.stem),
                "discharge_m3_s": pd.to_numeric(df["Discharge (m3/s)"], errors="coerce"),
                "ssc_mg_l": pd.to_numeric(df["Section Averaged SSC (mg/l)"], errors="coerce"),
                "sediment_flux_kg_s": pd.to_numeric(df["Sediment Flux (kg/s)"], errors="coerce"),
                "source_file": path.name, "source_row_1based": np.arange(len(df)) + 2,
                "time_precision": "date_only_hour_not_provided", "eligible_as_hourly_covariate": False})
            ratings.append(output)
        elif path.stem.lower().endswith("fluxes"):
            df = pd.read_csv(path)
            for year in df.columns[1:]:
                dates = pd.to_datetime(df.iloc[:, 0].astype(str) + "-" + year, format="%d-%b-%Y", errors="coerce")
                fluxes.append(pd.DataFrame({"date_local": dates, "station_code": station_code(path.stem),
                    "sediment_flux_original": pd.to_numeric(df[year], errors="coerce"),
                    "original_unit": "not_explicitly_verified_for_fluxes_files",
                    "source_file": path.name, "source_year_column": int(year),
                    "source_row_1based": np.arange(len(df)) + 2}))
    rating_data, flux_data = pd.concat(ratings, ignore_index=True), pd.concat(fluxes, ignore_index=True)
    rating_data.to_parquet(normalized / "eidc_adcp_ratings_date_only.parquet", index=False)
    flux_data.to_parquet(normalized / "eidc_sediment_flux_daily.parquet", index=False)
    # Original ADCP instrument calibration is retained unchanged, not turned into water-level labels.
    shutil.copy2(destination / "data" / "Adcpcalibrations.csv", normalized / "eidc_instrument_calibration.csv")
    return {"rating_records": len(rating_data), "daily_flux_cells": len(flux_data),
            "rating_min_date": str(rating_data.date_local.min()), "rating_max_date": str(rating_data.date_local.max()),
            "hourly_discharge_series_present_in_delivered_files": False,
            "note": "Catalogue description mentions hourly series; actual ratings CSVs have no hour. Flux CSVs are daily sediment flux, not river discharge."}


def extract_bathymetry(root: Path) -> pd.DataFrame:
    import py7zr
    import shapefile
    from pyproj import CRS, Transformer
    destination = root / "raw" / "hull_bathymetry_shapefile"
    destination.mkdir(exist_ok=True)
    if not list(destination.rglob("*.shp")):
        with py7zr.SevenZipFile(root / "raw" / "hull_bathymetry_2018.7z", "r") as archive:
            for name in archive.getnames():
                path = PurePosixPath(name.replace("\\", "/"))
                if path.is_absolute() or ".." in path.parts or ":" in name:
                    raise ValueError("Unsafe bathymetry archive member")
            archive.extractall(destination)
    source = next(destination.rglob("*.shp"))
    crs = CRS.from_wkt(source.with_suffix(".prj").read_text())
    transform = Transformer.from_crs(crs, 4326, always_xy=True)
    with shapefile.Reader(str(source), encoding="utf-8") as reader:
        rows = np.empty((len(reader), 4), dtype=np.float64)
        for i, record in enumerate(reader.iterShapeRecords(fields=["Z_HonDau_m"])):
            x, y = record.shape.points[0]
            rows[i] = (record.record.oid, x, y, record.record[0])
    longitude, latitude = transform.transform(rows[:, 1], rows[:, 2])
    frame = pd.DataFrame({"record_id": rows[:, 0].astype(np.int64), "x_utm48n_m": rows[:, 1],
        "y_utm48n_m": rows[:, 2], "longitude": longitude, "latitude": latitude,
        "bed_elevation_hon_dau_m": rows[:, 3], "survey_year": 2018})
    if not np.isfinite(frame.to_numpy()).all():
        raise ValueError("Non-finite bathymetry coordinates or elevations")
    frame.to_parquet(root / "normalized" / "bathymetry_2018_all_points.parquet", index=False)
    frame.to_csv(root / "normalized" / "bathymetry_2018_all_points.csv.gz", index=False, float_format="%.11g")
    return frame


def summarize(frame: pd.DataFrame, value: str) -> list[dict]:
    records = []
    for (source, station), group in frame.groupby(["source_id", "station_code"], sort=True):
        numeric = group[value].replace([np.inf, -np.inf], np.nan)
        records.append({"source_id": source, "station_code": station, "rows": len(group),
            "present_values": int(numeric.notna().sum()), "missing_values": int(numeric.isna().sum()),
            "start_local": str(group.timestamp_local.min()), "end_local": str(group.timestamp_local.max()),
            "minimum": float(numeric.min()) if numeric.notna().any() else None,
            "maximum": float(numeric.max()) if numeric.notna().any() else None,
            "negative_values_retained": int((numeric < 0).sum())})
    return records


def strict_windows(observed: np.ndarray, history: int, horizon: int, lo: int, hi: int) -> np.ndarray:
    width = history + horizon
    if hi - lo < width:
        return np.empty(0, dtype=np.int64)
    good = observed[lo:hi].all(axis=1).astype(np.int64)
    prefix = np.r_[0, np.cumsum(good)]
    return np.flatnonzero(prefix[width:] - prefix[:-width] == width).astype(np.int64) + lo


def build_temporal(root: Path, water: pd.DataFrame, discharge: pd.DataFrame) -> dict:
    primary_source = "mrc_api_20261120" if (water.source_id == "mrc_api_20261120").any() else "project_historical_water_level"
    primary = water.loc[(water.source_id == primary_source) & water.station_code.isin(ANCHORS)].copy()
    primary["suspect_range"] = ~primary.water_level_m.between(*STAGE_RANGE_M) & primary.water_level_m.notna()
    # This is an explicit, configurable research plausibility rule, not a corrected measurement.
    suspects = primary.loc[primary.suspect_range]
    suspects.to_parquet(root / "quality" / "water_level_suspect_range.parquet", index=False)
    keys = ["timestamp_local", "station_code"]
    conflicts = primary.groupby(keys).water_level_m.nunique(dropna=True)
    conflict_keys = conflicts[conflicts > 1].index
    primary["conflicting_duplicate"] = pd.MultiIndex.from_frame(primary[keys]).isin(conflict_keys)
    primary["on_15min_grid"] = (primary.timestamp_local.dt.minute % 15 == 0) & (primary.timestamp_local.dt.second == 0)
    primary["eligible_training_measurement"] = (primary.observed_value_present & ~primary.suspect_range
        & ~primary.conflicting_duplicate & primary.on_15min_grid)
    primary.to_parquet(root / "normalized" / "water_levels_2stations_with_qc.parquet", index=False)
    clean = primary.loc[primary.eligible_training_measurement].drop_duplicates(keys)
    index = pd.date_range(primary.timestamp_local.min().ceil("15min"), primary.timestamp_local.max().floor("15min"), freq="15min")
    levels = clean.pivot(index="timestamp_local", columns="station_code", values="water_level_m").reindex(index=index, columns=ANCHORS)
    values = levels.to_numpy(dtype=np.float32)
    observed = np.isfinite(values)
    change = np.full_like(values, np.nan)
    adjacent_observed = observed[1:] & observed[:-1]
    change[1:] = np.where(adjacent_observed, np.diff(values, axis=0) * 4, np.nan)
    n = len(index)
    train_end, val_end = int(n * .7), int(n * .85)
    mean, scale = np.nanmean(values[:train_end], axis=0), np.nanstd(values[:train_end], axis=0)
    if not np.isfinite(mean).all() or not (scale > 0).all():
        raise ValueError("Training split has missing or constant station values")
    history, horizon = 288, 96
    starts = {"train": strict_windows(observed, history, horizon, 0, train_end),
              "validation": strict_windows(observed, history, horizon, train_end, val_end),
              "test": strict_windows(observed, history, horizon, val_end, n)}
    if any(len(v) == 0 for v in starts.values()):
        raise ValueError("A temporal split has no complete 72h -> 24h windows")
    seconds = index.hour * 3600 + index.minute * 60
    phase = (index.dayofyear - 1 + seconds / 86400) / np.where(index.is_leap_year, 366, 365)
    calendar = np.column_stack((np.sin(2 * np.pi * seconds / 86400), np.cos(2 * np.pi * seconds / 86400),
                                np.sin(2 * np.pi * phase), np.cos(2 * np.pi * phase))).astype(np.float32)
    # Q is a past-only optional covariate. No forward interpolation across missing years.
    q = np.full_like(values, np.nan)
    q_age = np.full_like(values, np.nan)
    for column, station in enumerate(ANCHORS):
        data = discharge.loc[(discharge.source_id == "hull_discharge_2001_2018") & (discharge.station_code == station)
                             & discharge.observed_value_present].sort_values("timestamp_local").drop_duplicates("timestamp_local")
        match = pd.merge_asof(pd.DataFrame({"timestamp_local": index}),
            data[["timestamp_local", "discharge_m3_s"]].assign(source_timestamp=data.timestamp_local),
            on="timestamp_local", direction="backward", tolerance=pd.Timedelta(minutes=59))
        q[:, column] = match.discharge_m3_s.to_numpy(dtype=np.float32)
        q_age[:, column] = ((match.timestamp_local - match.source_timestamp).dt.total_seconds() / 60).to_numpy(dtype=np.float32)
    timestamps_utc = index.tz_localize(TIMEZONE).tz_convert("UTC").as_unit("ns").asi8
    np.savez_compressed(root / "training" / "lstm2_water_15min.npz", timestamps_utc_ns=timestamps_utc,
        levels_m=values, observed=observed, station_codes=np.asarray(ANCHORS), calendar_features=calendar,
        water_level_change_m_per_hour=change,
        discharge_history_m3_s=q, discharge_history_observed=np.isfinite(q), discharge_history_age_minutes=q_age,
        train_mean=mean, train_scale=scale, train_end=np.int64(train_end), validation_end=np.int64(val_end),
        input_steps=np.int64(history), output_steps=np.int64(horizon), step_minutes=np.int64(15),
        train_window_start=starts["train"], validation_window_start=starts["validation"], test_window_start=starts["test"])
    wide = levels.rename(columns={code: f"water_level_{code.lower()}_m" for code in ANCHORS}).reset_index(names="timestamp_local")
    wide["timestamp_utc" if primary_source == "mrc_api_20261120" else "timestamp_utc_assumed"] = index.tz_localize(TIMEZONE).tz_convert("UTC")
    for col, code in enumerate(ANCHORS):
        wide[f"observed_{code.lower()}"] = observed[:, col]
    wide.to_csv(root / "training" / "water_levels_2stations_15min.csv.gz", index=False)
    return {"primary_source_id": primary_source, "station_order": ANCHORS, "start_local": str(index[0]), "end_local": str(index[-1]),
        "step_minutes": 15, "grid_steps": n, "eligible_points_per_station": observed.sum(axis=0).tolist(),
        "missing_grid_steps_per_station": (~observed).sum(axis=0).tolist(),
        "valid_72h_to_24h_windows": {key: len(value) for key, value in starts.items()},
        "split_boundaries_local": {"train_end_exclusive": str(index[train_end]), "validation_end_exclusive": str(index[val_end])},
        "suspect_range_records": len(suspects), "research_range_rule_m": list(STAGE_RANGE_M),
        "conflicting_timestamp_station_keys": len(conflict_keys), "off_grid_records": int((~primary.on_15min_grid).sum()),
        "past_discharge_coverage_per_station": np.isfinite(q).sum(axis=0).tolist(),
        "timezone_verified": primary_source == "mrc_api_20261120", "common_vertical_datum_verified": False,
        "discharge_covariate_timezone_verified": False,
        "interpolated_observations_created": 0,
        "normalization": "mean/std from observed training split only; no fitting on validation/test",
        "window_rule": "all 288 input and 96 target steps observed at BOTH stations; windows stay wholly inside one time split"}


def build_auxiliary_hourly(root: Path, water: pd.DataFrame, discharge: pd.DataFrame) -> dict:
    water = water.loc[(water.source_id == "siwrr_water_level_2010_2011") & water.station_code.isin(ANCHORS)]
    index = pd.date_range(water.timestamp_local.min(), water.timestamp_local.max(), freq="h")
    levels = water.pivot(index="timestamp_local", columns="station_code", values="water_level_m").reindex(index=index, columns=ANCHORS).to_numpy(np.float32)
    observed = np.isfinite(levels)
    q = discharge.loc[(discharge.source_id == "siwrr_discharge_2010_2011") & discharge.station_code.isin(ANCHORS)]
    flows = q.pivot(index="timestamp_local", columns="station_code", values="discharge_m3_s").reindex(index=index, columns=ANCHORS).to_numpy(np.float32)
    n, history, horizon = len(index), 72, 24
    train_end, val_end = int(n * .7), int(n * .85)
    starts = {"train": strict_windows(observed, history, horizon, 0, train_end),
              "validation": strict_windows(observed, history, horizon, train_end, val_end),
              "test": strict_windows(observed, history, horizon, val_end, n)}
    np.savez_compressed(root / "training" / "lstm2_auxiliary_hourly_2010_2011.npz",
        timestamps_utc_ns=index.tz_localize(TIMEZONE).tz_convert("UTC").as_unit("ns").asi8,
        station_codes=np.asarray(ANCHORS), levels_m=levels, observed=observed,
        discharge_history_m3_s=flows, discharge_history_observed=np.isfinite(flows),
        train_mean=np.nanmean(levels[:train_end], axis=0), train_scale=np.nanstd(levels[:train_end], axis=0),
        train_end=np.int64(train_end), validation_end=np.int64(val_end),
        input_steps=np.int64(history), output_steps=np.int64(horizon), step_minutes=np.int64(60),
        train_window_start=starts["train"], validation_window_start=starts["validation"], test_window_start=starts["test"])
    return {"grid_steps": n, "step_minutes": 60, "start_local": str(index[0]), "end_local": str(index[-1]),
            "input_steps": history, "output_steps": horizon, "valid_windows": {k: len(v) for k, v in starts.items()},
            "upsampled_to_15min": False, "stage_unit_source": "cm explicitly declared in sheet, converted to m",
            "datum_source": "State datum declared in original workbook; relation to project gauge datums not verified"}


def extract_pdfs(root: Path) -> list[dict]:
    from pypdf import PdfReader
    records = []
    for path in sorted((root / "raw").glob("*.pdf")):
        reader = PdfReader(path)
        pages = [page.extract_text() or "" for page in reader.pages]
        target = root / "references" / f"{path.stem}.txt"
        target.write_text("\n\n".join(f"=== SOURCE PAGE {i + 1} ===\n{text}" for i, text in enumerate(pages)), encoding="utf-8")
        records.append({"file": f"raw/{path.name}", "pages": len(pages), "text_file": f"references/{target.name}",
                        "used_as_training_labels": False, "status": "reference_document_not_raw_velocity_timeseries"})
    return records


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    root = args.bundle.resolve()
    for directory in ("normalized", "training", "quality", "references", "spatial", "tools"):
        (root / directory).mkdir(parents=True, exist_ok=True)
    raw = root / "raw"
    water_sources = [read_project_water(raw), read_hull_water(raw), read_siwrr(raw, "water_level_m")]
    if (raw / "mrc_api_20261120" / "chau_doc.json").exists():
        water_sources.append(read_latest_mrc(raw))
    water = pd.concat(water_sources, ignore_index=True)
    water.to_parquet(root / "normalized" / "water_levels_all_sources.parquet", index=False)
    print(f"Water-level cells retained: {len(water):,}", flush=True)
    discharge = pd.concat([read_hull_discharge(raw), read_siwrr(raw, "discharge_m3_s")], ignore_index=True)
    discharge.to_parquet(root / "normalized" / "discharge_all_sources.parquet", index=False)
    print(f"Discharge cells retained: {len(discharge):,}", flush=True)
    report = {"water_levels": summarize(water, "water_level_m"), "discharge": summarize(discharge, "discharge_m3_s"),
              "eidc": extract_eidc(raw, root / "normalized")}
    bathymetry = extract_bathymetry(root)
    report["bathymetry"] = {"points": len(bathymetry), "source_crs": "EPSG:32648", "vertical_datum": "Hon Dau MSL", "survey_year": 2018}
    report["lstm2"] = build_temporal(root, water, discharge)
    report["auxiliary_hourly"] = build_auxiliary_hourly(root, water, discharge)
    report["pdf_references"] = extract_pdfs(root)
    write_json(root / "quality" / "data_quality_report.json", report)
    print(json.dumps({"bathymetry_points": len(bathymetry), "lstm2": report["lstm2"]}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main()
