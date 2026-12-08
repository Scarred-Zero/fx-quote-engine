from alembic import op
import sqlalchemy as sa

revision = "20261208_0002"
down_revision = "20261207_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "quote_audit_events",
        sa.Column("event_metadata", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("quote_audit_events", "event_metadata")
