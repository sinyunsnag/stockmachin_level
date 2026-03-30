"""init trading tables

Revision ID: 0001_init_trading_tables
Revises: 
Create Date: 2026-03-26
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0001_init_trading_tables"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "strategy_signal_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("strategy_key", sa.String(length=120), nullable=False),
        sa.Column("market", sa.String(length=24), nullable=False),
        sa.Column("horizon", sa.String(length=24), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=24), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_strategy_signal_events_market", "strategy_signal_events", ["market"])
    op.create_index("ix_strategy_signal_events_horizon", "strategy_signal_events", ["horizon"])
    op.create_index("ix_strategy_signal_events_symbol", "strategy_signal_events", ["symbol"])
    op.create_index("ix_strategy_signal_events_created_at", "strategy_signal_events", ["created_at"])

    op.create_table(
        "order_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("broker_order_id", sa.String(length=120), nullable=False),
        sa.Column("market", sa.String(length=24), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("side", sa.String(length=16), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("message", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("raw_response", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_order_events_idempotency_key", "order_events", ["idempotency_key"])
    op.create_index("ix_order_events_broker_order_id", "order_events", ["broker_order_id"])
    op.create_index("ix_order_events_market", "order_events", ["market"])
    op.create_index("ix_order_events_symbol", "order_events", ["symbol"])
    op.create_index("ix_order_events_status", "order_events", ["status"])
    op.create_index("ix_order_events_created_at", "order_events", ["created_at"])

    op.create_table(
        "position_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("market", sa.String(length=24), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("avg_price", sa.Float(), nullable=False),
        sa.Column("current_price", sa.Float(), nullable=False),
        sa.Column("pnl_ratio", sa.Float(), nullable=False),
        sa.Column("horizon", sa.String(length=24), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_position_snapshots_market", "position_snapshots", ["market"])
    op.create_index("ix_position_snapshots_symbol", "position_snapshots", ["symbol"])
    op.create_index("ix_position_snapshots_horizon", "position_snapshots", ["horizon"])
    op.create_index("ix_position_snapshots_captured_at", "position_snapshots", ["captured_at"])

    op.create_table(
        "scheduler_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_name", sa.String(length=64), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("error_message", sa.String(length=500), nullable=False, server_default=""),
    )
    op.create_index("ix_scheduler_runs_job_name", "scheduler_runs", ["job_name"])
    op.create_index("ix_scheduler_runs_started_at", "scheduler_runs", ["started_at"])
    op.create_index("ix_scheduler_runs_status", "scheduler_runs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_scheduler_runs_status", table_name="scheduler_runs")
    op.drop_index("ix_scheduler_runs_started_at", table_name="scheduler_runs")
    op.drop_index("ix_scheduler_runs_job_name", table_name="scheduler_runs")
    op.drop_table("scheduler_runs")

    op.drop_index("ix_position_snapshots_captured_at", table_name="position_snapshots")
    op.drop_index("ix_position_snapshots_horizon", table_name="position_snapshots")
    op.drop_index("ix_position_snapshots_symbol", table_name="position_snapshots")
    op.drop_index("ix_position_snapshots_market", table_name="position_snapshots")
    op.drop_table("position_snapshots")

    op.drop_index("ix_order_events_created_at", table_name="order_events")
    op.drop_index("ix_order_events_status", table_name="order_events")
    op.drop_index("ix_order_events_symbol", table_name="order_events")
    op.drop_index("ix_order_events_market", table_name="order_events")
    op.drop_index("ix_order_events_broker_order_id", table_name="order_events")
    op.drop_index("ix_order_events_idempotency_key", table_name="order_events")
    op.drop_table("order_events")

    op.drop_index("ix_strategy_signal_events_created_at", table_name="strategy_signal_events")
    op.drop_index("ix_strategy_signal_events_symbol", table_name="strategy_signal_events")
    op.drop_index("ix_strategy_signal_events_horizon", table_name="strategy_signal_events")
    op.drop_index("ix_strategy_signal_events_market", table_name="strategy_signal_events")
    op.drop_table("strategy_signal_events")
