from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class StationOut(ORMModel):
    id: str
    code: str
    name: str
    river: str
    latitude: float
    longitude: float
    warning_level_1_m: float | None = None
    warning_level_2_m: float | None = None
    warning_level_3_m: float | None = None
    warning_source_url: str | None = None
    warning_source_note: str | None = None
    active: bool
    current_level_m: float | None = None
    previous_level_m: float | None = None
    observed_at: datetime | None = None
    trend: Literal["rising", "falling", "stable", "unknown"] = "unknown"
    status: Literal["normal", "warning", "high_risk", "unknown"] = "unknown"


class ObservationCreate(BaseModel):
    station_id: str = Field(min_length=1, max_length=32)
    observed_at: datetime
    water_level_m: float
    source: str = Field(default="manual", min_length=1, max_length=128)

    @field_validator("observed_at")
    @classmethod
    def require_observation_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("observed_at must include a timezone offset")
        return value


class ObservationOut(ORMModel):
    id: int
    station_id: str
    observed_at: datetime
    water_level_m: float
    quality_status: str
    source: str
    is_interpolated: bool


class ProviderConfigBase(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    enabled: bool = False
    url: str = Field(min_length=1)
    method: Literal["GET", "POST"] = "GET"
    response_format: Literal["json", "csv"] = "json"
    records_path: str = Field(default="", max_length=255)
    station_code_field: str = Field(default="station_code", min_length=1, max_length=128)
    timestamp_field: str = Field(default="timestamp", min_length=1, max_length=128)
    water_level_field: str = Field(default="water_level", min_length=1, max_length=128)
    timestamp_format: str | None = Field(default=None, max_length=128)
    source_timezone: str = Field(default="Asia/Ho_Chi_Minh", min_length=1, max_length=64)
    water_level_unit: Literal["m", "cm", "mm"] = "m"
    query_params: dict[str, Any] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    station_mapping: dict[str, str] = Field(default_factory=dict)
    fixed_station_id: str | None = Field(default=None, max_length=32)
    auth_header_name: str | None = Field(default=None, max_length=128)
    auth_env_var: str | None = Field(default=None, max_length=128)
    timeout_seconds: int = Field(default=20, ge=1, le=120)
    verify_tls: bool = True

    @model_validator(mode="after")
    def validate_auth_pair(self):
        if bool(self.auth_header_name) != bool(self.auth_env_var):
            raise ValueError("auth_header_name and auth_env_var must be configured together")
        return self


class ProviderConfigCreate(ProviderConfigBase):
    id: str | None = Field(default=None, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")


class ProviderConfigUpdate(ProviderConfigBase):
    pass


class ProviderConfigOut(ProviderConfigBase, ORMModel):
    id: str
    last_test_at: datetime | None = None
    last_test_status: str | None = None
    last_error: str | None = None
    secret_configured: bool = False


class ProviderTestResult(BaseModel):
    success: bool
    received_records: int
    valid_records: int
    latest_observed_at: datetime | None = None
    source_fresh: bool | None = None
    sample: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


class SystemSettingsUpdate(BaseModel):
    update_interval_minutes: int = Field(ge=5, le=1440)
    input_window_hours: int = Field(ge=1, le=720)
    forecast_horizon_hours: int = Field(ge=1, le=168)
    confidence_level: float = Field(gt=0.5, lt=1.0)
    safety_margin_m: float = Field(ge=0, le=5)
    short_gap_limit_minutes: int = Field(ge=0, le=1440)
    minimum_plausible_level_m: float = Field(ge=-100, le=100)
    maximum_plausible_level_m: float = Field(ge=-100, le=100)
    risk_weight: float = Field(ge=0, le=100)
    waiting_time_weight: float = Field(ge=0, le=100)

    @model_validator(mode="after")
    def validate_range(self):
        if self.minimum_plausible_level_m >= self.maximum_plausible_level_m:
            raise ValueError("minimum_plausible_level_m must be lower than maximum_plausible_level_m")
        return self


class SystemSettingsOut(SystemSettingsUpdate, ORMModel):
    id: int
    updated_at: datetime


class VesselBase(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    vessel_type: str = Field(min_length=1, max_length=128)
    capacity_ton: float = Field(gt=0)
    capacity_teu: float | None = Field(default=None, ge=0)
    draft_m: float = Field(gt=0, le=20)
    speed_kmh: float = Field(gt=0, le=100)
    length_m: float | None = Field(default=None, gt=0)
    width_m: float | None = Field(default=None, gt=0)
    minimum_under_keel_clearance_m: float | None = Field(default=None, ge=0, le=5)
    configuration_basis: Literal["operator_input", "published_reference"] = "operator_input"
    source_url: str | None = None
    source_note: str | None = None
    active: bool = True


class VesselCreate(VesselBase):
    id: str | None = Field(default=None, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")


class VesselUpdate(VesselBase):
    pass


class VesselOut(VesselBase, ORMModel):
    id: str
    created_at: datetime
    updated_at: datetime


class RouteWaypointOut(ORMModel):
    id: int
    sequence: int
    name: str
    latitude: float
    longitude: float
    cumulative_distance_km: float
    station_id: str | None = Field(default=None, max_length=32)
    bottom_elevation_m: float | None = None
    minimum_water_level_m: float | None = None
    minimum_clearance_m: float | None = None
    constraint_basis: Literal[
        "unconfigured",
        "operator_input",
        "research_proxy",
        "official_operational_notice",
        "surveyed_bathymetry",
    ] = "unconfigured"
    constraint_source: str | None = None
    constraint_note: str | None = None


class RouteWaypointInput(BaseModel):
    sequence: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=160)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    cumulative_distance_km: float = Field(ge=0)
    station_id: str | None = None
    bottom_elevation_m: float | None = None
    minimum_water_level_m: float | None = None
    minimum_clearance_m: float | None = Field(default=None, ge=0, le=10)
    constraint_basis: Literal[
        "unconfigured",
        "operator_input",
        "research_proxy",
        "official_operational_notice",
        "surveyed_bathymetry",
    ] = "unconfigured"
    constraint_source: str | None = None
    constraint_note: str | None = None

    @model_validator(mode="after")
    def normalize_constraint_provenance(self):
        has_constraint = (
            self.bottom_elevation_m is not None
            or self.minimum_water_level_m is not None
        )
        if has_constraint and self.constraint_basis == "unconfigured":
            self.constraint_basis = "operator_input"
        if not has_constraint:
            self.constraint_basis = "unconfigured"
            self.constraint_source = None
            self.constraint_note = None
        return self


class RouteCreate(BaseModel):
    id: str | None = Field(default=None, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=180)
    origin: str = Field(min_length=1, max_length=128)
    destination: str = Field(min_length=1, max_length=128)
    distance_km: float = Field(gt=0)
    active: bool = True
    waypoints: list[RouteWaypointInput] = Field(min_length=2)

    @field_validator("waypoints")
    @classmethod
    def validate_waypoints(cls, value: list[RouteWaypointInput]):
        sequences = [item.sequence for item in value]
        if len(sequences) != len(set(sequences)):
            raise ValueError("Waypoint sequence values must be unique")
        distances = [item.cumulative_distance_km for item in sorted(value, key=lambda item: item.sequence)]
        if distances != sorted(distances):
            raise ValueError("Waypoint cumulative distances must be non-decreasing")
        return value


class RouteUpdate(RouteCreate):
    id: str | None = None


class RouteOut(ORMModel):
    id: str
    name: str
    origin: str
    destination: str
    distance_km: float
    active: bool
    waypoints: list[RouteWaypointOut] = Field(default_factory=list)


class ModelOut(ORMModel):
    forecast_scope: str = "monitoring"
    activation_allowed: bool = True
    activation_blocked_reason: str | None = None
    simulation_compatible: bool = False
    id: str
    name: str
    kind: str
    version: str
    engine: str
    status: str
    active: bool
    dataset_version: str | None = None
    input_window_steps: int | None = None
    forecast_horizon_steps: int | None = None
    time_step_minutes: int
    created_at: datetime
    latest_metric: dict[str, Any] | None = None
    benchmark_metric: dict[str, Any] | None = None
    artifact_validated: bool = False


class ForecastValueOut(ORMModel):
    station_id: str
    target_at: datetime
    predicted_level_m: float
    lower_bound_m: float | None = None
    upper_bound_m: float | None = None
    actual_level_m: float | None = None
    error_m: float | None = None


class ForecastRunOut(ORMModel):
    mode: str = "LIVE"
    computed_at: str | None = None
    id: str
    model_id: str
    generated_at: datetime
    data_cutoff_at: datetime | None = None
    horizon_hours: int
    input_observation_count: int
    status: str
    error_message: str | None = None
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    values: list[ForecastValueOut] = Field(default_factory=list)
    model_name: str | None = None
    model_version: str | None = None
    engine: str | None = None
    forecast_start_at: datetime | None = None
    forecast_end_at: datetime | None = None
    available: bool = False
    unavailable_reason: str | None = None


class MetricOut(ORMModel):
    model_id: str
    calculated_at: datetime
    period_start_at: datetime | None = None
    period_end_at: datetime | None = None
    sample_count: int
    mae_m: float | None = None
    rmse_m: float | None = None
    r2: float | None = None


class JourneyVesselParameters(BaseModel):
    """Operator inputs for one journey scenario; never update the saved vessel."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    lengthM: float = Field(gt=0)
    widthM: float = Field(gt=0)
    draftM: float = Field(gt=0, le=20)
    speedKmh: float = Field(gt=0, le=100)
    airDraftM: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_dimensions(self):
        if self.widthM > self.lengthM:
            raise ValueError("Chiều rộng tàu không được lớn hơn chiều dài.")
        return self


class DecisionRequest(BaseModel):
    route_id: str = Field(min_length=1, max_length=64)
    vessel_id: str = Field(min_length=1, max_length=64)
    search_start_at: datetime
    search_end_at: datetime
    step_minutes: int = Field(default=30, ge=5, le=240)
    deadline_at: datetime | None = None
    forecast_run_id: str | None = Field(default=None, max_length=96)
    required_ukc_m: float | None = Field(default=None, ge=0.05, le=2)

    @field_validator("search_start_at", "search_end_at", "deadline_at")
    @classmethod
    def require_decision_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("decision timestamps must include a timezone offset")
        return value

    @model_validator(mode="after")
    def validate_window(self):
        if self.search_end_at <= self.search_start_at:
            raise ValueError("search_end_at must be after search_start_at")
        if (self.search_end_at - self.search_start_at).total_seconds() > 48 * 3600:
            raise ValueError("Cửa sổ tìm kiếm không được vượt quá 48 giờ")
        if self.deadline_at and self.deadline_at <= self.search_start_at:
            raise ValueError("deadline_at must be after search_start_at")
        return self


class SimulationDecisionRequest(DecisionRequest):
    route_id: Literal["r1"] = "r1"
    fill_bed_gaps: bool = True
    check_bridges: bool = False
    speed_step_kmh: float = Field(default=2.0, ge=0.5, le=5)
    context_version: str | None = Field(default=None, max_length=64)
    vessel_parameters: JourneyVesselParameters | None = None


class JourneyCheckOut(BaseModel):
    waypoint: str
    arrival_at: datetime
    predicted_level_m: float | None = None
    required_level_m: float | None = None
    safety_margin_m: float | None = None
    constraint_basis: str | None = None
    constraint_source: str | None = None
    status: str
    reason: str | None = None
    lower_bound_m: float | None = None
    upper_bound_m: float | None = None
    ukc_m: float | None = None
    squat_m: float | None = None
    required_ukc_m: float | None = None
    assessment_level_m: float | None = None
    assessment_bed_elevation_m: float | None = None
    context_version: str | None = None
    bridge_check: dict[str, Any] | None = None


class DecisionOptionOut(BaseModel):
    rank: int | None = None
    departure_at: datetime
    eta_at: datetime
    duration_minutes: int
    feasible: bool
    status: str
    score: float | None = None
    minimum_safety_margin_m: float | None = None
    bottleneck_name: str | None = None
    rejection_reason: str | None = None
    checks: list[JourneyCheckOut] = Field(default_factory=list)


class DecisionRunOut(BaseModel):
    id: str
    route_id: str
    vessel_id: str
    forecast_run_id: str | None = None
    requested_at: datetime
    status: str
    selected_departure_at: datetime | None = None
    selected_eta_at: datetime | None = None
    comparison_departure_at: datetime | None = None
    explanations: list[str] = Field(default_factory=list)
    options: list[DecisionOptionOut] = Field(default_factory=list)
    error_message: str | None = None
    forecast: ForecastRunOut | None = None


class PipelineRunOut(ORMModel):
    id: str
    trigger: str
    scheduled_for: datetime | None = None
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    observations_received: int
    observations_inserted: int
    observations_rejected: int
    forecasts_created: int
    forecasts_evaluated: int
    forecast_run_id: str | None = None
    error_message: str | None = None


class PipelineStatusOut(BaseModel):
    scheduler_enabled: bool
    scheduler_running: bool
    interval_minutes: int
    next_run_at: datetime | None = None
    last_run: PipelineRunOut | None = None


class DashboardOut(BaseModel):
    simulation_forecast_run: ForecastRunOut | None = None
    generated_at: datetime
    data_mode: str
    stations: list[StationOut]
    observation_series: list[dict[str, Any]]
    latest_forecast_run: ForecastRunOut | None = None
    latest_decision: DecisionRunOut | None = None
    pipeline_status: PipelineStatusOut
    network: dict[str, int]
