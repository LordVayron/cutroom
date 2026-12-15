"""Track published post snapshots separately from completion imports."""
import sqlalchemy as sa
from alembic import op

revision = "0021_social_posts"
down_revision = "0020_clip_timeline"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "social_posts",
        sa.Column("clip_id", sa.String(36), sa.ForeignKey("clips.id"), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("post_id", sa.String(80), unique=True, nullable=False),
        sa.Column("metrics", sa.Text(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.String(180)),
    )


def downgrade():
    op.drop_table("social_posts")
