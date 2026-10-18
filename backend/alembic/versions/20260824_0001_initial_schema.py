"""Initial PostgreSQL-compatible application schema.

Revision ID: 20260824_0001
Revises: None
Create Date: 2026-08-24
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260824_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "stations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("river", sa.String(128), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("warning_level_1_m", sa.Float(), nullable=True),
        sa.Column("warning_level_2_m", sa.Float(), nullable=True),
        sa.Column("warning_level_3_m", sa.Float(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_stations_code", "stations", ["code"], unique=True)

    op.create_table(
        "provider_configs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("response_format", sa.String(16), nullable=False),
        sa.Column("records_path", sa.String(255), nullable=False),
        sa.Column("station_code_field", sa.String(128), nullable=False),
        sa.Column("timestamp_field", sa.String(128), nullable=False),
        sa.Column("water_level_field", sa.String(128), nullable=False),
        sa.Column("timestamp_format", sa.String(128), nullable=True),
        sa.Column("source_timezone", sa.String(64), nullable=False),
        sa.Column("water_level_unit", sa.String(8), nullable=False),
        sa.Column("query_params_json", sa.Text(), nullable=False),
        sa.Column("headers_json", sa.Text(), nullable=False),
        sa.Column("station_mapping_json", sa.Text(), nullable=False),
        sa.Column("auth_header_name", sa.String(128), nullable=True),
        sa.Column("auth_env_var", sa.String(128), nullable=True),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("verify_tls", sa.Boolean(), nullable=False),
        sa.Column("last_test_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_status", sa.String(32), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        *_timestamps(),
    )

    op.create_table(
        "system_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("update_interval_minutes", sa.Integer(), nullable=False),
        sa.Column("input_window_hours", sa.Integer(), nullable=False),
        sa.Column("forecast_horizon_hours", sa.Integer(), nullable=False),
        sa.Column("confidence_level", sa.Float(), nullable=False),
        sa.Column("safety_margin_m", sa.Float(), nullable=False),
        sa.Column("short_gap_limit_minutes", sa.Integer(), nullable=False),
        sa.Column("minimum_plausible_level_m", sa.Float(), nullable=False),
        sa.Column("maximum_plausible_level_m", sa.Float(), nullable=False),
        sa.Column("risk_weight", sa.Float(), nullable=False),
        sa.Column("waiting_time_weight", sa.Float(), nullable=False),
        *_timestamps(),
    )

    op.create_table(
        "vessels",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("vessel_type", sa.String(128), nullable=False),
        sa.Column("capacity_ton", sa.Float(), nullable=False),
        sa.Column("capacity_teu", sa.Float(), nullable=True),
        sa.Column("draft_m", sa.Float(), nullable=False),
        sa.Column("speed_kmh", sa.Float(), nullable=False),
        sa.Column("length_m", sa.Float(), nullable=True),
        sa.Column("width_m", sa.Float(), nullable=True),
        sa.Column("minimum_under_keel_clearance_m", sa.Float(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        *_timestamps(),
    )

    op.create_table(
        "routes",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(180), nullable=False),
        sa.Column("origin", sa.String(128), nullable=False),
        sa.Column("destination", sa.String(128), nullable=False),
        sa.Column("distance_km", sa.Float(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        *_timestamps(),
    )

    op.create_table(
        "river_nodes",
        sa.Column("id", sa.String(160), primary_key=True),
        sa.Column("feature_id", sa.String(128), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(180), nullable=False),
        sa.Column("river_class", sa.String(64), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
    )
    op.create_index("ix_river_nodes_feature_id", "river_nodes", ["feature_id"])

    op.create_table(
        "model_versions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(180), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("engine", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("artifact_path", sa.Text(), nullable=True),
        sa.Column("manifest_json", sa.Text(), nullable=False),
        sa.Column("dataset_version", sa.String(160), nullable=True),
        sa.Column("input_window_steps", sa.Integer(), nullable=True),
        sa.Column("forecast_horizon_steps", sa.Integer(), nullable=True),
        sa.Column("time_step_minutes", sa.Integer(), nullable=False),
        *_timestamps(),
    )

    op.create_table(
        "route_waypoints",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("route_id", sa.String(64), sa.ForeignKey("routes.id"), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("cumulative_distance_km", sa.Float(), nullable=False),
        sa.Column("station_id", sa.String(32), sa.ForeignKey("stations.id"), nullable=True),
        sa.Column("bottom_elevation_m", sa.Float(), nullable=True),
        sa.Column("minimum_water_level_m", sa.Float(), nullable=True),
        sa.Column("minimum_clearance_m", sa.Float(), nullable=True),
        sa.UniqueConstraint("route_id", "sequence", name="uq_route_waypoint_sequence"),
    )
    op.create_index("ix_route_waypoints_route_id", "route_waypoints", ["route_id"])

    op.create_table(
        "forecast_runs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("model_id", sa.String(64), sa.ForeignKey("model_versions.id"), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data_cutoff_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("horizon_hours", sa.Integer(), nullable=False),
        sa.Column("input_observation_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("ix_forecast_runs_generated_at", "forecast_runs", ["generated_at"])

    op.create_table(
        "pipeline_runs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("trigger", sa.String(32), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("observations_received", sa.Integer(), nullable=False),
        sa.Column("observations_inserted", sa.Integer(), nullable=False),
        sa.Column("observations_rejected", sa.Integer(), nullable=False),
        sa.Column("forecasts_created", sa.Integer(), nullable=False),
        sa.Column("forecasts_evaluated", sa.Integer(), nullable=False),
        sa.Column("forecast_run_id", sa.String(64), sa.ForeignKey("forecast_runs.id"), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("ix_pipeline_runs_scheduled_for", "pipeline_runs", ["scheduled_for"])

    op.create_table(
        "pipeline_leases",
        sa.Column("name", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.String(64), nullable=True),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_pipeline_leases_expires_at", "pipeline_leases", ["expires_at"])

    op.create_table(
        "observations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("station_id", sa.String(32), sa.ForeignKey("stations.id"), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("water_level_m", sa.Float(), nullable=False),
        sa.Column("quality_status", sa.String(32), nullable=False),
        sa.Column("source", sa.String(128), nullable=False),
        sa.Column("provider_id", sa.String(64), sa.ForeignKey("provider_configs.id"), nullable=True),
        sa.Column("is_interpolated", sa.Boolean(), nullable=False),
        sa.Column("raw_payload_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("station_id", "observed_at", name="uq_observation_station_time"),
    )
    op.create_index("ix_observations_station_id", "observations", ["station_id"])
    op.create_index("ix_observations_observed_at", "observations", ["observed_at"])

    op.create_table(
        "data_quality_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("pipeline_run_id", sa.String(64), sa.ForeignKey("pipeline_runs.id"), nullable=True),
        sa.Column("provider_id", sa.String(64), sa.ForeignKey("provider_configs.id"), nullable=True),
        sa.Column("station_code", sa.String(64), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("raw_payload_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_data_quality_events_pipeline_run_id", "data_quality_events", ["pipeline_run_id"])

    op.create_table(
        "river_edges",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("feature_id", sa.String(128), nullable=False),
        sa.Column("source_node_id", sa.String(160), sa.ForeignKey("river_nodes.id"), nullable=False),
        sa.Column("target_node_id", sa.String(160), sa.ForeignKey("river_nodes.id"), nullable=False),
        sa.Column("length_m", sa.Float(), nullable=True),
    )
    op.create_index("ix_river_edges_feature_id", "river_edges", ["feature_id"])

    op.create_table(
        "forecast_values",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("forecast_run_id", sa.String(64), sa.ForeignKey("forecast_runs.id"), nullable=False),
        sa.Column("station_id", sa.String(32), sa.ForeignKey("stations.id"), nullable=False),
        sa.Column("target_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("predicted_level_m", sa.Float(), nullable=False),
        sa.Column("lower_bound_m", sa.Float(), nullable=True),
        sa.Column("upper_bound_m", sa.Float(), nullable=True),
        sa.Column("actual_level_m", sa.Float(), nullable=True),
        sa.Column("error_m", sa.Float(), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("forecast_run_id", "station_id", "target_at", name="uq_forecast_value_target"),
    )
    op.create_index("ix_forecast_values_forecast_run_id", "forecast_values", ["forecast_run_id"])
    op.create_index("ix_forecast_values_station_id", "forecast_values", ["station_id"])
    op.create_index("ix_forecast_values_target_at", "forecast_values", ["target_at"])
    op.create_index("ix_forecast_values_evaluated_at", "forecast_values", ["evaluated_at"])
    op.create_index("ix_forecast_value_station_target", "forecast_values", ["station_id", "target_at"])
    op.create_index(
        "ix_forecast_values_unevaluated_target",
        "forecast_values",
        ["target_at"],
        postgresql_where=sa.text("evaluated_at IS NULL"),
    )

    op.create_table(
        "spatial_forecasts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("forecast_run_id", sa.String(64), sa.ForeignKey("forecast_runs.id"), nullable=False),
        sa.Column("node_key", sa.String(160), nullable=False),
        sa.Column("node_name", sa.String(180), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("target_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("estimated_level_m", sa.Float(), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("method", sa.String(64), nullable=False),
        sa.UniqueConstraint("forecast_run_id", "node_key", "target_at", name="uq_spatial_forecast_target"),
    )
    op.create_index("ix_spatial_forecasts_forecast_run_id", "spatial_forecasts", ["forecast_run_id"])
    op.create_index("ix_spatial_forecasts_node_key", "spatial_forecasts", ["node_key"])
    op.create_index("ix_spatial_forecasts_target_at", "spatial_forecasts", ["target_at"])

    op.create_table(
        "model_metrics",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("model_id", sa.String(64), sa.ForeignKey("model_versions.id"), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_start_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("period_end_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("mae_m", sa.Float(), nullable=True),
        sa.Column("rmse_m", sa.Float(), nullable=True),
        sa.Column("r2", sa.Float(), nullable=True),
    )
    op.create_index("ix_model_metrics_model_id", "model_metrics", ["model_id"])
    op.create_index("ix_model_metrics_calculated_at", "model_metrics", ["calculated_at"])

    op.create_table(
        "decision_runs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("route_id", sa.String(64), sa.ForeignKey("routes.id"), nullable=False),
        sa.Column("vessel_id", sa.String(64), sa.ForeignKey("vessels.id"), nullable=False),
        sa.Column("forecast_run_id", sa.String(64), sa.ForeignKey("forecast_runs.id"), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("search_start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("search_end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("step_minutes", sa.Integer(), nullable=False),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("selected_departure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("selected_eta_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("explanation_json", sa.Text(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
    )

    op.create_table(
        "decision_options",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("decision_run_id", sa.String(64), sa.ForeignKey("decision_runs.id"), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column("departure_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("eta_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("feasible", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("minimum_safety_margin_m", sa.Float(), nullable=True),
        sa.Column("bottleneck_name", sa.String(180), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("checks_json", sa.Text(), nullable=False),
    )
    op.create_index("ix_decision_options_decision_run_id", "decision_options", ["decision_run_id"])


def downgrade() -> None:
    for table_name in (
        "decision_options",
        "decision_runs",
        "model_metrics",
        "spatial_forecasts",
        "forecast_values",
        "river_edges",
        "data_quality_events",
        "observations",
        "pipeline_leases",
        "pipeline_runs",
        "forecast_runs",
        "route_waypoints",
        "model_versions",
        "river_nodes",
        "routes",
        "vessels",
        "system_settings",
        "provider_configs",
        "stations",
    ):
        op.drop_table(table_name)
