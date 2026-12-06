from __future__ import annotations

import csv
import io
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import requests
from requests.exceptions import ProxyError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from .config import config
from .models import (
    DataQualityEvent,
    Observation,
    PipelineRun,
    ProviderConfig,
    Station,
    SystemSetting,
    utc_now,
)


@dataclass
class NormalizedObservation:
    station_id: str
    station_code: str
    observed_at: datetime
    water_level_m: float
    raw: Any


@dataclass
class FetchResult:
    received: int
    valid: list[NormalizedObservation]
    rejected: list[dict[str, Any]]
    latest_observed_at: datetime | None


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", value.strip()).strip("-").lower()
    return (slug or "provider")[:64].rstrip("-")


def _json_loads(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise ValueError("Configured JSON value must be an object")
    return parsed


def _get_path(value: Any, path: str) -> Any:
    current = value
    if not path:
        return current
    for part in path.split("."):
        if isinstance(current, dict):
            current = current[part]
        elif isinstance(current, list) and part.isdigit():
            current = current[int(part)]
        else:
            raise KeyError(path)
    return current


def _parse_timestamp(value: Any, timestamp_format: str | None, source_timezone: str) -> datetime:
    if isinstance(value, (int, float)):
        seconds = float(value)
        if seconds > 10_000_000_000:
            seconds /= 1000
        return datetime.fromtimestamp(seconds, tz=timezone.utc)

    text = str(value).strip()
    if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        seconds = float(text)
        if seconds > 10_000_000_000:
            seconds /= 1000
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    if timestamp_format:
        parsed = datetime.strptime(text, timestamp_format)
    else:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(source_timezone))
    return parsed.astimezone(timezone.utc)


def _to_meters(value: Any, unit: str) -> float:
    level = float(str(value).replace(",", "."))
    if unit == "cm":
        return level / 100
    if unit == "mm":
        return level / 1000
    return level


def _iso_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.isoformat().replace("+00:00", "Z")


def _source_is_fresh(latest_observed_at: datetime | None) -> bool:
    """Whether an upstream feed has supplied a recent, parseable timestamp."""
    if latest_observed_at is None:
        return False
    return latest_observed_at >= utc_now() - timedelta(
        minutes=config.station_stale_after_minutes
    )


def _source_stale_message(latest_observed_at: datetime | None) -> str:
    if latest_observed_at is None:
        return "Upstream response contains no parseable observation timestamp"
    return (
        "Upstream latest observation is stale: "
        f"{_iso_utc(latest_observed_at)} "
        f"(limit: {config.station_stale_after_minutes} minutes)"
    )


def _request(
    provider: ProviderConfig,
    query_start_at: datetime | None = None,
    query_end_at: datetime | None = None,
) -> requests.Response:
    headers = {str(k): str(v) for k, v in _json_loads(provider.headers_json).items()}
    params = _json_loads(provider.query_params_json)
    start_param = params.pop("_incremental_start_param", None)
    end_param = params.pop("_incremental_end_param", None)
    overlap_minutes = int(params.pop("_incremental_overlap_minutes", 0))
    if query_start_at and start_param:
        params[str(start_param)] = _iso_utc(
            query_start_at - timedelta(minutes=max(0, overlap_minutes))
        )
    if query_end_at and end_param:
        params[str(end_param)] = _iso_utc(query_end_at)
    if provider.auth_header_name and provider.auth_env_var:
        token = os.getenv(provider.auth_env_var)
        if not token:
            raise RuntimeError(
                f"Environment variable {provider.auth_env_var!r} is not configured"
            )
        headers[provider.auth_header_name] = token

    kwargs: dict[str, Any] = dict(
        headers=headers,
        timeout=provider.timeout_seconds,
        verify=provider.verify_tls,
    )
    if provider.method.upper() == "POST":
        kwargs["json"] = params
    else:
        kwargs["params"] = params

    try:
        response = requests.request(provider.method.upper(), provider.url, **kwargs)
    except ProxyError:
        # A local development process can inherit a stale system proxy (for
        # example 127.0.0.1:9) even though the upstream water API is reachable
        # directly. Retry only this specific failure without environment proxy
        # settings; valid proxy/network errors still surface normally.
        session = requests.Session()
        session.trust_env = False
        response = session.request(provider.method.upper(), provider.url, **kwargs)
    response.raise_for_status()
    return response


def fetch_provider(
    provider: ProviderConfig,
    stations: list[Station],
    after_by_station: dict[str, datetime] | None = None,
) -> FetchResult:
    query_start_at = min((after_by_station or {}).values(), default=None)
    response = _request(
        provider,
        query_start_at=query_start_at,
        query_end_at=utc_now() + timedelta(minutes=5),
    )
    if provider.response_format == "csv":
        records: Any = list(csv.DictReader(io.StringIO(response.text)))
    else:
        records = _get_path(response.json(), provider.records_path)
    if isinstance(records, dict):
        records = [records]
    if not isinstance(records, list):
        raise ValueError("Provider records_path must resolve to a list or object")

    station_mapping = _json_loads(provider.station_mapping_json)
    station_by_id = {station.id: station for station in stations}
    station_by_code = {station.code: station for station in stations}
    fixed_station = None
    if provider.fixed_station_id:
        fixed_station = station_by_id.get(provider.fixed_station_id)
        if not fixed_station:
            raise ValueError(
                f"Unknown fixed_station_id {provider.fixed_station_id!r}"
            )
    valid: list[NormalizedObservation] = []
    rejected: list[dict[str, Any]] = []
    latest_observed_at: datetime | None = None

    for raw in records:
        if not isinstance(raw, (dict, list)):
            rejected.append({"reason": "record_not_object_or_array", "raw": raw})
            continue
        try:
            if fixed_station:
                station = fixed_station
                upstream_code = station.code
            else:
                upstream_code = str(
                    _get_path(raw, provider.station_code_field)
                ).strip()
                local_key = str(station_mapping.get(upstream_code, upstream_code))
                station = station_by_id.get(local_key) or station_by_code.get(local_key)
                if not station:
                    raise ValueError(f"Unknown station code {upstream_code!r}")
            observed_at = _parse_timestamp(
                _get_path(raw, provider.timestamp_field),
                provider.timestamp_format,
                provider.source_timezone,
            )
            if latest_observed_at is None or observed_at > latest_observed_at:
                latest_observed_at = observed_at
            cutoff = (after_by_station or {}).get(station.id)
            if cutoff:
                if cutoff.tzinfo is None:
                    cutoff = cutoff.replace(tzinfo=timezone.utc)
                else:
                    cutoff = cutoff.astimezone(timezone.utc)
                if observed_at <= cutoff:
                    continue
            level_m = _to_meters(
                _get_path(raw, provider.water_level_field), provider.water_level_unit
            )
            valid.append(
                NormalizedObservation(
                    station_id=station.id,
                    station_code=station.code,
                    observed_at=observed_at,
                    water_level_m=level_m,
                    raw=raw,
                )
            )
        except (KeyError, TypeError, ValueError) as exc:
            rejected.append({"reason": str(exc), "raw": raw})

    return FetchResult(
        received=len(records),
        valid=valid,
        rejected=rejected,
        latest_observed_at=latest_observed_at,
    )


def test_provider(db: Session, provider: ProviderConfig) -> FetchResult:
    stations = list(db.scalars(select(Station).where(Station.active.is_(True))))
    if object_session(provider) is db:
        db.expunge(provider)
    for station in stations:
        if object_session(station) is db:
            db.expunge(station)
    # Release the database connection before making a potentially slow
    # external HTTP request.
    db.rollback()
    try:
        result = fetch_provider(provider, stations)
        stored_provider = db.get(ProviderConfig, provider.id)
        if stored_provider:
            stored_provider.last_test_at = utc_now()
            if _source_is_fresh(result.latest_observed_at):
                stored_provider.last_test_status = "success"
                stored_provider.last_error = None
            else:
                stored_provider.last_test_status = "stale"
                stored_provider.last_error = _source_stale_message(
                    result.latest_observed_at
                )
        db.commit()
        return result
    except Exception as exc:
        stored_provider = db.get(ProviderConfig, provider.id)
        if stored_provider:
            stored_provider.last_test_at = utc_now()
            stored_provider.last_test_status = "failed"
            stored_provider.last_error = str(exc)
        db.commit()
        raise


def _insert_observations_if_new(
    db: Session, values: list[dict[str, Any]], batch_size: int = 500
) -> int:
    """Atomically batch insert observations and return the inserted count."""
    if not values:
        return 0
    dialect = db.get_bind().dialect.name
    inserted = 0
    for offset in range(0, len(values), batch_size):
        batch = values[offset : offset + batch_size]
        if dialect == "postgresql":
            statement = (
                postgresql_insert(Observation)
                .on_conflict_do_nothing(
                    constraint="uq_observation_station_time"
                )
                .returning(Observation.id)
            )
            inserted += len(list(db.scalars(statement, batch)))
            continue
        if dialect == "sqlite":
            statement = (
                sqlite_insert(Observation)
                .on_conflict_do_nothing(
                    index_elements=["station_id", "observed_at"]
                )
                .returning(Observation.id)
            )
            inserted += len(list(db.scalars(statement, batch)))
            continue

        for item in batch:
            existing = db.scalar(
                select(Observation.id).where(
                    Observation.station_id == item["station_id"],
                    Observation.observed_at == item["observed_at"],
                )
            )
            if existing:
                continue
            db.add(Observation(**item))
            db.flush()
            inserted += 1
    return inserted


def _insert_observation_if_new(db: Session, values: dict[str, Any]) -> bool:
    """Backward-compatible single-row wrapper used by manual/unit flows."""
    return _insert_observations_if_new(db, [values]) == 1


def ingest_enabled_providers(
    db: Session, pipeline_run: PipelineRun, *, station_ids: set[str] | None = None
) -> tuple[int, int, int, list[str]]:
    settings = db.get(SystemSetting, 1)
    stations = list(db.scalars(select(Station).where(Station.active.is_(True))))
    provider_query = select(ProviderConfig).where(ProviderConfig.enabled.is_(True))
    if station_ids is not None:
        provider_query = provider_query.where(
            ProviderConfig.fixed_station_id.in_(station_ids) | ProviderConfig.fixed_station_id.is_(None)
        )
    providers = list(db.scalars(provider_query))
    provider_ids = [provider.id for provider in providers]
    latest_by_provider: dict[str, dict[str, datetime]] = {
        provider_id: {} for provider_id in provider_ids
    }
    if provider_ids:
        latest_rows = db.execute(
            select(
                Observation.provider_id,
                Observation.station_id,
                func.max(Observation.observed_at),
            )
            .where(Observation.provider_id.in_(provider_ids))
            .group_by(Observation.provider_id, Observation.station_id)
        )
        for provider_id, station_id, latest_at in latest_rows:
            if provider_id and latest_at:
                latest_by_provider[provider_id][station_id] = latest_at
    minimum_level = settings.minimum_plausible_level_m if settings else None
    maximum_level = settings.maximum_plausible_level_m if settings else None
    for item in [*stations, *providers]:
        if object_session(item) is db:
            db.expunge(item)
    # Do not hold an idle Neon/PgBouncer transaction while contacting an
    # upstream hydrological API.
    db.rollback()
    received = inserted = rejected_count = 0
    provider_errors: list[str] = []

    for provider in providers:
        try:
            result = fetch_provider(
                provider,
                stations,
                after_by_station=latest_by_provider.get(provider.id),
            )
            received += result.received
            source_is_fresh = _source_is_fresh(result.latest_observed_at)
            source_stale_message = _source_stale_message(result.latest_observed_at)
            if not source_is_fresh:
                provider_errors.append(f"{provider.name}: {source_stale_message}")
                db.add(
                    DataQualityEvent(
                        pipeline_run_id=pipeline_run.id,
                        provider_id=provider.id,
                        station_code=(
                            provider.fixed_station_id
                            if provider.fixed_station_id
                            else None
                        ),
                        observed_at=result.latest_observed_at,
                        event_type="source_stale",
                        severity="warning",
                        message=source_stale_message,
                    )
                )
            for item in result.rejected:
                rejected_count += 1
                db.add(
                    DataQualityEvent(
                        pipeline_run_id=pipeline_run.id,
                        provider_id=provider.id,
                        event_type="parse_rejected",
                        message=item["reason"],
                        raw_payload_json=json.dumps(item.get("raw"), ensure_ascii=False, default=str),
                    )
                )

            pending_observations: list[dict[str, Any]] = []
            for item in result.valid:
                if item.observed_at > utc_now() + timedelta(hours=1):
                    rejected_count += 1
                    db.add(
                        DataQualityEvent(
                            pipeline_run_id=pipeline_run.id,
                            provider_id=provider.id,
                            station_code=item.station_code,
                            observed_at=item.observed_at,
                            event_type="future_timestamp",
                            message="Observation timestamp is more than one hour in the future",
                            raw_payload_json=json.dumps(item.raw, ensure_ascii=False, default=str),
                        )
                    )
                    continue
                if minimum_level is not None and maximum_level is not None and not (
                    minimum_level <= item.water_level_m <= maximum_level
                ):
                    rejected_count += 1
                    db.add(
                        DataQualityEvent(
                            pipeline_run_id=pipeline_run.id,
                            provider_id=provider.id,
                            station_code=item.station_code,
                            observed_at=item.observed_at,
                            event_type="out_of_range",
                            message=(
                                f"Water level {item.water_level_m:.3f} m is outside configured plausible range"
                            ),
                            raw_payload_json=json.dumps(item.raw, ensure_ascii=False, default=str),
                        )
                    )
                    continue
                pending_observations.append(
                    {
                        "station_id": item.station_id,
                        "observed_at": item.observed_at,
                        "water_level_m": item.water_level_m,
                        "quality_status": "valid",
                        "source": provider.name,
                        "provider_id": provider.id,
                        "is_interpolated": False,
                        "raw_payload_json": json.dumps(
                            item.raw, ensure_ascii=False, default=str
                        ),
                        "created_at": utc_now(),
                    }
                )
            provider_inserted = _insert_observations_if_new(
                db, pending_observations
            )
            duplicate_count = len(pending_observations) - provider_inserted
            inserted += provider_inserted
            if duplicate_count:
                db.add(
                    DataQualityEvent(
                        pipeline_run_id=pipeline_run.id,
                        provider_id=provider.id,
                        event_type="duplicate_skipped",
                        severity="info",
                        message=(
                            f"Skipped {duplicate_count} observations that already "
                            "exist for the same station and timestamp"
                        ),
                    )
                )
            stored_provider = db.get(ProviderConfig, provider.id)
            if stored_provider:
                stored_provider.last_test_at = utc_now()
                stored_provider.last_test_status = (
                    "success" if source_is_fresh else "stale"
                )
                stored_provider.last_error = (
                    None if source_is_fresh else source_stale_message
                )
            db.commit()
        except Exception as exc:
            db.rollback()
            provider_errors.append(f"{provider.name}: {exc}")
            stored_provider = db.get(ProviderConfig, provider.id)
            if stored_provider:
                stored_provider.last_test_at = utc_now()
                stored_provider.last_test_status = "failed"
                stored_provider.last_error = str(exc)
            db.add(
                DataQualityEvent(
                    pipeline_run_id=pipeline_run.id,
                    provider_id=stored_provider.id if stored_provider else None,
                    event_type="provider_failed",
                    severity="error",
                    message=str(exc),
                )
            )
            db.commit()

    return received, inserted, rejected_count, provider_errors


def insert_manual_observation(db: Session, station_id: str, observed_at: datetime, level_m: float, source: str) -> Observation:
    station = db.get(Station, station_id)
    if not station:
        raise ValueError("Unknown station_id")
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=timezone.utc)
    else:
        observed_at = observed_at.astimezone(timezone.utc)
    settings = db.get(SystemSetting, 1)
    if settings and not (
        settings.minimum_plausible_level_m <= level_m <= settings.maximum_plausible_level_m
    ):
        raise ValueError("Water level is outside the configured plausible range")
    if observed_at > utc_now() + timedelta(hours=1):
        raise ValueError("Observation timestamp is more than one hour in the future")
    observation = Observation(
        station_id=station_id,
        observed_at=observed_at,
        water_level_m=level_m,
        quality_status="valid",
        source=source,
    )
    db.add(observation)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(Observation).where(
                Observation.station_id == station_id,
                Observation.observed_at == observed_at,
            )
        )
        if not existing:
            raise
        existing.water_level_m = level_m
        existing.source = source
        db.commit()
        observation = existing
    db.refresh(observation)
    return observation
