"""Store clip-specific edit decisions on the original source clock."""
import sqlalchemy as sa
from alembic import op

revision = "0020_clip_timeline"
down_revision = "0019_audience_results"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("clips", sa.Column("timeline", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("clips", "timeline")
