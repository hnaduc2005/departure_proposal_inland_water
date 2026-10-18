from __future__ import annotations

import json
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

import numpy as np
import requests

from .config import BACKEND_DIR, RUNTIME_SUPPLEMENTAL_DIR, config


BASE_SUPPLEMENTAL_DIR = BACKEND_DIR / "data" / "gnn_supplemental" / "processed"
STATE_PATH = RUNTIME_SUPPLEMENTAL_DIR / "refresh_status.json"
POWER_BASE_URL = "https://power.larc.nasa.gov/api/temporal"
IOC_URL = "https://www.ioc-sealevelmonitoring.org/service.php"

# The order is part of the trained artifact contract.
STATIONS = (
    ("tc", 10.80062008, 105.2480164),
    ("cd", 10.70528030, 105.1335068),
    ("vn", 10.57865047, 105.3633728),
    ("mt", 10.27532005, 105.9263229),
    ("ct", 10.05288889, 105.7871389),
)
STATION_IDS = np.asarray([item[0] for item in STATIONS], dtype="U8")
TIDE_SENSOR_PRIORITY = ("rad", "prs", "ra2", "ra3", "enc")
_refresh_lock = threading.Lock()


class SupplementalRefreshError(RuntimeError):
    pass


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    return _utc(value).isoformat().replace("+00:00", "Z") if value else None


def _read_state() -> dict[str, Any]:
    try:
        value = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (FileNotFoundError, OSError, ValueError):
        return {}


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        suffix=".json",
        prefix="supplemental-",
        dir=path.parent,
        delete=False,
    ) as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, sort_keys=True)
        stream.write("\n")
        temporary = Path(stream.name)
    os.replace(temporary, path)


def _atomic_npz(path: Path, **arrays: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w+b",
        suffix=".npz",
        prefix="supplemental-",
        dir=path.parent,
        delete=False,
    ) as stream:
        np.savez_compressed(stream, **arrays)
        temporary = Path(stream.name)
    os.replace(temporary, path)


def _request_json(url: str, params: Any) -> Any:
    response = requests.get(
        url,
        params=params,
        headers={"User-Agent": "NCKH-water-level-runtime/1.0"},
        timeout=(15, config.supplemental_timeout_seconds),
    )
    response.raise_for_status()
    return response.json()


def _power_request(
    station: tuple[str, float, float], product: str, start: str, end: str
) -> tuple[str, str, dict[str, Any]]:
    station_id, latitude, longitude = station
    if product == "hourly":
        endpoint = "hourly/point"
        parameters = "PRECTOTCORR,T2M,RH2M,PS,WS10M,WD10M"
    else:
        endpoint = "daily/point"
        parameters = "IMERG_PRECTOT,IMERG_PRECTOT_COUNT"
    payload = _request_json(
        f"{POWER_BASE_URL}/{endpoint}",
        {
            "parameters": parameters,
            "community": "AG",
            "longitude": longitude,
            "latitude": latitude,
            "start": start,
            "end": end,
            "format": "JSON",
            "time-standard": "UTC",
        },
    )
    return product, station_id, payload


def _matrix_from_power(
    payloads: dict[str, dict[str, Any]],
    parameter: str,
    timestamp_format: str,
) -> tuple[np.ndarray, np.ndarray]:
    series_by_station: dict[str, dict[str, float]] = {}
    all_keys: set[str] = set()
    for station_id in STATION_IDS.tolist():
        try:
            raw = payloads[station_id]["properties"]["parameter"][parameter]
        except (KeyError, TypeError) as exc:
            raise SupplementalRefreshError(
                f"NASA POWER response lacks {parameter} for {station_id}"
            ) from exc
        series = {str(key): float(value) for key, value in raw.items()}
        series_by_station[station_id] = series
        all_keys.update(series)
    keys = sorted(all_keys)
    timestamps = np.asarray(
        [
            int(datetime.strptime(key, timestamp_format).replace(tzinfo=timezone.utc).timestamp())
            for key in keys
        ],
        dtype=np.int64,
    )
    values = np.full((len(keys), len(STATION_IDS)), np.nan, dtype=np.float32)
    for station_index, station_id in enumerate(STATION_IDS.tolist()):
        series = series_by_station[station_id]
        for row_index, key in enumerate(keys):
            value = series.get(key, -999.0)
            if math.isfinite(value) and value != -999.0:
                values[row_index, station_index] = value
    return timestamps, values


def _source_for_merge(filename: str) -> Path:
    live = RUNTIME_SUPPLEMENTAL_DIR / filename
    return live if live.exists() else BASE_SUPPLEMENTAL_DIR / filename


def _merge_matrix(
    base_timestamps: np.ndarray,
    base_values: np.ndarray,
    recent_timestamps: np.ndarray,
    recent_values: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    timestamps = np.union1d(base_timestamps.astype(np.int64), recent_timestamps.astype(np.int64))
    values = np.full((len(timestamps), base_values.shape[1]), np.nan, dtype=np.float32)
    base_index = np.searchsorted(timestamps, base_timestamps)
    values[base_index] = base_values
    recent_index = np.searchsorted(timestamps, recent_timestamps)
    for source_row, target_row in enumerate(recent_index):
        valid = np.isfinite(recent_values[source_row])
        values[target_row, valid] = recent_values[source_row, valid]
    return timestamps, values


def refresh_power(now: datetime) -> dict[str, Any]:
    end = _utc(now).date().strftime("%Y%m%d")
    start = (_utc(now) - timedelta(days=config.supplemental_lookback_days)).date().strftime(
        "%Y%m%d"
    )
    hourly_payloads: dict[str, dict[str, Any]] = {}
    daily_payloads: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=5, thread_name_prefix="nckh-power") as executor:
        futures = [
            executor.submit(_power_request, station, product, start, end)
            for station in STATIONS
            for product in ("hourly", "daily")
        ]
        for future in as_completed(futures):
            product, station_id, payload = future.result()
            (hourly_payloads if product == "hourly" else daily_payloads)[station_id] = payload

    hourly_ts, hourly = _matrix_from_power(
        hourly_payloads, "PRECTOTCORR", "%Y%m%d%H"
    )
    unit = str(
        hourly_payloads[STATIONS[0][0]]
        .get("parameters", {})
        .get("PRECTOTCORR", {})
        .get("units", "")
    ).lower()
    if unit == "mm/day":
        hourly /= 24.0
    elif unit not in {"mm/hour", "mm/hr"}:
        raise SupplementalRefreshError(f"Unsupported NASA POWER PRECTOTCORR unit: {unit!r}")

    meteorology_parameters = (
        "T2M",
        "RH2M",
        "PS",
        "WS10M",
        "WD10M",
    )
    recent_meteorology: dict[str, np.ndarray] = {}
    for parameter in meteorology_parameters:
        parameter_ts, values = _matrix_from_power(
            hourly_payloads, parameter, "%Y%m%d%H"
        )
        if not np.array_equal(parameter_ts, hourly_ts):
            raise SupplementalRefreshError(
                f"NASA POWER hourly timestamps differ for {parameter}"
            )
        recent_meteorology[parameter] = values

    daily_ts, daily = _matrix_from_power(
        daily_payloads, "IMERG_PRECTOT", "%Y%m%d"
    )
    count_ts, counts = _matrix_from_power(
        daily_payloads, "IMERG_PRECTOT_COUNT", "%Y%m%d"
    )
    if not np.array_equal(daily_ts, count_ts):
        raise SupplementalRefreshError("NASA POWER daily rainfall/count timestamps differ")

    with np.load(_source_for_merge("rain_merra2_hourly.npz"), allow_pickle=False) as base:
        source_ids = np.asarray(base["station_id"]).astype(str)
        if source_ids.tolist() != STATION_IDS.tolist():
            raise SupplementalRefreshError("MERRA station order differs from model contract")
        merged_hourly_ts, merged_hourly = _merge_matrix(
            np.asarray(base["timestamp_utc_s"]),
            np.asarray(base["precipitation_mm_hour"], dtype=np.float32),
            hourly_ts,
            hourly,
        )
    _atomic_npz(
        RUNTIME_SUPPLEMENTAL_DIR / "rain_merra2_hourly.npz",
        station_id=STATION_IDS,
        timestamp_utc_s=merged_hourly_ts,
        precipitation_mm_hour=merged_hourly,
        valid_mask=np.isfinite(merged_hourly),
    )

    meteo_fields = {
        "T2M": "air_temperature_c",
        "RH2M": "relative_humidity_pct",
        "PS": "surface_pressure_kpa",
        "WS10M": "wind_speed_10m_m_s",
        "WD10M": "wind_direction_10m_deg",
    }
    merged_meteorology: dict[str, np.ndarray] = {}
    with np.load(
        _source_for_merge("meteorology_power_hourly.npz"), allow_pickle=False
    ) as base:
        source_ids = np.asarray(base["station_id"]).astype(str)
        if source_ids.tolist() != STATION_IDS.tolist():
            raise SupplementalRefreshError(
                "POWER meteorology station order differs from model contract"
            )
        base_meteo_ts = np.asarray(base["timestamp_utc_s"], dtype=np.int64)
        merged_meteo_ts: np.ndarray | None = None
        for parameter, field in meteo_fields.items():
            parameter_ts, merged_values = _merge_matrix(
                base_meteo_ts,
                np.asarray(base[field], dtype=np.float32),
                hourly_ts,
                recent_meteorology[parameter],
            )
            if merged_meteo_ts is not None and not np.array_equal(
                merged_meteo_ts, parameter_ts
            ):
                raise SupplementalRefreshError(
                    "Merged POWER meteorology timestamps differ by parameter"
                )
            merged_meteo_ts = parameter_ts
            merged_meteorology[field] = merged_values
    if merged_meteo_ts is None:
        raise SupplementalRefreshError("POWER meteorology merge produced no timestamps")
    meteo_values = np.stack(
        [merged_meteorology[field] for field in meteo_fields.values()], axis=2
    ).astype(np.float32)
    _atomic_npz(
        RUNTIME_SUPPLEMENTAL_DIR / "meteorology_power_hourly.npz",
        station_id=STATION_IDS,
        timestamp_utc_s=merged_meteo_ts,
        parameter_name=np.asarray(meteorology_parameters, dtype="U16"),
        values=meteo_values,
        **merged_meteorology,
        valid_mask=np.isfinite(meteo_values),
    )

    with np.load(_source_for_merge("rain_imerg_daily.npz"), allow_pickle=False) as base:
        source_ids = np.asarray(base["station_id"]).astype(str)
        if source_ids.tolist() != STATION_IDS.tolist():
            raise SupplementalRefreshError("IMERG station order differs from model contract")
        base_ts = np.asarray(base["timestamp_utc_s"])
        merged_daily_ts, merged_daily = _merge_matrix(
            base_ts,
            np.asarray(base["precipitation_mm_day"], dtype=np.float32),
            daily_ts,
            daily,
        )
        _, merged_counts = _merge_matrix(
            base_ts,
            np.asarray(base["wet_half_hour_retrieval_count"], dtype=np.float32),
            count_ts,
            counts,
        )
    _atomic_npz(
        RUNTIME_SUPPLEMENTAL_DIR / "rain_imerg_daily.npz",
        station_id=STATION_IDS,
        timestamp_utc_s=merged_daily_ts,
        precipitation_mm_day=merged_daily,
        wet_half_hour_retrieval_count=merged_counts,
        valid_mask=np.isfinite(merged_daily),
    )

    hourly_valid = np.flatnonzero(np.any(np.isfinite(merged_hourly), axis=1))
    daily_valid = np.flatnonzero(np.any(np.isfinite(merged_daily), axis=1))
    meteo_valid = np.flatnonzero(np.any(np.isfinite(meteo_values), axis=(1, 2)))
    return {
        "status": "success",
        "requested_start": start,
        "requested_end": end,
        "merra_latest_valid_utc": _iso(
            datetime.fromtimestamp(int(merged_hourly_ts[hourly_valid[-1]]), tz=timezone.utc)
        ) if hourly_valid.size else None,
        "imerg_latest_valid_utc": _iso(
            datetime.fromtimestamp(int(merged_daily_ts[daily_valid[-1]]), tz=timezone.utc)
        ) if daily_valid.size else None,
        "meteorology_latest_valid_utc": _iso(
            datetime.fromtimestamp(int(merged_meteo_ts[meteo_valid[-1]]), tz=timezone.utc)
        ) if meteo_valid.size else None,
        "source_hourly_unit": unit,
        "stored_hourly_unit": "mm/hour",
    }


def _ioc_request(sensor: str, start: datetime, end: datetime) -> tuple[str, list[dict[str, Any]]]:
    payload = _request_json(
        IOC_URL,
        [
            ("query", "data"),
            ("code", "vung"),
            ("timestart", start.strftime("%Y-%m-%dT%H:%M")),
            ("timestop", end.strftime("%Y-%m-%dT%H:%M")),
            ("includesensors[]", sensor),
            ("format", "json"),
        ],
    )
    if not isinstance(payload, list):
        raise SupplementalRefreshError(f"IOC response for {sensor} is not a record array")
    return sensor, payload


def _hourly_tide(
    sensor: str, records: list[dict[str, Any]], start: datetime, end: datetime
) -> tuple[str, dict[int, list[float]]]:
    hourly: dict[int, list[float]] = {}
    for record in records:
        if record.get("sensor") != sensor:
            continue
        try:
            observed = datetime.strptime(
                str(record["stime"]).strip(), "%Y-%m-%d %H:%M:%S"
            ).replace(tzinfo=timezone.utc)
            value = float(record["slevel"])
        except (KeyError, TypeError, ValueError):
            continue
        if start <= observed < end and math.isfinite(value) and -20.0 < value < 20.0:
            hour = int(observed.timestamp()) // 3600 * 3600
            hourly.setdefault(hour, []).append(value)
    return sensor, hourly


def refresh_tide(now: datetime) -> dict[str, Any]:
    end = _utc(now).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(days=config.supplemental_lookback_days)
    candidates: list[tuple[str, dict[int, list[float]]]] = []
    with ThreadPoolExecutor(max_workers=5, thread_name_prefix="nckh-ioc") as executor:
        futures = {
            executor.submit(_ioc_request, sensor, start, end): sensor
            for sensor in TIDE_SENSOR_PRIORITY
        }
        for future in as_completed(futures):
            sensor, records = future.result()
            candidates.append(_hourly_tide(sensor, records, start, end))
    sensor, hourly = max(
        candidates,
        key=lambda item: (len(item[1]), -TIDE_SENSOR_PRIORITY.index(item[0])),
    )
    if not hourly:
        raise SupplementalRefreshError("IOC Vung Tau returned no valid recent sensor data")

    recent_ts = np.asarray(sorted(hourly), dtype=np.int64)
    recent_values = np.asarray(
        [float(np.median(hourly[int(timestamp)])) for timestamp in recent_ts],
        dtype=np.float32,
    )
    recent_counts = np.asarray(
        [len(hourly[int(timestamp)]) for timestamp in recent_ts], dtype=np.int16
    )
    recent_iqr = np.asarray(
        [
            float(
                np.percentile(hourly[int(timestamp)], 75)
                - np.percentile(hourly[int(timestamp)], 25)
            )
            for timestamp in recent_ts
        ],
        dtype=np.float32,
    )
    recent_sensors = np.full(len(recent_ts), sensor, dtype="U3")

    with np.load(_source_for_merge("tide_vung_tau_hourly.npz"), allow_pickle=False) as base:
        base_ts = np.asarray(base["timestamp_utc_s"], dtype=np.int64)
        timestamps = np.union1d(base_ts, recent_ts)
        values = np.full(len(timestamps), np.nan, dtype=np.float32)
        counts = np.zeros(len(timestamps), dtype=np.int16)
        iqr = np.full(len(timestamps), np.nan, dtype=np.float32)
        sensors = np.full(len(timestamps), "", dtype="U3")
        base_index = np.searchsorted(timestamps, base_ts)
        values[base_index] = np.asarray(base["sea_level_m"], dtype=np.float32)
        counts[base_index] = np.asarray(base["source_sample_count"], dtype=np.int16)
        iqr[base_index] = np.asarray(base["within_hour_iqr_m"], dtype=np.float32)
        sensors[base_index] = np.asarray(base["sensor_code"]).astype(str)
    recent_index = np.searchsorted(timestamps, recent_ts)
    values[recent_index] = recent_values
    counts[recent_index] = recent_counts
    iqr[recent_index] = recent_iqr
    sensors[recent_index] = recent_sensors
    _atomic_npz(
        RUNTIME_SUPPLEMENTAL_DIR / "tide_vung_tau_hourly.npz",
        timestamp_utc_s=timestamps,
        sea_level_m=values,
        source_sample_count=counts,
        within_hour_iqr_m=iqr,
        sensor_code=sensors,
        latitude=np.asarray([10.34], dtype=np.float64),
        longitude=np.asarray([107.071], dtype=np.float64),
    )
    return {
        "status": "success",
        "selected_sensor": sensor,
        "recent_available_hours": len(hourly),
        "latest_valid_utc": _iso(
            datetime.fromtimestamp(int(recent_ts[-1]), tz=timezone.utc)
        ),
    }


def maybe_refresh_supplemental(
    now: datetime | None = None, *, force: bool = False
) -> dict[str, Any]:
    """Refresh the runtime overlay without ever modifying the training bundle.

    Failure is recorded and returned to the pipeline. Existing files remain
    available, so a temporary upstream outage does not disable forecasting.
    """

    current = _utc(now or datetime.now(timezone.utc))
    if config.core_data_only or not config.supplemental_refresh_enabled:
        return {"status": "disabled", "enabled": False}
    state = _read_state()
    try:
        last_attempt = datetime.fromisoformat(
            str(state.get("last_attempt_at", "")).replace("Z", "+00:00")
        )
    except ValueError:
        last_attempt = None
    regular_interval = timedelta(
        hours=max(1, config.supplemental_refresh_interval_hours)
    )
    retry_interval = timedelta(minutes=15)
    interval = (
        regular_interval if state.get("status") == "success" else retry_interval
    )
    if not force and last_attempt and current - _utc(last_attempt) < interval:
        return state
    if not _refresh_lock.acquire(blocking=False):
        return {**state, "status": "running"}
    try:
        next_state: dict[str, Any] = {
            **state,
            "enabled": True,
            "status": "running",
            "last_attempt_at": _iso(current),
            "interval_hours": config.supplemental_refresh_interval_hours,
            "lookback_days": config.supplemental_lookback_days,
            "sources": {},
        }
        _atomic_json(STATE_PATH, next_state)
        errors: list[str] = []
        for source, refresh in (("nasa_power", refresh_power), ("ioc_vung_tau", refresh_tide)):
            try:
                next_state["sources"][source] = refresh(current)
            except Exception as exc:  # Upstream services must not stop forecasts.
                message = f"{type(exc).__name__}: {exc}"
                next_state["sources"][source] = {"status": "error", "error": message}
                errors.append(f"{source}: {message}")
            _atomic_json(STATE_PATH, next_state)
        next_state["status"] = "success" if not errors else "partial"
        next_state["last_error"] = "; ".join(errors) or None
        next_state["last_completed_at"] = _iso(datetime.now(timezone.utc))
        if not errors:
            next_state["last_success_at"] = _iso(current)
        _atomic_json(STATE_PATH, next_state)
        return next_state
    finally:
        _refresh_lock.release()


def supplemental_status() -> dict[str, Any]:
    if config.core_data_only or not config.supplemental_refresh_enabled:
        return {"status": "disabled", "enabled": False, "archives_preserved": True}
    state = _read_state()
    state.setdefault("enabled", config.supplemental_refresh_enabled)
    state.setdefault("status", "not_started")
    return state
