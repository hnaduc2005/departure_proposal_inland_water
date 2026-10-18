"""Add sourced reference inputs and constraint provenance.

Revision ID: 20260826_0004
Revises: 20260825_0003
Create Date: 2026-08-26
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260826_0004"
down_revision = "20260825_0003"
branch_labels = None
depends_on = None


FLOOD_SOURCE = (
    "https://congbao.chinhphu.vn/van-ban/"
    "quyet-dinh-so-05-2020-qd-ttg-30609/29770.htm"
)
FLOOD_NOTE = (
    "Quyết định 05/2020/QĐ-TTg, Phụ lục I; ngưỡng báo động lũ, "
    "không phải ngưỡng an toàn chạy tàu."
)
VESSEL_SOURCE = (
    "https://documents1.worldbank.org/curated/en/099111924101028412/pdf/"
    "P179285-55ca4541-af7d-4aa7-8462-30e86b67cff9.pdf"
)
VESSEL_NOTE = (
    "DWT, mớn nước và TEU theo Bảng 2.4 World Bank (2024), dùng cận trên "
    "mớn nước; tốc độ 12–15 km/h theo đánh giá đội tàu ĐBSCL của World Bank. "
    "UKC 0,30 m là giả định nghiên cứu cần được thay bằng hồ sơ vận hành thực tế."
)
ROUTE_SOURCE = (
    "backend/data/reference_inputs.json#route_low_water_screening; "
    "MRC Data Portal, chuỗi 15 phút 2018-04-25–2026-08-09"
)
ROUTE_NOTE = (
    "Phân vị 5% của quan trắc hợp lệ; waypoint không có trạm dùng IDW 1/d². "
    "Chỉ là ngưỡng sàng lọc nghiên cứu, không phải độ sâu hay thông báo luồng."
)


def upgrade() -> None:
    with op.batch_alter_table("stations") as batch_op:
        batch_op.add_column(sa.Column("warning_source_url", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("warning_source_note", sa.Text(), nullable=True))

    with op.batch_alter_table("vessels") as batch_op:
        batch_op.add_column(
            sa.Column(
                "configuration_basis",
                sa.String(length=32),
                nullable=False,
                server_default="operator_input",
            )
        )
        batch_op.add_column(sa.Column("source_url", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("source_note", sa.Text(), nullable=True))

    with op.batch_alter_table("route_waypoints") as batch_op:
        batch_op.add_column(
            sa.Column(
                "constraint_basis",
                sa.String(length=32),
                nullable=False,
                server_default="unconfigured",
            )
        )
        batch_op.add_column(sa.Column("constraint_source", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("constraint_note", sa.Text(), nullable=True))

    stations = sa.table(
        "stations",
        sa.column("id", sa.String),
        sa.column("warning_level_1_m", sa.Float),
        sa.column("warning_level_2_m", sa.Float),
        sa.column("warning_level_3_m", sa.Float),
        sa.column("warning_source_url", sa.Text),
        sa.column("warning_source_note", sa.Text),
    )
    warning_levels = {
        "tc": (3.5, 4.0, 4.5),
        "cd": (3.0, 3.5, 4.0),
        "vn": (2.5, 2.9, 3.3),
        "mt": (1.6, 1.7, 1.8),
        "ct": (1.8, 1.9, 2.0),
    }
    for station_id, levels in warning_levels.items():
        op.execute(
            stations.update()
            .where(stations.c.id == station_id)
            .values(
                warning_level_1_m=levels[0],
                warning_level_2_m=levels[1],
                warning_level_3_m=levels[2],
                warning_source_url=FLOOD_SOURCE,
                warning_source_note=FLOOD_NOTE,
            )
        )

    vessels = sa.table(
        "vessels",
        sa.column("id", sa.String),
        sa.column("name", sa.String),
        sa.column("vessel_type", sa.String),
        sa.column("capacity_ton", sa.Float),
        sa.column("capacity_teu", sa.Float),
        sa.column("draft_m", sa.Float),
        sa.column("speed_kmh", sa.Float),
        sa.column("minimum_under_keel_clearance_m", sa.Float),
        sa.column("configuration_basis", sa.String),
        sa.column("source_url", sa.Text),
        sa.column("source_note", sa.Text),
    )
    profiles = {
        "v1": ("Hồ sơ tham chiếu sà lan 1.000 DWT", 1000, 80, 2.6, 15),
        "v2": ("Hồ sơ tham chiếu sà lan 1.500 DWT", 1500, 120, 3.0, 14),
        "v3": ("Hồ sơ tham chiếu sà lan 2.000 DWT", 2000, 160, 3.8, 13),
        "v4": ("Hồ sơ tham chiếu sà lan 3.000 DWT", 3000, 240, 4.0, 12),
    }
    for vessel_id, profile in profiles.items():
        op.execute(
            vessels.update()
            .where(vessels.c.id == vessel_id)
            .values(
                name=profile[0],
                vessel_type="Sà lan container (tham chiếu)",
                capacity_ton=profile[1],
                capacity_teu=profile[2],
                draft_m=profile[3],
                speed_kmh=profile[4],
                minimum_under_keel_clearance_m=0.3,
                configuration_basis="published_reference",
                source_url=VESSEL_SOURCE,
                source_note=VESSEL_NOTE,
            )
        )

    waypoints = sa.table(
        "route_waypoints",
        sa.column("route_id", sa.String),
        sa.column("sequence", sa.Integer),
        sa.column("bottom_elevation_m", sa.Float),
        sa.column("minimum_water_level_m", sa.Float),
        sa.column("constraint_basis", sa.String),
        sa.column("constraint_source", sa.Text),
        sa.column("constraint_note", sa.Text),
    )
    proxy_values = {
        "r1": (-0.037, -0.098, -0.210, -0.553),
        "r2": (-0.005, -0.098, -0.209, -0.978),
        "r3": (-0.057, -0.978, -0.553),
    }
    for route_id, values in proxy_values.items():
        for sequence, threshold in enumerate(values, start=1):
            op.execute(
                waypoints.update()
                .where(
                    sa.and_(
                        waypoints.c.route_id == route_id,
                        waypoints.c.sequence == sequence,
                        waypoints.c.bottom_elevation_m.is_(None),
                        waypoints.c.minimum_water_level_m.is_(None),
                    )
                )
                .values(
                    minimum_water_level_m=threshold,
                    constraint_basis="research_proxy",
                    constraint_source=ROUTE_SOURCE,
                    constraint_note=ROUTE_NOTE,
                )
            )

    op.execute(
        waypoints.update()
        .where(
            sa.and_(
                waypoints.c.constraint_basis == "unconfigured",
                sa.or_(
                    waypoints.c.bottom_elevation_m.is_not(None),
                    waypoints.c.minimum_water_level_m.is_not(None),
                ),
            )
        )
        .values(constraint_basis="operator_input")
    )


def downgrade() -> None:
    with op.batch_alter_table("route_waypoints") as batch_op:
        batch_op.drop_column("constraint_note")
        batch_op.drop_column("constraint_source")
        batch_op.drop_column("constraint_basis")
    with op.batch_alter_table("vessels") as batch_op:
        batch_op.drop_column("source_note")
        batch_op.drop_column("source_url")
        batch_op.drop_column("configuration_basis")
    with op.batch_alter_table("stations") as batch_op:
        batch_op.drop_column("warning_source_note")
        batch_op.drop_column("warning_source_url")
