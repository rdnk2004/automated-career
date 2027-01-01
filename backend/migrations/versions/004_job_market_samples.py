"""Store posting links and measured search samples without rewriting legacy data."""

import sqlalchemy as sa
from alembic import op

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("job_listings", sa.Column("source_url", sa.String(), nullable=True))
    op.create_table(
        "job_market_samples",
        sa.Column("id", sa.UUID(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("target_role", sa.String(), nullable=False),
        sa.Column("location", sa.String(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("boards", sa.JSON(), nullable=False),
        sa.Column("complete", sa.Boolean(), nullable=False),
        sa.Column("posting_ids", sa.JSON(), nullable=False),
        sa.Column("keywords", sa.JSON(), nullable=False),
    )
    op.create_index("ix_job_market_samples_role_time", "job_market_samples", ["target_role", "checked_at"])


def downgrade() -> None:
    op.drop_table("job_market_samples")
    op.drop_column("job_listings", "source_url")
