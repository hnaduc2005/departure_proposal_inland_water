from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import requests


PROJECT_DIR = Path(__file__).resolve().parents[2]
BUNDLE_DIR = PROJECT_DIR / "backend" / "data" / "gnn_supplemental"
RAW_DIR = BUNDLE_DIR / "raw"
PROCESSED_DIR = BUNDLE_DIR / "processed"

STATIONS = (
    {"id": "tc", "name": "Tan Chau", "latitude": 10.80062008, "longitude": 105.2480164},
    {"id": "cd", "name": "Chau Doc", "latitude": 10.7052803, "longitude": 105.1335068},
    {"id": "vn", "name": "Vam Nao", "latitude": 10.57865047, "longitude": 105.3633728},
    {"id": "mt", "name": "My Thuan", "latitude": 10.27532005, "longitude": 105.9263229},
    {"id": "ct", "name": "Can Tho", "latitude": 10.05288889, "longitude": 105.7871389},
)

DEFAULT_START = "20180425"
DEFAULT_END = "20260824"
AOI_BBOX = (105.05, 10.0, 106.0, 10.86)
POWER_METEOROLOGY_PARAMETERS = (
    "T2M",
    "RH2M",
    "PS",
    "WS10M",
    "WD10M",
)


def _ensure_directories() -> None:
    for path in (
        RAW_DIR / "hydrorivers",
        RAW_DIR / "hydrobasins",
        RAW_DIR / "dem",
        RAW_DIR / "rainfall",
        RAW_DIR / "tide",
        RAW_DIR / "surface_water",
        PROCESSED_DIR,
    ):
        path.mkdir(parents=True, exist_ok=True)


def _json_dump(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _request(url: str, params: list[tuple[str, str]] | dict[str, Any]) -> requests.Response:
    response = requests.get(
        url,
        params=params,
        headers={"User-Agent": "NCKH-GNN-dataset-builder/1.0"},
        timeout=(20, 300),
    )
    response.raise_for_status()
    return response


def download_power_rainfall(start: str, end: str, force: bool = False) -> None:
    """Download daily IMERG and hourly MERRA-2 rainfall at the five stations."""

    base = "https://power.larc.nasa.gov/api/temporal"
    rainfall_dir = RAW_DIR / "rainfall"
    for station in STATIONS:
        requests_to_make = (
            (
                "imerg_daily",
                f"{base}/daily/point",
                "IMERG_PRECTOT,IMERG_PRECTOT_COUNT",
            ),
            (
                "merra2_hourly",
                f"{base}/hourly/point",
                "PRECTOTCORR",
            ),
        )
        for product, url, parameters in requests_to_make:
            output = rainfall_dir / f"nasa_power_{product}_{station['id']}.json"
            if output.exists() and output.stat().st_size > 1_000 and not force:
                print(f"skip {output.name}", flush=True)
                continue
            response = _request(
                url,
                {
                    "parameters": parameters,
                    "community": "AG",
                    "longitude": station["longitude"],
                    "latitude": station["latitude"],
                    "start": start,
                    "end": end,
                    "format": "JSON",
                    "time-standard": "UTC",
                },
            )
            output.write_bytes(response.content)
            print(f"downloaded {output.name}: {len(response.content):,} bytes", flush=True)

    _pack_power_rainfall()


def _power_series(path: Path, parameter: str) -> tuple[dict[str, float], dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    values = payload["properties"]["parameter"][parameter]
    return ({str(key): float(value) for key, value in values.items()}, payload)


def _pack_power_rainfall() -> None:
    rainfall_dir = RAW_DIR / "rainfall"
    station_ids = np.asarray([station["id"] for station in STATIONS], dtype="U8")

    daily_by_station: list[dict[str, float]] = []
    count_by_station: list[dict[str, float]] = []
    daily_payloads: list[dict[str, Any]] = []
    hourly_by_station: list[dict[str, float]] = []
    hourly_payloads: list[dict[str, Any]] = []

    for station in STATIONS:
        daily_path = rainfall_dir / f"nasa_power_imerg_daily_{station['id']}.json"
        hourly_path = rainfall_dir / f"nasa_power_merra2_hourly_{station['id']}.json"
        daily, daily_payload = _power_series(daily_path, "IMERG_PRECTOT")
        counts, _ = _power_series(daily_path, "IMERG_PRECTOT_COUNT")
        hourly, hourly_payload = _power_series(hourly_path, "PRECTOTCORR")
        daily_by_station.append(daily)
        count_by_station.append(counts)
        daily_payloads.append(daily_payload)
        hourly_by_station.append(hourly)
        hourly_payloads.append(hourly_payload)

    daily_keys = sorted(set().union(*(values.keys() for values in daily_by_station)))
    daily_values = np.full((len(daily_keys), len(STATIONS)), np.nan, dtype=np.float32)
    daily_counts = np.full_like(daily_values, np.nan)
    for station_index, (values, counts) in enumerate(zip(daily_by_station, count_by_station)):
        for row_index, key in enumerate(daily_keys):
            value = values.get(key, -999.0)
            count = counts.get(key, -999.0)
            if value != -999.0:
                daily_values[row_index, station_index] = value
            if count != -999.0:
                daily_counts[row_index, station_index] = count

    hourly_keys = sorted(set().union(*(values.keys() for values in hourly_by_station)))
    hourly_values = np.full((len(hourly_keys), len(STATIONS)), np.nan, dtype=np.float32)
    for station_index, values in enumerate(hourly_by_station):
        for row_index, key in enumerate(hourly_keys):
            value = values.get(key, -999.0)
            if value != -999.0:
                hourly_values[row_index, station_index] = value

    source_hourly_units = str(
        hourly_payloads[0]
        .get("parameters", {})
        .get("PRECTOTCORR", {})
        .get("units", "")
    ).lower()
    if source_hourly_units == "mm/day":
        hourly_values /= 24.0
        hourly_unit_conversion = "divided returned mm/day precipitation rate by 24"
    elif source_hourly_units in {"mm/hour", "mm/hr"}:
        hourly_unit_conversion = "none"
    else:
        raise ValueError(
            f"Unsupported PRECTOTCORR unit from NASA POWER: {source_hourly_units!r}"
        )

    daily_timestamp = np.asarray(
        [
            int(datetime.strptime(key, "%Y%m%d").replace(tzinfo=timezone.utc).timestamp())
            for key in daily_keys
        ],
        dtype=np.int64,
    )
    hourly_timestamp = np.asarray(
        [
            int(datetime.strptime(key, "%Y%m%d%H").replace(tzinfo=timezone.utc).timestamp())
            for key in hourly_keys
        ],
        dtype=np.int64,
    )

    np.savez_compressed(
        PROCESSED_DIR / "rain_imerg_daily.npz",
        station_id=station_ids,
        timestamp_utc_s=daily_timestamp,
        precipitation_mm_day=daily_values,
        wet_half_hour_retrieval_count=daily_counts,
        valid_mask=np.isfinite(daily_values),
    )
    np.savez_compressed(
        PROCESSED_DIR / "rain_merra2_hourly.npz",
        station_id=station_ids,
        timestamp_utc_s=hourly_timestamp,
        precipitation_mm_hour=hourly_values,
        valid_mask=np.isfinite(hourly_values),
    )
    identical_hourly_series = [
        [str(station_ids[first]), str(station_ids[second])]
        for first in range(len(STATIONS))
        for second in range(first + 1, len(STATIONS))
        if np.allclose(
            hourly_values[:, first], hourly_values[:, second], equal_nan=True
        )
    ]

    _json_dump(
        PROCESSED_DIR / "rainfall_metadata.json",
        {
            "station_order": station_ids.tolist(),
            "imerg_daily": {
                "source": "NASA POWER / GPM IMERG",
                "spatial_resolution": "0.1 degree",
                "time_standard": "UTC",
                "start": daily_keys[0],
                "end": daily_keys[-1],
                "rows": len(daily_keys),
                "missing_by_station": np.isnan(daily_values).sum(axis=0).tolist(),
                "header": daily_payloads[0].get("header"),
                "parameters": daily_payloads[0].get("parameters"),
            },
            "merra2_hourly": {
                "source": "NASA POWER / MERRA-2 and GEOS-IT",
                "spatial_resolution": "0.5 x 0.625 degree",
                "time_standard": "UTC",
                "start": hourly_keys[0],
                "end": hourly_keys[-1],
                "rows": len(hourly_keys),
                "missing_by_station": np.isnan(hourly_values).sum(axis=0).tolist(),
                "source_units": source_hourly_units,
                "processed_units": "mm/hour",
                "unit_conversion": hourly_unit_conversion,
                "identical_station_series": identical_hourly_series,
                "spatial_sampling_warning": "POWER point requests sample the native 0.5 x 0.625 degree grid. Stations in the same grid cell are not independent node observations; retain a shared-grid indicator or use one value for that cell.",
                "header": hourly_payloads[0].get("header"),
                "parameters": hourly_payloads[0].get("parameters"),
            },
        },
    )


def download_power_meteorology(start: str, end: str, force: bool = False) -> None:
    """Download hourly non-precipitation meteorology from NASA POWER.

    Temperature, humidity, pressure, wind speed and wind direction are retained
    at their native hourly resolution.  The GNN preprocessing step performs the
    causal one-completed-hour alignment to the 15-minute model grid.
    """

    rainfall_dir = RAW_DIR / "rainfall"
    url = "https://power.larc.nasa.gov/api/temporal/hourly/point"
    parameters = ",".join(POWER_METEOROLOGY_PARAMETERS)
    for station in STATIONS:
        for chunk_start, chunk_end in _year_chunks(start, end):
            output = rainfall_dir / (
                f"nasa_power_meteorology_hourly_{station['id']}_"
                f"{chunk_start}_{chunk_end}.json"
            )
            if output.exists() and output.stat().st_size > 1_000 and not force:
                print(f"skip {output.name}", flush=True)
                continue
            response = _request(
                url,
                {
                    "parameters": parameters,
                    "community": "AG",
                    "longitude": station["longitude"],
                    "latitude": station["latitude"],
                    "start": chunk_start,
                    "end": chunk_end,
                    "format": "JSON",
                    "time-standard": "UTC",
                },
            )
            output.write_bytes(response.content)
            print(
                f"downloaded {output.name}: {len(response.content):,} bytes",
                flush=True,
            )

    _pack_power_meteorology()


def _pack_power_meteorology() -> None:
    rainfall_dir = RAW_DIR / "rainfall"
    station_ids = np.asarray([station["id"] for station in STATIONS], dtype="U8")
    payloads: list[dict[str, Any]] = []
    series_by_parameter: dict[str, list[dict[str, float]]] = {
        parameter: [] for parameter in POWER_METEOROLOGY_PARAMETERS
    }

    for station in STATIONS:
        paths = sorted(
            rainfall_dir.glob(f"nasa_power_meteorology_hourly_{station['id']}_*.json")
        )
        if not paths:
            raise FileNotFoundError(
                f"No POWER meteorology chunks found for station {station['id']}"
            )
        merged = {parameter: {} for parameter in POWER_METEOROLOGY_PARAMETERS}
        for path in paths:
            payload = json.loads(path.read_text(encoding="utf-8"))
            payloads.append(payload)
            for parameter in POWER_METEOROLOGY_PARAMETERS:
                values = payload["properties"]["parameter"][parameter]
                for key, value in values.items():
                    key = str(key)
                    numeric = float(value)
                    previous = merged[parameter].get(key)
                    if previous is not None and previous != numeric:
                        raise ValueError(
                            f"Conflicting POWER value for {station['id']} "
                            f"{parameter} at {key}"
                        )
                    merged[parameter][key] = numeric
        for parameter in POWER_METEOROLOGY_PARAMETERS:
            series_by_parameter[parameter].append(merged[parameter])

    hourly_keys = sorted(
        set().union(
            *(
                values.keys()
                for parameter_values in series_by_parameter.values()
                for values in parameter_values
            )
        )
    )
    values_by_parameter: dict[str, np.ndarray] = {}
    for parameter, station_series in series_by_parameter.items():
        values = np.full((len(hourly_keys), len(STATIONS)), np.nan, dtype=np.float32)
        for station_index, series in enumerate(station_series):
            for row_index, key in enumerate(hourly_keys):
                value = series.get(key, -999.0)
                if value != -999.0:
                    values[row_index, station_index] = value
        values_by_parameter[parameter] = values

    timestamp = np.asarray(
        [
            int(datetime.strptime(key, "%Y%m%d%H").replace(tzinfo=timezone.utc).timestamp())
            for key in hourly_keys
        ],
        dtype=np.int64,
    )
    unit_by_parameter = {
        parameter: str(
            payloads[0].get("parameters", {}).get(parameter, {}).get("units", "")
        )
        for parameter in POWER_METEOROLOGY_PARAMETERS
    }
    expected_units = {
        "T2M": {"C"},
        "RH2M": {"%"},
        "PS": {"kPa"},
        "WS10M": {"m/s"},
        "WD10M": {"Degrees"},
    }
    for parameter, allowed in expected_units.items():
        if unit_by_parameter[parameter] not in allowed:
            raise ValueError(
                f"Unsupported {parameter} unit from NASA POWER: "
                f"{unit_by_parameter[parameter]!r}"
            )

    stacked = np.stack(
        [values_by_parameter[parameter] for parameter in POWER_METEOROLOGY_PARAMETERS],
        axis=-1,
    )
    np.savez_compressed(
        PROCESSED_DIR / "meteorology_power_hourly.npz",
        station_id=station_ids,
        timestamp_utc_s=timestamp,
        parameter_name=np.asarray(POWER_METEOROLOGY_PARAMETERS, dtype="U16"),
        values=stacked,
        air_temperature_c=values_by_parameter["T2M"],
        relative_humidity_pct=values_by_parameter["RH2M"],
        surface_pressure_kpa=values_by_parameter["PS"],
        wind_speed_10m_m_s=values_by_parameter["WS10M"],
        wind_direction_10m_deg=values_by_parameter["WD10M"],
        valid_mask=np.isfinite(stacked),
    )
    identical_series: dict[str, list[list[str]]] = {}
    for parameter, values in values_by_parameter.items():
        identical_series[parameter] = [
            [str(station_ids[first]), str(station_ids[second])]
            for first in range(len(STATIONS))
            for second in range(first + 1, len(STATIONS))
            if np.allclose(values[:, first], values[:, second], equal_nan=True)
        ]
    _json_dump(
        PROCESSED_DIR / "meteorology_power_metadata.json",
        {
            "source": "NASA POWER / MERRA-2 and GEOS-IT",
            "api": "https://power.larc.nasa.gov/api/temporal/hourly/point",
            "station_order": station_ids.tolist(),
            "parameters": list(POWER_METEOROLOGY_PARAMETERS),
            "units": unit_by_parameter,
            "time_standard": "UTC",
            "spatial_resolution": "0.5 x 0.625 degree",
            "start": hourly_keys[0],
            "end": hourly_keys[-1],
            "rows": len(hourly_keys),
            "missing_by_parameter_and_station": {
                parameter: np.isnan(values).sum(axis=0).tolist()
                for parameter, values in values_by_parameter.items()
            },
            "identical_station_series": identical_series,
            "availability_policy": (
                "The GNN builder shifts values by one completed UTC hour and "
                "uses backward/as-of alignment only."
            ),
            "spatial_sampling_warning": (
                "POWER point requests sample the native 0.5 x 0.625 degree grid; "
                "nearby stations may share a grid-cell value."
            ),
            "header": payloads[0].get("header"),
            "parameter_metadata": payloads[0].get("parameters"),
        },
    )


def _year_chunks(start: str, end: str) -> list[tuple[str, str]]:
    """Split an inclusive YYYYMMDD interval into inclusive calendar-year chunks."""

    start_dt = datetime.strptime(start, "%Y%m%d").replace(tzinfo=timezone.utc)
    end_dt = datetime.strptime(end, "%Y%m%d").replace(tzinfo=timezone.utc)
    if end_dt < start_dt:
        raise ValueError("end must not be before start")
    chunks: list[tuple[str, str]] = []
    cursor = start_dt
    while cursor <= end_dt:
        year_end = datetime(cursor.year, 12, 31, tzinfo=timezone.utc)
        chunk_end = min(year_end, end_dt)
        chunks.append((cursor.strftime("%Y%m%d"), chunk_end.strftime("%Y%m%d")))
        cursor = datetime(cursor.year + 1, 1, 1, tzinfo=timezone.utc)
    return chunks


def _month_chunks(start: str, end: str) -> list[tuple[datetime, datetime]]:
    start_dt = datetime.strptime(start, "%Y%m%d").replace(tzinfo=timezone.utc)
    end_dt = datetime.strptime(end, "%Y%m%d").replace(tzinfo=timezone.utc)
    chunks: list[tuple[datetime, datetime]] = []
    cursor = start_dt
    while cursor < end_dt:
        if cursor.month == 12:
            next_month = datetime(cursor.year + 1, 1, 1, tzinfo=timezone.utc)
        else:
            next_month = datetime(cursor.year, cursor.month + 1, 1, tzinfo=timezone.utc)
        chunk_end = min(next_month, end_dt)
        chunks.append((cursor, chunk_end))
        cursor = chunk_end
    return chunks


def download_vung_tau_tide(start: str, end: str, force: bool = False) -> None:
    """Download IOC Vung Tau observations and aggregate raw minute data hourly.

    The IOC service silently truncates long requests, so requests are split by month.
    Radar is preferred; pressure/alternate radar/encoder series are only requested when
    radar covers less than 85% of a month.  The selected sensor is retained so callers
    can account for datum changes rather than treating a spliced record as homogeneous.
    """

    tide_dir = RAW_DIR / "tide"
    url = "https://www.ioc-sealevelmonitoring.org/service.php"
    hourly_samples: dict[int, list[float]] = defaultdict(list)
    hourly_sensor: dict[int, str] = {}
    sensor_priority = ("rad", "prs", "ra2", "ra3", "enc")
    month_stats: list[dict[str, Any]] = []
    raw_rows = 0

    for chunk_start, chunk_end in _month_chunks(start, end):
        expected_hours = max(1, int((chunk_end - chunk_start).total_seconds() // 3600))
        candidates: list[tuple[str, dict[int, list[float]], int]] = []
        for sensor in sensor_priority:
            output = tide_dir / (
                f"ioc_vung_tau_{sensor}_{chunk_start:%Y%m%d}_{chunk_end:%Y%m%d}.json"
            )
            if not output.exists() or output.stat().st_size < 2 or force:
                params = [
                    ("query", "data"),
                    ("code", "vung"),
                    ("timestart", chunk_start.strftime("%Y-%m-%dT%H:%M")),
                    ("timestop", chunk_end.strftime("%Y-%m-%dT%H:%M")),
                    ("includesensors[]", sensor),
                    ("format", "json"),
                ]
                response = _request(url, params)
                output.write_bytes(response.content)
                print(f"downloaded {output.name}: {len(response.content):,} bytes", flush=True)
            else:
                print(f"skip {output.name}", flush=True)

            records = json.loads(output.read_text(encoding="utf-8"))
            sensor_hours: dict[int, list[float]] = defaultdict(list)
            accepted = 0
            for record in records:
                if record.get("sensor") != sensor:
                    continue
                try:
                    observed_at = datetime.strptime(
                        str(record["stime"]).strip(), "%Y-%m-%d %H:%M:%S"
                    ).replace(tzinfo=timezone.utc)
                    value = float(record["slevel"])
                except (KeyError, TypeError, ValueError):
                    continue
                if not (chunk_start <= observed_at < chunk_end) or not (-20.0 < value < 20.0):
                    continue
                hour = int(observed_at.timestamp()) // 3600 * 3600
                sensor_hours[hour].append(value)
                accepted += 1
            candidates.append((sensor, sensor_hours, accepted))
            del records
            if len(sensor_hours) >= math.ceil(expected_hours * 0.85):
                break

        selected_sensor, selected_hours, accepted = max(
            candidates, key=lambda item: (len(item[1]), -sensor_priority.index(item[0]))
        )
        for hour, values_for_hour in selected_hours.items():
            hourly_samples[hour].extend(values_for_hour)
            hourly_sensor[hour] = selected_sensor
        raw_rows += accepted
        month_stats.append(
            {
                "month_start": chunk_start.isoformat(),
                "month_end_exclusive": chunk_end.isoformat(),
                "expected_hours": expected_hours,
                "selected_sensor": selected_sensor if selected_hours else None,
                "available_hours": len(selected_hours),
                "coverage_fraction": len(selected_hours) / expected_hours,
            }
        )

    timestamps = np.asarray(sorted(hourly_samples), dtype=np.int64)
    values = np.asarray(
        [float(np.median(hourly_samples[int(timestamp)])) for timestamp in timestamps],
        dtype=np.float32,
    )
    sample_count = np.asarray(
        [len(hourly_samples[int(timestamp)]) for timestamp in timestamps],
        dtype=np.int16,
    )
    sensor_code = np.asarray(
        [hourly_sensor[int(timestamp)] for timestamp in timestamps], dtype="U3"
    )
    spread = np.asarray(
        [
            float(np.percentile(hourly_samples[int(timestamp)], 75) - np.percentile(hourly_samples[int(timestamp)], 25))
            for timestamp in timestamps
        ],
        dtype=np.float32,
    )
    np.savez_compressed(
        PROCESSED_DIR / "tide_vung_tau_hourly.npz",
        timestamp_utc_s=timestamps,
        sea_level_m=values,
        source_sample_count=sample_count,
        within_hour_iqr_m=spread,
        sensor_code=sensor_code,
        latitude=np.asarray([10.34], dtype=np.float64),
        longitude=np.asarray([107.071], dtype=np.float64),
    )
    requested_start = datetime.strptime(start, "%Y%m%d").replace(tzinfo=timezone.utc)
    requested_end = datetime.strptime(end, "%Y%m%d").replace(tzinfo=timezone.utc)
    expected_total_hours = int((requested_end - requested_start).total_seconds() // 3600)
    sensor_hour_counts = {
        sensor: int(np.sum(sensor_code == sensor)) for sensor in sensor_priority
    }
    _json_dump(
        PROCESSED_DIR / "tide_vung_tau_metadata.json",
        {
            "source": "IOC Sea Level Station Monitoring Facility",
            "station_code": "vung",
            "station_name": "Vung Tau",
            "sensor_priority": list(sensor_priority),
            "sensor_hour_counts": sensor_hour_counts,
            "raw_resolution": "1 minute nominal",
            "processed_resolution": "hourly median",
            "quality_warning": "IOC real-time values are not research-quality QC. Sensor datum may change when a fallback sensor is selected; retain sensor_code and use training-split anomalies/standardization instead of mixing raw absolute levels.",
            "raw_rows_accepted": raw_rows,
            "hourly_rows": int(timestamps.size),
            "expected_hours_in_requested_interval": expected_total_hours,
            "coverage_fraction": float(timestamps.size / expected_total_hours),
            "start_utc": datetime.fromtimestamp(int(timestamps[0]), tz=timezone.utc).isoformat() if timestamps.size else None,
            "end_utc": datetime.fromtimestamp(int(timestamps[-1]), tz=timezone.utc).isoformat() if timestamps.size else None,
            "monthly_coverage": month_stats,
        },
    )


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def _point_to_polyline_km(lat: float, lon: float, points: list[list[float]]) -> float:
    if not points:
        return math.inf
    scale_x = 111.32 * math.cos(math.radians(lat))
    scale_y = 110.57
    best = math.inf
    for first, second in zip(points, points[1:]):
        ax, ay = (first[0] - lon) * scale_x, (first[1] - lat) * scale_y
        bx, by = (second[0] - lon) * scale_x, (second[1] - lat) * scale_y
        dx, dy = bx - ax, by - ay
        denom = dx * dx + dy * dy
        fraction = 0.0 if denom == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / denom))
        distance = math.hypot(ax + fraction * dx, ay + fraction * dy)
        best = min(best, distance)
    if len(points) == 1:
        best = _haversine_km(lat, lon, points[0][1], points[0][0])
    return best


def subset_hydrorivers() -> None:
    import shapefile

    source = (
        RAW_DIR
        / "hydrorivers"
        / "asia"
        / "HydroRIVERS_v10_as_shp"
        / "HydroRIVERS_v10_as.shp"
    )
    if not source.exists():
        raise FileNotFoundError(f"HydroRIVERS source not found: {source}")
    output_base = PROCESSED_DIR / "hydrorivers_5stations_aoi"
    reader = shapefile.Reader(str(source), encoding="latin1")
    fields = reader.fields[1:]
    field_names = [field[0] for field in fields]
    writer = shapefile.Writer(str(output_base), shapeType=reader.shapeType, encoding="latin1")
    writer.autoBalance = 1
    for field in fields:
        writer.field(*field)

    selected: list[tuple[Any, Any]] = []
    for item in reader.iterShapeRecords(bbox=AOI_BBOX):
        writer.shape(item.shape)
        writer.record(*item.record)
        selected.append((item.shape, item.record))
    writer.close()
    (output_base.with_suffix(".prj")).write_text(
        'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]]',
        encoding="ascii",
    )

    reach_id: list[int] = []
    next_down: list[int] = []
    hydrobasin_l12_id: list[int] = []
    node_features: list[list[float]] = []
    midpoints: list[list[float]] = []
    polylines: list[list[list[float]]] = []
    feature_names = [
        "length_km",
        "distance_downstream_km",
        "distance_upstream_km",
        "local_catchment_km2",
        "upstream_area_km2",
        "long_term_discharge_m3s",
        "strahler_order",
        "flow_order",
    ]
    for shape, record in selected:
        values = dict(zip(field_names, record))
        points = [[float(x), float(y)] for x, y in shape.points]
        parts = list(shape.parts) + [len(points)]
        longest = max(
            (points[parts[index] : parts[index + 1]] for index in range(len(parts) - 1)),
            key=len,
            default=points,
        )
        midpoint = longest[len(longest) // 2] if longest else [math.nan, math.nan]
        reach_id.append(int(values["HYRIV_ID"]))
        next_down.append(int(values["NEXT_DOWN"]))
        hydrobasin_l12_id.append(int(values["HYBAS_L12"]))
        node_features.append(
            [
                float(values["LENGTH_KM"]),
                float(values["DIST_DN_KM"]),
                float(values["DIST_UP_KM"]),
                float(values["CATCH_SKM"]),
                float(values["UPLAND_SKM"]),
                float(values["DIS_AV_CMS"]),
                float(values["ORD_STRA"]),
                float(values["ORD_FLOW"]),
            ]
        )
        midpoints.append([float(midpoint[0]), float(midpoint[1])])
        polylines.append(longest)

    index_by_id = {value: index for index, value in enumerate(reach_id)}
    edges = [
        (index, index_by_id[downstream])
        for index, downstream in enumerate(next_down)
        if downstream in index_by_id
    ]
    edge_index = (
        np.asarray(edges, dtype=np.int64).T
        if edges
        else np.empty((2, 0), dtype=np.int64)
    )

    nearest_index: list[int] = []
    nearest_distance: list[float] = []
    for station in STATIONS:
        distances = [
            _point_to_polyline_km(
                float(station["latitude"]), float(station["longitude"]), points
            )
            for points in polylines
        ]
        best = int(np.argmin(distances))
        nearest_index.append(best)
        nearest_distance.append(float(distances[best]))

    np.savez_compressed(
        PROCESSED_DIR / "hydrorivers_graph.npz",
        reach_id=np.asarray(reach_id, dtype=np.int64),
        next_down_reach_id=np.asarray(next_down, dtype=np.int64),
        hydrobasin_l12_id=np.asarray(hydrobasin_l12_id, dtype=np.int64),
        edge_index=edge_index,
        node_features=np.asarray(node_features, dtype=np.float32),
        node_feature_names=np.asarray(feature_names, dtype="U40"),
        midpoint_lonlat=np.asarray(midpoints, dtype=np.float64),
        station_id=np.asarray([station["id"] for station in STATIONS], dtype="U8"),
        station_nearest_reach_index=np.asarray(nearest_index, dtype=np.int64),
        station_to_reach_distance_km=np.asarray(nearest_distance, dtype=np.float32),
    )
    _json_dump(
        PROCESSED_DIR / "hydrorivers_metadata.json",
        {
            "bbox_wgs84": AOI_BBOX,
            "reach_count": len(reach_id),
            "directed_internal_edge_count": len(edges),
            "feature_names": feature_names,
            "station_mapping": [
                {
                    "station_id": station["id"],
                    "reach_id": reach_id[index],
                    "distance_km": distance,
                }
                for station, index, distance in zip(STATIONS, nearest_index, nearest_distance)
            ],
            "topology_note": "NEXT_DOWN defines upstream-to-downstream edges, but HydroRIVERS is a drainage tree and may simplify distributary channels in the Mekong Delta.",
        },
    )


def subset_hydrobasins() -> None:
    import shapefile

    source = (
        RAW_DIR
        / "hydrobasins"
        / "asia_level12"
        / "hybas_as_lev12_v1c.shp"
    )
    if not source.exists():
        raise FileNotFoundError(f"HydroBASINS source not found: {source}")

    output_base = PROCESSED_DIR / "hydrobasins_l12_5stations_aoi"
    reader = shapefile.Reader(str(source), encoding="latin1")
    fields = reader.fields[1:]
    writer = shapefile.Writer(str(output_base), shapeType=reader.shapeType, encoding="latin1")
    writer.autoBalance = 1
    for field in fields:
        writer.field(*field)

    selected = list(reader.iterShapeRecords(bbox=AOI_BBOX))
    for item in selected:
        writer.shape(item.shape)
        writer.record(*item.record)
    writer.close()
    (output_base.with_suffix(".prj")).write_text(
        source.with_suffix(".prj").read_text(encoding="ascii", errors="ignore"),
        encoding="ascii",
    )

    records = [item.record.as_dict() for item in selected]
    basin_id = np.asarray([int(record["HYBAS_ID"]) for record in records], dtype=np.int64)
    next_down = np.asarray([int(record["NEXT_DOWN"]) for record in records], dtype=np.int64)
    basin_index = {int(value): index for index, value in enumerate(basin_id)}
    edges = [
        [index, basin_index[int(downstream)]]
        for index, downstream in enumerate(next_down)
        if int(downstream) in basin_index
    ]
    edge_index = (
        np.asarray(edges, dtype=np.int64).T
        if edges
        else np.empty((2, 0), dtype=np.int64)
    )

    feature_names = np.asarray(
        [
            "distance_to_sink_km",
            "distance_to_main_sink_km",
            "subbasin_area_km2",
            "upstream_area_km2",
            "endorheic_flag",
            "coastal_flag",
            "network_order",
        ],
        dtype="U40",
    )
    features = np.asarray(
        [
            [
                record["DIST_SINK"],
                record["DIST_MAIN"],
                record["SUB_AREA"],
                record["UP_AREA"],
                record["ENDO"],
                record["COAST"],
                record["ORDER"],
            ]
            for record in records
        ],
        dtype=np.float32,
    )

    station_basin_index: list[int] = []
    for station in STATIONS:
        index = next(
            (
                candidate
                for candidate, item in enumerate(selected)
                if _geometry_contains(
                    item.shape.__geo_interface__,
                    float(station["longitude"]),
                    float(station["latitude"]),
                )
            ),
            -1,
        )
        station_basin_index.append(index)

    np.savez_compressed(
        PROCESSED_DIR / "hydrobasins_l12_graph.npz",
        basin_id=basin_id,
        next_down_basin_id=next_down,
        pfafstetter_id=np.asarray(
            [int(record["PFAF_ID"]) for record in records], dtype=np.int64
        ),
        edge_index=edge_index,
        node_features=features,
        node_feature_names=feature_names,
        station_id=np.asarray([station["id"] for station in STATIONS], dtype="U8"),
        station_basin_index=np.asarray(station_basin_index, dtype=np.int64),
    )
    _json_dump(
        PROCESSED_DIR / "hydrobasins_l12_metadata.json",
        {
            "bbox_wgs84": AOI_BBOX,
            "subbasin_count": int(basin_id.size),
            "directed_internal_edge_count": int(edge_index.shape[1]),
            "feature_names": feature_names.tolist(),
            "station_mapping": [
                {
                    "station_id": station["id"],
                    "hydrobasin_l12_id": int(basin_id[index]) if index >= 0 else None,
                }
                for station, index in zip(STATIONS, station_basin_index)
            ],
        },
    )


def _point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    inside = False
    previous = ring[-1]
    for current in ring:
        x1, y1 = previous[:2]
        x2, y2 = current[:2]
        if (y1 > lat) != (y2 > lat):
            crossing = (x2 - x1) * (lat - y1) / (y2 - y1) + x1
            if lon < crossing:
                inside = not inside
        previous = current
    return inside


def _geometry_contains(geometry: dict[str, Any], lon: float, lat: float) -> bool:
    geometry_type = geometry.get("type")
    coordinates = geometry.get("coordinates", [])
    polygons = [coordinates] if geometry_type == "Polygon" else coordinates
    if geometry_type not in {"Polygon", "MultiPolygon"}:
        return False
    for polygon in polygons:
        if not polygon or not _point_in_ring(lon, lat, polygon[0]):
            continue
        if any(_point_in_ring(lon, lat, hole) for hole in polygon[1:]):
            continue
        return True
    return False


def _mrc_polygon_value(path: Path, property_name: str, lon: float, lat: float) -> float:
    payload = json.loads(path.read_text(encoding="utf-8"))
    for feature in payload.get("features", []):
        if _geometry_contains(feature.get("geometry") or {}, lon, lat):
            value = feature.get("properties", {}).get(property_name)
            return float(value) if value is not None else math.nan
    return math.nan


def process_dem_and_station_static() -> None:
    import rasterio
    from rasterio.windows import Window, from_bounds

    source = RAW_DIR / "dem" / "Copernicus_DSM_COG_10_N10_00_E105_00_DEM.tif"
    if not source.exists():
        raise FileNotFoundError(f"Copernicus DEM tile not found: {source}")
    rainfall_path = RAW_DIR / "rainfall" / "mrc_rainfall_1985_2020_aoi.geojson"
    runoff_path = RAW_DIR / "rainfall" / "mrc_runoff_1985_2020_aoi.geojson"
    water_occurrence_path = (
        RAW_DIR
        / "surface_water"
        / "occurrence_100E_20Nv1_4_2021.tif"
    )
    if not water_occurrence_path.exists():
        raise FileNotFoundError(
            f"JRC Global Surface Water occurrence tile not found: {water_occurrence_path}"
        )

    elevations: list[float] = []
    slopes: list[float] = []
    annual_rain: list[float] = []
    annual_runoff: list[float] = []
    permanent_water_fraction_500m: list[float] = []
    permanent_water_distance_m: list[float] = []
    effective_water_width_proxy_m: list[float] = []
    with rasterio.open(source) as dataset:
        for station in STATIONS:
            lat, lon = float(station["latitude"]), float(station["longitude"])
            row, col = dataset.index(lon, lat)
            window = Window(max(0, col - 1), max(0, row - 1), 3, 3)
            values = dataset.read(1, window=window, boundless=True, fill_value=np.nan).astype(float)
            elevation = float(values[1, 1])
            pixel_x_m = abs(dataset.transform.a) * 111_320 * math.cos(math.radians(lat))
            pixel_y_m = abs(dataset.transform.e) * 110_570
            dz_dx = (values[1, 2] - values[1, 0]) / (2 * pixel_x_m)
            dz_dy = (values[2, 1] - values[0, 1]) / (2 * pixel_y_m)
            slope = math.degrees(math.atan(math.hypot(dz_dx, dz_dy)))
            elevations.append(elevation)
            slopes.append(slope)
            annual_rain.append(
                _mrc_polygon_value(
                    rainfall_path, "Annual_average_rainfall", lon, lat
                )
            )
            annual_runoff.append(
                _mrc_polygon_value(runoff_path, "Annual_average_runoff", lon, lat)
            )

        west = min(station["longitude"] for station in STATIONS) - 0.03
        east = max(station["longitude"] for station in STATIONS) + 0.03
        south = min(station["latitude"] for station in STATIONS) - 0.03
        north = max(station["latitude"] for station in STATIONS) + 0.03
        clip_window = from_bounds(west, south, east, north, dataset.transform).round_offsets().round_lengths()
        clipped = dataset.read(1, window=clip_window)
        profile = dataset.profile.copy()
        profile.update(
            width=clipped.shape[1],
            height=clipped.shape[0],
            transform=dataset.window_transform(clip_window),
            compress="DEFLATE",
            predictor=3,
            tiled=True,
        )
        with rasterio.open(PROCESSED_DIR / "copernicus_dem_5stations.tif", "w", **profile) as output:
            output.write(clipped, 1)

    with rasterio.open(water_occurrence_path) as dataset:
        for station in STATIONS:
            lat, lon = float(station["latitude"]), float(station["longitude"])
            radius_m = 500.0
            radius_lon = radius_m / (111_320 * math.cos(math.radians(lat)))
            radius_lat = radius_m / 110_570
            local_window = from_bounds(
                lon - radius_lon,
                lat - radius_lat,
                lon + radius_lon,
                lat + radius_lat,
                dataset.transform,
            ).round_offsets().round_lengths()
            local = dataset.read(1, window=local_window).astype(float)
            rows, cols = np.indices(local.shape)
            center_row = (local.shape[0] - 1) / 2
            center_col = (local.shape[1] - 1) / 2
            y_m = (rows - center_row) * abs(dataset.transform.e) * 110_570
            x_m = (
                (cols - center_col)
                * abs(dataset.transform.a)
                * 111_320
                * math.cos(math.radians(lat))
            )
            circle = x_m * x_m + y_m * y_m <= radius_m * radius_m
            valid = circle & (local >= 0) & (local <= 100)
            if np.any(valid):
                fraction = float(np.mean(local[valid] >= 90))
                permanent = valid & (local >= 90)
                nearest = (
                    float(np.min(np.hypot(x_m[permanent], y_m[permanent])))
                    if np.any(permanent)
                    else math.nan
                )
            else:
                fraction = math.nan
                nearest = math.nan
            permanent_water_fraction_500m.append(fraction)
            permanent_water_distance_m.append(nearest)
            effective_water_width_proxy_m.append(
                fraction * math.pi * radius_m / 2 if math.isfinite(fraction) else math.nan
            )

        west = min(station["longitude"] for station in STATIONS) - 0.03
        east = max(station["longitude"] for station in STATIONS) + 0.03
        south = min(station["latitude"] for station in STATIONS) - 0.03
        north = max(station["latitude"] for station in STATIONS) + 0.03
        clip_window = from_bounds(
            west, south, east, north, dataset.transform
        ).round_offsets().round_lengths()
        clipped = dataset.read(1, window=clip_window)
        profile = dataset.profile.copy()
        profile.update(
            width=clipped.shape[1],
            height=clipped.shape[0],
            transform=dataset.window_transform(clip_window),
            compress="DEFLATE",
            tiled=True,
        )
        with rasterio.open(
            PROCESSED_DIR / "jrc_water_occurrence_5stations.tif", "w", **profile
        ) as output:
            output.write(clipped, 1)

    station_ids = np.asarray([station["id"] for station in STATIONS], dtype="U8")
    feature_names = np.asarray(
        [
            "latitude_deg",
            "longitude_deg",
            "copernicus_dem_elevation_m",
            "copernicus_dem_slope_deg",
            "mrc_annual_rainfall_1985_2020",
            "mrc_annual_runoff_1985_2020",
            "jrc_permanent_water_fraction_500m_1984_2021",
            "jrc_distance_to_permanent_water_m_1984_2021",
            "jrc_effective_water_width_proxy_m_500m_1984_2021",
        ],
        dtype="U48",
    )
    features = np.asarray(
        [
            [
                station["latitude"],
                station["longitude"],
                elevations[index],
                slopes[index],
                annual_rain[index],
                annual_runoff[index],
                permanent_water_fraction_500m[index],
                permanent_water_distance_m[index],
                effective_water_width_proxy_m[index],
            ]
            for index, station in enumerate(STATIONS)
        ],
        dtype=np.float32,
    )
    np.savez_compressed(
        PROCESSED_DIR / "station_spatial_features.npz",
        station_id=station_ids,
        feature_names=feature_names,
        features=features,
        valid_mask=np.isfinite(features),
    )
    _json_dump(
        PROCESSED_DIR / "station_spatial_features.json",
        {
            "feature_names": feature_names.tolist(),
            "rows": [
                {
                    "station_id": station["id"],
                    **{
                        name: (None if not math.isfinite(float(value)) else float(value))
                        for name, value in zip(feature_names.tolist(), features[index])
                    },
                }
                for index, station in enumerate(STATIONS)
            ],
            "dem_warning": "Copernicus DEM is a surface model, not river-bed bathymetry; use it for floodplain elevation and relative slope, not channel depth.",
            "surface_water_warning": "JRC water occurrence is a Landsat-derived surface-water frequency proxy. Effective width is permanent-water area inside a 500 m circle divided by an assumed 1,000 m straight-channel length; use it only as a relative proxy, never as surveyed channel width, depth, or cross-section.",
        },
    )


def build_inventory() -> None:
    files: list[dict[str, Any]] = []
    for path in sorted(BUNDLE_DIR.rglob("*")):
        if not path.is_file() or path.name == "inventory.json":
            continue
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        files.append(
            {
                "path": path.relative_to(BUNDLE_DIR).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": digest.hexdigest(),
            }
        )
    _json_dump(
        BUNDLE_DIR / "inventory.json",
        {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "file_count": len(files),
            "files": files,
        },
    )


def validate_processed() -> None:
    required = {
        "hydrorivers_graph.npz": ("edge_index", "node_features", "reach_id"),
        "hydrobasins_l12_graph.npz": ("edge_index", "node_features", "basin_id"),
        "station_spatial_features.npz": ("features", "feature_names", "station_id"),
        "meteorology_power_hourly.npz": (
            "values",
            "parameter_name",
            "timestamp_utc_s",
        ),
        "rain_imerg_daily.npz": ("precipitation_mm_day", "timestamp_utc_s"),
        "rain_merra2_hourly.npz": ("precipitation_mm_hour", "timestamp_utc_s"),
        "tide_vung_tau_hourly.npz": (
            "sea_level_m",
            "timestamp_utc_s",
            "sensor_code",
        ),
    }
    for name, arrays in required.items():
        path = PROCESSED_DIR / name
        if not path.exists():
            raise FileNotFoundError(path)
        with np.load(path, allow_pickle=False) as dataset:
            missing = [array for array in arrays if array not in dataset]
            if missing:
                raise ValueError(f"{name} missing arrays: {missing}")
            for array in arrays:
                if dataset[array].size == 0:
                    raise ValueError(f"{name}:{array} is empty")

    with np.load(PROCESSED_DIR / "rain_imerg_daily.npz", allow_pickle=False) as daily:
        if daily["precipitation_mm_day"].shape[1] != len(STATIONS):
            raise ValueError("IMERG station axis does not match station order")
        if not np.all(np.diff(daily["timestamp_utc_s"]) > 0):
            raise ValueError("IMERG timestamps are not strictly increasing")
    with np.load(PROCESSED_DIR / "rain_merra2_hourly.npz", allow_pickle=False) as hourly:
        if hourly["precipitation_mm_hour"].shape[1] != len(STATIONS):
            raise ValueError("MERRA-2 station axis does not match station order")
        if not np.all(np.diff(hourly["timestamp_utc_s"]) > 0):
            raise ValueError("MERRA-2 timestamps are not strictly increasing")
        finite_hourly = hourly["precipitation_mm_hour"][
            np.isfinite(hourly["precipitation_mm_hour"])
        ]
        if np.any(finite_hourly < 0) or np.max(finite_hourly) > 500:
            raise ValueError("MERRA-2 hourly precipitation failed physical range check")
    with np.load(PROCESSED_DIR / "meteorology_power_hourly.npz", allow_pickle=False) as meteo:
        if meteo["values"].shape[1:] != (len(STATIONS), len(POWER_METEOROLOGY_PARAMETERS)):
            raise ValueError("POWER meteorology axes do not match station/parameter order")
        if not np.all(np.diff(meteo["timestamp_utc_s"]) > 0):
            raise ValueError("POWER meteorology timestamps are not strictly increasing")
        checks = (
            ("air_temperature_c", -90.0, 65.0),
            ("relative_humidity_pct", 0.0, 100.0),
            ("surface_pressure_kpa", 50.0, 120.0),
            ("wind_speed_10m_m_s", 0.0, 100.0),
            ("wind_direction_10m_deg", 0.0, 360.0),
        )
        for name, minimum, maximum in checks:
            finite = meteo[name][np.isfinite(meteo[name])]
            if finite.size == 0 or np.any(finite < minimum) or np.any(finite > maximum):
                raise ValueError(f"POWER meteorology failed physical range check: {name}")
    with np.load(PROCESSED_DIR / "tide_vung_tau_hourly.npz", allow_pickle=False) as tide:
        if not np.all(np.diff(tide["timestamp_utc_s"]) > 0):
            raise ValueError("IOC tide timestamps are not strictly increasing")
        if tide["sea_level_m"].shape != tide["timestamp_utc_s"].shape:
            raise ValueError("IOC tide value and timestamp axes do not match")
        if not set(np.unique(tide["sensor_code"])).issubset(
            {"rad", "prs", "ra2", "ra3", "enc"}
        ):
            raise ValueError("IOC tide contains an unknown sensor code")
    with np.load(PROCESSED_DIR / "hydrorivers_graph.npz", allow_pickle=False) as graph:
        if graph["edge_index"].shape[0] != 2:
            raise ValueError("HydroRIVERS edge_index must have shape [2, E]")
        if np.max(graph["station_to_reach_distance_km"]) > 1.0:
            raise ValueError("A study station is more than 1 km from HydroRIVERS")
    print("processed bundle validation: OK")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "download-rain",
            "download-meteo",
            "download-tide",
            "subset-hydrorivers",
            "subset-hydrobasins",
            "process-static",
            "inventory",
            "validate",
        ),
    )
    parser.add_argument("--start", default=DEFAULT_START)
    parser.add_argument("--end", default=DEFAULT_END)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    _ensure_directories()

    if args.command == "download-rain":
        download_power_rainfall(args.start, args.end, args.force)
    elif args.command == "download-meteo":
        download_power_meteorology(args.start, args.end, args.force)
    elif args.command == "download-tide":
        download_vung_tau_tide(args.start, args.end, args.force)
    elif args.command == "subset-hydrorivers":
        subset_hydrorivers()
    elif args.command == "subset-hydrobasins":
        subset_hydrobasins()
    elif args.command == "process-static":
        process_dem_and_station_static()
    elif args.command == "inventory":
        build_inventory()
    elif args.command == "validate":
        validate_processed()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise
