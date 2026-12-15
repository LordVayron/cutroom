"""Keep imported audience outcomes tied to an approved edit."""
import sqlalchemy as sa
from alembic import op

revision = "0019_audience_results"
down_revision = "0018_render_progress"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "audience_results",
        sa.Column("clip_id", sa.String(36), sa.ForeignKey("clips.id"), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("views", sa.Integer(), nullable=False),
        sa.Column("completions", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table("audience_results")
