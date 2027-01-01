"""Keep legacy estimates intact but separate them from sourced audits."""

import sqlalchemy as sa
from alembic import op

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("career_score_snapshots", sa.Column("audit_context", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("career_score_snapshots", "audit_context")
