"""Add versioned route-profile configuration and simulation output tables."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260916_0005"
down_revision = "20260826_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "simulation_configs",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("schema_version", sa.String(length=64), nullable=False, server_default="route-profile-v2"),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("config_json", sa.Text(), nullable=False),
        sa.Column("checksum", sa.String(length=64), nullable=False),
        sa.Column("lstm_model_id", sa.String(length=64), sa.ForeignKey("model_versions.id"), nullable=True),
        sa.Column("gnn_model_id", sa.String(length=64), sa.ForeignKey("model_versions.id"), nullable=True),
        sa.Column("data_version", sa.String(length=128), nullable=False, server_default="water-level-only-v1"),
        sa.Column("parameter_source", sa.String(length=32), nullable=False, server_default="assumed"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("checksum", name="uq_simulation_config_checksum"),
    )
    op.create_index("ix_simulation_configs_checksum", "simulation_configs", ["checksum"])

    op.create_table(
        "route_profile_units",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("simulation_config_id", sa.String(length=64), sa.ForeignKey("simulation_configs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("unit_id", sa.String(length=64), nullable=False),
        sa.Column("unit_index", sa.Integer(), nullable=False),
        sa.Column("chainage_m", sa.Float(), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("depth_m", sa.Float(), nullable=False),
        sa.Column("bottom_elevation_m", sa.Float(), nullable=False),
        sa.Column("width_m", sa.Float(), nullable=False),
        sa.Column("bottom_slope_m_per_km", sa.Float(), nullable=False),
        sa.Column("flow_direction", sa.String(length=16), nullable=False),
        sa.Column("station_anchor_id", sa.String(length=64), nullable=True),
        sa.Column("is_station_anchor", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("parameter_source", sa.String(length=32), nullable=False),
        sa.Column("uncertainty_m", sa.Float(), nullable=False),
        sa.Column("manning_n", sa.Float(), nullable=False),
        sa.UniqueConstraint("simulation_config_id", "unit_id", name="uq_route_profile_unit"),
    )
    op.create_index("ix_route_profile_units_config", "route_profile_units", ["simulation_config_id"])

    op.create_table(
        "route_profile_edges",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("simulation_config_id", sa.String(length=64), sa.ForeignKey("simulation_configs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("edge_id", sa.String(length=64), nullable=False),
        sa.Column("source_unit_id", sa.String(length=64), nullable=False),
        sa.Column("target_unit_id", sa.String(length=64), nullable=False),
        sa.Column("source_index", sa.Integer(), nullable=False),
        sa.Column("target_index", sa.Integer(), nullable=False),
        sa.Column("length_m", sa.Float(), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("direction_flag", sa.Integer(), nullable=False),
        sa.Column("bottom_difference_m", sa.Float(), nullable=False),
        sa.Column("bottom_slope_m_per_km", sa.Float(), nullable=False),
        sa.Column("branch_type", sa.String(length=32), nullable=False, server_default="mainstem"),
        sa.Column("parameter_source", sa.String(length=32), nullable=False),
        sa.UniqueConstraint("simulation_config_id", "edge_id", name="uq_route_profile_edge"),
    )
    op.create_index("ix_route_profile_edges_config", "route_profile_edges", ["simulation_config_id"])

    op.create_table(
        "simulation_runs",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("simulation_config_id", sa.String(length=64), sa.ForeignKey("simulation_configs.id"), nullable=False),
        sa.Column("model_id", sa.String(length=64), sa.ForeignKey("model_versions.id"), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("departure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="completed"),
        sa.Column("method", sa.String(length=128), nullable=False, server_default="route_gnn_v2"),
        sa.Column("report_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("ix_simulation_runs_config", "simulation_runs", ["simulation_config_id"])

    op.create_table(
        "simulation_run_values",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("simulation_run_id", sa.String(length=64), sa.ForeignKey("simulation_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("unit_id", sa.String(length=64), nullable=False),
        sa.Column("target_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("predicted_level_m", sa.Float(), nullable=True),
        sa.Column("lower_bound_m", sa.Float(), nullable=True),
        sa.Column("upper_bound_m", sa.Float(), nullable=True),
        sa.Column("available_depth_m", sa.Float(), nullable=True),
        sa.Column("safety_margin_m", sa.Float(), nullable=True),
        sa.Column("confidence_score", sa.Float(), nullable=True),
        sa.Column("value_source", sa.String(length=32), nullable=False, server_default="synthetic"),
    )
    op.create_index("ix_simulation_run_values_run", "simulation_run_values", ["simulation_run_id"])
    op.create_index("ix_simulation_run_values_unit_target", "simulation_run_values", ["unit_id", "target_at"])


def downgrade() -> None:
    op.drop_index("ix_simulation_run_values_unit_target", table_name="simulation_run_values")
    op.drop_index("ix_simulation_run_values_run", table_name="simulation_run_values")
    op.drop_table("simulation_run_values")
    op.drop_index("ix_simulation_runs_config", table_name="simulation_runs")
    op.drop_table("simulation_runs")
    op.drop_index("ix_route_profile_edges_config", table_name="route_profile_edges")
    op.drop_table("route_profile_edges")
    op.drop_index("ix_route_profile_units_config", table_name="route_profile_units")
    op.drop_table("route_profile_units")
    op.drop_index("ix_simulation_configs_checksum", table_name="simulation_configs")
    op.drop_table("simulation_configs")

