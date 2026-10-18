"""Add fixed station mapping for single-series providers.

Revision ID: 20260824_0002
Revises: 20260824_0001
Create Date: 2026-08-24
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260824_0002"
down_revision: Union[str, None] = "20260824_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("provider_configs") as batch_op:
        batch_op.add_column(
            sa.Column("fixed_station_id", sa.String(length=32), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_provider_configs_fixed_station_id_stations",
            "stations",
            ["fixed_station_id"],
            ["id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("provider_configs") as batch_op:
        batch_op.drop_constraint(
            "fk_provider_configs_fixed_station_id_stations",
            type_="foreignkey",
        )
        batch_op.drop_column("fixed_station_id")
