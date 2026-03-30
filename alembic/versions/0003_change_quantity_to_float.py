"""change quantity to float

Revision ID: 0003_change_quantity_to_float
Revises: 0002_add_order_event_type
Create Date: 2026-03-26
"""

from alembic import op
import sqlalchemy as sa


revision = "0003_change_quantity_to_float"
down_revision = "0002_add_order_event_type"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "order_events",
        "quantity",
        existing_type=sa.Integer(),
        type_=sa.Float(),
        existing_nullable=False,
    )
    op.alter_column(
        "position_snapshots",
        "quantity",
        existing_type=sa.Integer(),
        type_=sa.Float(),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "position_snapshots",
        "quantity",
        existing_type=sa.Float(),
        type_=sa.Integer(),
        existing_nullable=False,
    )
    op.alter_column(
        "order_events",
        "quantity",
        existing_type=sa.Float(),
        type_=sa.Integer(),
        existing_nullable=False,
    )
