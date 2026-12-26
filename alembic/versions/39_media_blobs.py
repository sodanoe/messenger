"""Uploader-scoped physical blobs; existing logical paths remain untouched."""
import sqlalchemy as sa
from alembic import op

revision = "39_media_blobs"
down_revision = "38_personal_recovery"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "media_blobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("raw_sha256", sa.String(64), nullable=False),
        sa.Column("profile", sa.String(64), nullable=False),
        sa.Column("raw_size", sa.Integer(), nullable=False),
        sa.Column("output_sha256", sa.String(64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("path", sa.String(512), unique=True, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("owner_id", "raw_sha256", "profile", name="uq_media_blob_owner_digest_profile"),
        sa.CheckConstraint("raw_size >= 0 AND size >= 0", name="ck_media_blob_nonnegative_sizes"),
    )
    op.add_column("media_files", sa.Column("blob_id", sa.Integer(), sa.ForeignKey("media_blobs.id", ondelete="RESTRICT"), nullable=True))
    op.create_index("ix_media_files_blob_id", "media_files", ["blob_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM media_blobs)")):
        raise RuntimeError("Cannot downgrade: media blobs contain physical attachment references")
    op.drop_index("ix_media_files_blob_id", table_name="media_files")
    op.drop_column("media_files", "blob_id")
    op.drop_table("media_blobs")
