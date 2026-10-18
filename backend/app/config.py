from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent

# Local secrets are optional and never override variables injected by the
# operating system or deployment platform.
load_dotenv(PROJECT_DIR / ".env", override=False)
load_dotenv(BACKEND_DIR / ".env", override=False)

DATA_DIR = Path(os.getenv("NCKH_DATA_DIR", BACKEND_DIR / "data")).resolve()
MODEL_DIR = DATA_DIR / "models"
RUNTIME_SUPPLEMENTAL_DIR = DATA_DIR / "runtime_supplemental"
DEFAULT_DATABASE_PATH = DATA_DIR / "nckh.sqlite3"


def normalize_database_url(value: str) -> str:
    """Return an SQLAlchemy URL using the modern psycopg 3 dialect."""
    value = value.strip()
    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value.removeprefix("postgres://")
    if value.startswith("postgresql://"):
        return "postgresql+psycopg://" + value.removeprefix("postgresql://")
    return value


_raw_database_url = (
    os.getenv("NCKH_DATABASE_URL")
    or os.getenv("DATABASE_URL")
    or f"sqlite:///{DEFAULT_DATABASE_PATH.as_posix()}"
)
_database_url = normalize_database_url(_raw_database_url)
_schema_database_url = normalize_database_url(
    os.getenv("NCKH_DIRECT_DATABASE_URL")
    or os.getenv("DIRECT_DATABASE_URL")
    or _raw_database_url
)
_is_postgresql = _database_url.startswith("postgresql+")


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class AppConfig:
    # Archived supplemental bundles are retained for research, not live inputs.
    core_data_only: bool = _as_bool(os.getenv("NCKH_CORE_DATA_ONLY"), True)
    app_name: str = "NCKH Inland Waterway Decision Support API"
    api_prefix: str = "/api"
    database_url: str = _database_url
    schema_database_url: str = _schema_database_url
    auto_create_schema: bool = _as_bool(
        os.getenv("NCKH_AUTO_CREATE_SCHEMA"), not _is_postgresql
    )
    database_pool_size: int = int(os.getenv("NCKH_DATABASE_POOL_SIZE", "5"))
    database_max_overflow: int = int(
        os.getenv("NCKH_DATABASE_MAX_OVERFLOW", "10")
    )
    database_pool_recycle_seconds: int = int(
        os.getenv("NCKH_DATABASE_POOL_RECYCLE_SECONDS", "300")
    )
    database_connect_timeout_seconds: int = int(
        os.getenv("NCKH_DATABASE_CONNECT_TIMEOUT_SECONDS", "10")
    )
    timezone: str = os.getenv("NCKH_TIMEZONE", "Asia/Ho_Chi_Minh")
    cors_origins: tuple[str, ...] = tuple(
        origin.strip()
        for origin in os.getenv(
            "NCKH_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if origin.strip()
    )
    scheduler_enabled: bool = _as_bool(
        os.getenv("NCKH_SCHEDULER_ENABLED"), True
    )
    supplemental_refresh_enabled: bool = _as_bool(
        os.getenv("NCKH_SUPPLEMENTAL_REFRESH_ENABLED"), False
    )
    supplemental_refresh_interval_hours: int = int(
        os.getenv("NCKH_SUPPLEMENTAL_REFRESH_INTERVAL_HOURS", "6")
    )
    supplemental_lookback_days: int = int(
        os.getenv("NCKH_SUPPLEMENTAL_LOOKBACK_DAYS", "10")
    )
    supplemental_timeout_seconds: int = int(
        os.getenv("NCKH_SUPPLEMENTAL_TIMEOUT_SECONDS", "90")
    )
    station_stale_after_minutes: int = int(
        os.getenv("NCKH_STATION_STALE_AFTER_MINUTES", "360")
    )
    pipeline_stale_after_minutes: int = int(
        os.getenv("NCKH_PIPELINE_STALE_AFTER_MINUTES", "45")
    )
    bootstrap_network: bool = _as_bool(
        os.getenv("NCKH_BOOTSTRAP_NETWORK"), True
    )
    network_csv_path: Path = Path(
        os.getenv(
            "NCKH_NETWORK_CSV",
            PROJECT_DIR / "public" / "map" / "toa_do_mang_song_cang_tram_nghien_cuu.csv",
        )
    ).resolve()


config = AppConfig()
