from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class Station(Base, TimestampMixin):
    __tablename__ = "stations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    river: Mapped[str] = mapped_column(String(128))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    warning_level_1_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    warning_level_2_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    warning_level_3_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    warning_source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    warning_source_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Observation(Base):
    __tablename__ = "observations"
    __table_args__ = (
        UniqueConstraint("station_id", "observed_at", name="uq_observation_station_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    station_id: Mapped[str] = mapped_column(ForeignKey("stations.id"), index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    water_level_m: Mapped[float] = mapped_column(Float)
    quality_status: Mapped[str] = mapped_column(String(32), default="valid")
    source: Mapped[str] = mapped_column(String(128))
    provider_id: Mapped[str | None] = mapped_column(
        ForeignKey("provider_configs.id"), nullable=True
    )
    is_interpolated: Mapped[bool] = mapped_column(Boolean, default=False)
    raw_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    station: Mapped[Station] = relationship()


class DataQualityEvent(Base):
    __tablename__ = "data_quality_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pipeline_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("pipeline_runs.id"), nullable=True, index=True
    )
    provider_id: Mapped[str | None] = mapped_column(
        ForeignKey("provider_configs.id"), nullable=True
    )
    station_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16), default="warning")
    message: Mapped[str] = mapped_column(Text)
    raw_payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class ProviderConfig(Base, TimestampMixin):
    __tablename__ = "provider_configs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    url: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(String(8), default="GET")
    response_format: Mapped[str] = mapped_column(String(16), default="json")
    records_path: Mapped[str] = mapped_column(String(255), default="")
    station_code_field: Mapped[str] = mapped_column(String(128), default="station_code")
    timestamp_field: Mapped[str] = mapped_column(String(128), default="timestamp")
    water_level_field: Mapped[str] = mapped_column(String(128), default="water_level")
    timestamp_format: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_timezone: Mapped[str] = mapped_column(String(64), default="Asia/Ho_Chi_Minh")
    water_level_unit: Mapped[str] = mapped_column(String(8), default="m")
    query_params_json: Mapped[str] = mapped_column(Text, default="{}")
    headers_json: Mapped[str] = mapped_column(Text, default="{}")
    station_mapping_json: Mapped[str] = mapped_column(Text, default="{}")
    fixed_station_id: Mapped[str | None] = mapped_column(
        ForeignKey(
            "stations.id",
            name="fk_provider_configs_fixed_station_id_stations",
        ),
        nullable=True,
    )
    auth_header_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    auth_env_var: Mapped[str | None] = mapped_column(String(128), nullable=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=20)
    verify_tls: Mapped[bool] = mapped_column(Boolean, default=True)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_test_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class SystemSetting(Base, TimestampMixin):
    __tablename__ = "system_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    update_interval_minutes: Mapped[int] = mapped_column(Integer, default=15)
    input_window_hours: Mapped[int] = mapped_column(Integer, default=72)
    forecast_horizon_hours: Mapped[int] = mapped_column(Integer, default=24)
    confidence_level: Mapped[float] = mapped_column(Float, default=0.95)
    safety_margin_m: Mapped[float] = mapped_column(Float, default=0.30)
    short_gap_limit_minutes: Mapped[int] = mapped_column(Integer, default=60)
    minimum_plausible_level_m: Mapped[float] = mapped_column(Float, default=-5.0)
    maximum_plausible_level_m: Mapped[float] = mapped_column(Float, default=15.0)
    risk_weight: Mapped[float] = mapped_column(Float, default=1.0)
    waiting_time_weight: Mapped[float] = mapped_column(Float, default=1.0)


class Vessel(Base, TimestampMixin):
    __tablename__ = "vessels"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    vessel_type: Mapped[str] = mapped_column(String(128))
    capacity_ton: Mapped[float] = mapped_column(Float)
    capacity_teu: Mapped[float | None] = mapped_column(Float, nullable=True)
    draft_m: Mapped[float] = mapped_column(Float)
    speed_kmh: Mapped[float] = mapped_column(Float)
    length_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    width_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    minimum_under_keel_clearance_m: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    configuration_basis: Mapped[str] = mapped_column(
        String(32), default="operator_input", nullable=False
    )
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Route(Base, TimestampMixin):
    __tablename__ = "routes"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(180))
    origin: Mapped[str] = mapped_column(String(128))
    destination: Mapped[str] = mapped_column(String(128))
    distance_km: Mapped[float] = mapped_column(Float)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    waypoints: Mapped[list[RouteWaypoint]] = relationship(
        back_populates="route",
        cascade="all, delete-orphan",
        order_by="RouteWaypoint.sequence",
    )


class RouteWaypoint(Base):
    __tablename__ = "route_waypoints"
    __table_args__ = (
        UniqueConstraint("route_id", "sequence", name="uq_route_waypoint_sequence"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    route_id: Mapped[str] = mapped_column(ForeignKey("routes.id"), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(160))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    cumulative_distance_km: Mapped[float] = mapped_column(Float)
    station_id: Mapped[str | None] = mapped_column(
        ForeignKey("stations.id"), nullable=True
    )
    bottom_elevation_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    minimum_water_level_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    minimum_clearance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    constraint_basis: Mapped[str] = mapped_column(
        String(32), default="unconfigured", nullable=False
    )
    constraint_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    constraint_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    route: Mapped[Route] = relationship(back_populates="waypoints")


class RiverNode(Base):
    __tablename__ = "river_nodes"

    id: Mapped[str] = mapped_column(String(160), primary_key=True)
    feature_id: Mapped[str] = mapped_column(String(128), index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(180))
    river_class: Mapped[str] = mapped_column(String(64))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)


class RiverEdge(Base):
    __tablename__ = "river_edges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    feature_id: Mapped[str] = mapped_column(String(128), index=True)
    source_node_id: Mapped[str] = mapped_column(ForeignKey("river_nodes.id"))
    target_node_id: Mapped[str] = mapped_column(ForeignKey("river_nodes.id"))
    length_m: Mapped[float | None] = mapped_column(Float, nullable=True)


class ModelVersion(Base, TimestampMixin):
    __tablename__ = "model_versions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(180))
    kind: Mapped[str] = mapped_column(String(32))
    version: Mapped[str] = mapped_column(String(64))
    engine: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="registered")
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    artifact_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    manifest_json: Mapped[str] = mapped_column(Text, default="{}")
    dataset_version: Mapped[str | None] = mapped_column(String(160), nullable=True)
    input_window_steps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    forecast_horizon_steps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    time_step_minutes: Mapped[int] = mapped_column(Integer, default=15)


class SimulationConfig(Base, TimestampMixin):
    """Versioned route configuration used by the variable-node GNN pipeline."""

    __tablename__ = "simulation_configs"
    __table_args__ = (
        UniqueConstraint("checksum", name="uq_simulation_config_checksum"),
        Index("ix_simulation_configs_checksum", "checksum"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(180))
    schema_version: Mapped[str] = mapped_column(String(64), default="route-profile-v2")
    seed: Mapped[int] = mapped_column(Integer)
    config_json: Mapped[str] = mapped_column(Text)
    checksum: Mapped[str] = mapped_column(String(64))
    lstm_model_id: Mapped[str | None] = mapped_column(ForeignKey("model_versions.id"), nullable=True)
    gnn_model_id: Mapped[str | None] = mapped_column(ForeignKey("model_versions.id"), nullable=True)
    data_version: Mapped[str] = mapped_column(String(128), default="water-level-only-v1")
    parameter_source: Mapped[str] = mapped_column(String(32), default="assumed")
    status: Mapped[str] = mapped_column(String(32), default="draft")


class RouteProfileUnit(Base):
    __tablename__ = "route_profile_units"
    __table_args__ = (
        UniqueConstraint("simulation_config_id", "unit_id", name="uq_route_profile_unit"),
        Index("ix_route_profile_units_config", "simulation_config_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_config_id: Mapped[str] = mapped_column(ForeignKey("simulation_configs.id", ondelete="CASCADE"))
    unit_id: Mapped[str] = mapped_column(String(64))
    unit_index: Mapped[int] = mapped_column(Integer)
    chainage_m: Mapped[float] = mapped_column(Float)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    depth_m: Mapped[float] = mapped_column(Float)
    bottom_elevation_m: Mapped[float] = mapped_column(Float)
    width_m: Mapped[float] = mapped_column(Float)
    bottom_slope_m_per_km: Mapped[float] = mapped_column(Float)
    flow_direction: Mapped[str] = mapped_column(String(16))
    station_anchor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_station_anchor: Mapped[bool] = mapped_column(Boolean, default=False)
    parameter_source: Mapped[str] = mapped_column(String(32))
    uncertainty_m: Mapped[float] = mapped_column(Float)
    manning_n: Mapped[float] = mapped_column(Float)


class RouteProfileEdge(Base):
    __tablename__ = "route_profile_edges"
    __table_args__ = (
        UniqueConstraint("simulation_config_id", "edge_id", name="uq_route_profile_edge"),
        Index("ix_route_profile_edges_config", "simulation_config_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_config_id: Mapped[str] = mapped_column(ForeignKey("simulation_configs.id", ondelete="CASCADE"))
    edge_id: Mapped[str] = mapped_column(String(64))
    source_unit_id: Mapped[str] = mapped_column(String(64))
    target_unit_id: Mapped[str] = mapped_column(String(64))
    source_index: Mapped[int] = mapped_column(Integer)
    target_index: Mapped[int] = mapped_column(Integer)
    length_m: Mapped[float] = mapped_column(Float)
    direction: Mapped[str] = mapped_column(String(16))
    direction_flag: Mapped[int] = mapped_column(Integer)
    bottom_difference_m: Mapped[float] = mapped_column(Float)
    bottom_slope_m_per_km: Mapped[float] = mapped_column(Float)
    branch_type: Mapped[str] = mapped_column(String(32), default="mainstem")
    parameter_source: Mapped[str] = mapped_column(String(32))


class SimulationRun(Base):
    __tablename__ = "simulation_runs"
    __table_args__ = (Index("ix_simulation_runs_config", "simulation_config_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    simulation_config_id: Mapped[str] = mapped_column(ForeignKey("simulation_configs.id"))
    model_id: Mapped[str | None] = mapped_column(ForeignKey("model_versions.id"), nullable=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    departure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="completed")
    method: Mapped[str] = mapped_column(String(128), default="route_gnn_v2")
    report_json: Mapped[str] = mapped_column(Text, default="{}")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class SimulationRunValue(Base):
    __tablename__ = "simulation_run_values"
    __table_args__ = (
        Index("ix_simulation_run_values_run", "simulation_run_id"),
        Index("ix_simulation_run_values_unit_target", "unit_id", "target_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_run_id: Mapped[str] = mapped_column(ForeignKey("simulation_runs.id", ondelete="CASCADE"))
    unit_id: Mapped[str] = mapped_column(String(64))
    target_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    predicted_level_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    lower_bound_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    upper_bound_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    available_depth_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    safety_margin_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_source: Mapped[str] = mapped_column(String(32), default="synthetic")


class ForecastRun(Base):
    __tablename__ = "forecast_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    model_id: Mapped[str] = mapped_column(ForeignKey("model_versions.id"))
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    data_cutoff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    horizon_hours: Mapped[int] = mapped_column(Integer)
    input_observation_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="running")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    diagnostics_json: Mapped[str] = mapped_column(Text, default="{}")


class ForecastValue(Base):
    __tablename__ = "forecast_values"
    __table_args__ = (
        UniqueConstraint(
            "forecast_run_id", "station_id", "target_at",
            name="uq_forecast_value_target",
        ),
        Index("ix_forecast_value_station_target", "station_id", "target_at"),
        Index(
            "ix_forecast_values_unevaluated_target",
            "target_at",
            postgresql_where=text("evaluated_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    forecast_run_id: Mapped[str] = mapped_column(ForeignKey("forecast_runs.id"), index=True)
    station_id: Mapped[str] = mapped_column(ForeignKey("stations.id"), index=True)
    target_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    predicted_level_m: Mapped[float] = mapped_column(Float)
    lower_bound_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    upper_bound_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_level_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    evaluated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


class SpatialForecast(Base):
    __tablename__ = "spatial_forecasts"
    __table_args__ = (
        UniqueConstraint(
            "forecast_run_id", "node_key", "target_at",
            name="uq_spatial_forecast_target",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    forecast_run_id: Mapped[str] = mapped_column(ForeignKey("forecast_runs.id"), index=True)
    node_key: Mapped[str] = mapped_column(String(160), index=True)
    node_name: Mapped[str] = mapped_column(String(180))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    target_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    estimated_level_m: Mapped[float] = mapped_column(Float)
    confidence_score: Mapped[float] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(64), default="idw_baseline")


class ModelMetric(Base):
    __tablename__ = "model_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[str] = mapped_column(ForeignKey("model_versions.id"), index=True)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    period_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sample_count: Mapped[int] = mapped_column(Integer)
    mae_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    rmse_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    r2: Mapped[float | None] = mapped_column(Float, nullable=True)


class DecisionRun(Base):
    __tablename__ = "decision_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    route_id: Mapped[str] = mapped_column(ForeignKey("routes.id"))
    vessel_id: Mapped[str] = mapped_column(ForeignKey("vessels.id"))
    forecast_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("forecast_runs.id"), nullable=True
    )
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    search_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    search_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    step_minutes: Mapped[int] = mapped_column(Integer)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="running")
    selected_departure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    selected_eta_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    explanation_json: Mapped[str] = mapped_column(Text, default="[]")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class DecisionOption(Base):
    __tablename__ = "decision_options"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    decision_run_id: Mapped[str] = mapped_column(ForeignKey("decision_runs.id"), index=True)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    departure_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    eta_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_minutes: Mapped[int] = mapped_column(Integer)
    feasible: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(32))
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    minimum_safety_margin_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    bottleneck_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    checks_json: Mapped[str] = mapped_column(Text, default="[]")


class PipelineLease(Base):
    __tablename__ = "pipeline_leases"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    acquired_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    trigger: Mapped[str] = mapped_column(String(32))
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="running")
    observations_received: Mapped[int] = mapped_column(Integer, default=0)
    observations_inserted: Mapped[int] = mapped_column(Integer, default=0)
    observations_rejected: Mapped[int] = mapped_column(Integer, default=0)
    forecasts_created: Mapped[int] = mapped_column(Integer, default=0)
    forecasts_evaluated: Mapped[int] = mapped_column(Integer, default=0)
    forecast_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("forecast_runs.id"), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
