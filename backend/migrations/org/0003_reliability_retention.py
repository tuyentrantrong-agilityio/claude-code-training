"""retention: mark recordings whose audio files were removed by the cleanup job"""

from alembic import op

revision = "0003_reliability_retention"
down_revision = "0002_search_and_ask"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE recordings "
        "ADD COLUMN audio_expired_at timestamptz, "
        "ADD COLUMN audio_retention_days integer"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE recordings DROP COLUMN IF EXISTS audio_retention_days, "
        "DROP COLUMN IF EXISTS audio_expired_at"
    )
