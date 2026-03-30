"""add order event type

Revision ID: 0002_add_order_event_type
Revises: 0001_init_trading_tables
Create Date: 2026-03-26
"""

from alembic import op
import sqlalchemy as sa


revision = "0002_add_order_event_type"
down_revision = "0001_init_trading_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "order_events",
        sa.Column("event_type", sa.String(length=24), nullable=False, server_default="PLACE"),
    )
    op.create_index("ix_order_events_event_type", "order_events", ["event_type"])


def downgrade() -> None:
    op.drop_index("ix_order_events_event_type", table_name="order_events")
    op.drop_column("order_events", "event_type")
