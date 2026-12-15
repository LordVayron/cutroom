"""Durable render progress and explicit-request queue priority."""
import sqlalchemy as sa
from alembic import op

revision = "0018_render_progress"
down_revision = "0017_library_lifecycle"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("jobs", sa.Column("priority", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("jobs", sa.Column("progress", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("jobs", "progress")
    op.drop_column("jobs", "priority")
