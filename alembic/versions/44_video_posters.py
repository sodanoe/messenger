"""Bounded private video posters, without changing original media bytes."""
import sqlalchemy as sa
from alembic import op

revision = "44_video_posters"
down_revision = "43_admin_audit"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "video_posters",
        sa.Column("blob_id", sa.Integer(), sa.ForeignKey("media_blobs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("image", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("octet_length(image) BETWEEN 1 AND 65536", name="ck_video_poster_bytes"),
    )


def downgrade():
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM video_posters) THEN
        RAISE EXCEPTION 'Downgrade would discard video posters';
      END IF;
    END $$;""")
    op.drop_table("video_posters")
