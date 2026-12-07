"""initial schema with rate snapshots, quotes, transfers, and immutable audit events

Revision ID: 20261207_0001
Revises:
Create Date: 2026-12-07 21:30:00.000000+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261207_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "rate_snapshots",
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("source_currency", sa.String(length=10), nullable=False),
        sa.Column("target_currency", sa.String(length=10), nullable=False),
        sa.Column(
            "mid_market_rate", sa.Numeric(precision=24, scale=10), nullable=False
        ),
        sa.Column("client_rate", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column(
            "spread_percentage", sa.Numeric(precision=10, scale=6), nullable=False
        ),
        sa.Column("provider_name", sa.String(length=64), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("snapshot_id"),
    )
    op.create_index(
        "ix_rate_snapshots_pair_captured",
        "rate_snapshots",
        ["source_currency", "target_currency", "captured_at"],
    )

    op.create_table(
        "quotes",
        sa.Column("quote_id", sa.Uuid(), nullable=False),
        sa.Column("rate_snapshot_id", sa.Uuid(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("request_hash", sa.String(length=64), nullable=True),
        sa.Column("source_currency", sa.String(length=10), nullable=False),
        sa.Column("target_currency", sa.String(length=10), nullable=False),
        sa.Column("source_amount", sa.Numeric(precision=24, scale=8), nullable=False),
        sa.Column(
            "mid_market_rate", sa.Numeric(precision=24, scale=10), nullable=False
        ),
        sa.Column("client_rate", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column(
            "spread_percentage", sa.Numeric(precision=10, scale=6), nullable=False
        ),
        sa.Column("fee_percentage", sa.Numeric(precision=10, scale=6), nullable=False),
        sa.Column("flat_fee_source", sa.Numeric(precision=24, scale=8), nullable=False),
        sa.Column(
            "total_fee_source", sa.Numeric(precision=24, scale=8), nullable=False
        ),
        sa.Column(
            "net_source_amount", sa.Numeric(precision=24, scale=8), nullable=False
        ),
        sa.Column("target_amount", sa.Numeric(precision=24, scale=8), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["rate_snapshot_id"], ["rate_snapshots.snapshot_id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("quote_id"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index("ix_quotes_rate_snapshot_id", "quotes", ["rate_snapshot_id"])
    op.create_index("ix_quotes_idempotency_key", "quotes", ["idempotency_key"])
    op.create_index("ix_quotes_status", "quotes", ["status"])
    op.create_index("ix_quotes_expires_at", "quotes", ["expires_at"])

    op.create_table(
        "transfers",
        sa.Column("transfer_id", sa.Uuid(), nullable=False),
        sa.Column("quote_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("source_currency", sa.String(length=10), nullable=False),
        sa.Column("target_currency", sa.String(length=10), nullable=False),
        sa.Column("source_amount", sa.Numeric(precision=24, scale=8), nullable=False),
        sa.Column(
            "total_fee_source", sa.Numeric(precision=24, scale=8), nullable=False
        ),
        sa.Column(
            "net_source_amount", sa.Numeric(precision=24, scale=8), nullable=False
        ),
        sa.Column("client_rate", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column("target_amount", sa.Numeric(precision=24, scale=8), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["quote_id"], ["quotes.quote_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("transfer_id"),
        sa.UniqueConstraint("quote_id"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index("ix_transfers_idempotency_key", "transfers", ["idempotency_key"])

    op.create_table(
        "quote_audit_events",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("quote_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=True),
        sa.Column("to_status", sa.String(length=20), nullable=False),
        sa.Column("source_currency", sa.String(length=10), nullable=False),
        sa.Column("target_currency", sa.String(length=10), nullable=False),
        sa.Column("source_amount", sa.Numeric(precision=24, scale=8), nullable=False),
        sa.Column(
            "net_source_amount", sa.Numeric(precision=24, scale=8), nullable=False
        ),
        sa.Column("target_amount", sa.Numeric(precision=24, scale=8), nullable=False),
        sa.Column(
            "mid_market_rate", sa.Numeric(precision=24, scale=10), nullable=False
        ),
        sa.Column("client_rate", sa.Numeric(precision=24, scale=10), nullable=False),
        sa.Column(
            "spread_percentage", sa.Numeric(precision=10, scale=6), nullable=False
        ),
        sa.Column(
            "total_fee_source", sa.Numeric(precision=24, scale=8), nullable=False
        ),
        sa.Column("actor_type", sa.String(length=32), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["quote_id"], ["quotes.quote_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_quote_audit_events_quote_occurred",
        "quote_audit_events",
        ["quote_id", "occurred_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_quote_audit_events_quote_occurred", table_name="quote_audit_events"
    )
    op.drop_table("quote_audit_events")
    op.drop_index("ix_transfers_idempotency_key", table_name="transfers")
    op.drop_table("transfers")
    op.drop_index("ix_quotes_expires_at", table_name="quotes")
    op.drop_index("ix_quotes_status", table_name="quotes")
    op.drop_index("ix_quotes_idempotency_key", table_name="quotes")
    op.drop_index("ix_quotes_rate_snapshot_id", table_name="quotes")
    op.drop_table("quotes")
    op.drop_index("ix_rate_snapshots_pair_captured", table_name="rate_snapshots")
    op.drop_table("rate_snapshots")
