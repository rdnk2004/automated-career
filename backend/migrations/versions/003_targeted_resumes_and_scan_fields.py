"""Add targeted_resumes and extended repo scan fields

Revision ID: 003
Revises: 002
Create Date: 2026-09-06 23:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '003'
down_revision: Union[str, None] = '002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    statements = [
        "ALTER TABLE repo_scans ADD COLUMN IF NOT EXISTS resume_score INTEGER;",
        "ALTER TABLE repo_scans ADD COLUMN IF NOT EXISTS portfolio_tier VARCHAR;",
        "ALTER TABLE repo_scans ADD COLUMN IF NOT EXISTS key_technologies TEXT[];",
        "ALTER TABLE repo_scans ADD COLUMN IF NOT EXISTS architecture_summary TEXT;",
        "ALTER TABLE repo_scans ADD COLUMN IF NOT EXISTS resume_bullets JSONB;",
        "ALTER TABLE repo_scans ADD COLUMN IF NOT EXISTS recommendation_reason TEXT;",
        "ALTER TABLE repo_scans ADD COLUMN IF NOT EXISTS production_readiness JSONB;",
        """
        CREATE TABLE IF NOT EXISTS targeted_resumes (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            title VARCHAR NOT NULL,
            target_role VARCHAR NOT NULL,
            raw_text TEXT NOT NULL,
            parsed_data JSONB,
            match_score INTEGER,
            bs_factor DOUBLE PRECISION,
            last_analysis JSONB,
            is_primary BOOLEAN DEFAULT FALSE,
            created_at TIMESTAMPTZ DEFAULT NOW(),
            updated_at TIMESTAMPTZ DEFAULT NOW()
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_targeted_resumes_role ON targeted_resumes(target_role);",
    ]
    for stmt in statements:
        op.execute(stmt)


def downgrade() -> None:
    statements = [
        "DROP INDEX IF EXISTS idx_targeted_resumes_role;",
        "DROP TABLE IF EXISTS targeted_resumes;",
        "ALTER TABLE repo_scans DROP COLUMN IF EXISTS production_readiness;",
        "ALTER TABLE repo_scans DROP COLUMN IF EXISTS recommendation_reason;",
        "ALTER TABLE repo_scans DROP COLUMN IF EXISTS resume_bullets;",
        "ALTER TABLE repo_scans DROP COLUMN IF EXISTS architecture_summary;",
        "ALTER TABLE repo_scans DROP COLUMN IF EXISTS key_technologies;",
        "ALTER TABLE repo_scans DROP COLUMN IF EXISTS portfolio_tier;",
        "ALTER TABLE repo_scans DROP COLUMN IF EXISTS resume_score;",
    ]
    for stmt in statements:
        op.execute(stmt)
