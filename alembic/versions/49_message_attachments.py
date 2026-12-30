"""Add normalized additional image references for message albums."""
import sqlalchemy as sa
from alembic import op

revision = "49_message_attachments"
down_revision = "48_rich_message_content"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "message_attachments",
        sa.Column("message_id", sa.Integer(), sa.ForeignKey("chat_messages.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("media_id", sa.Integer(), sa.ForeignKey("media_files.id", ondelete="CASCADE"), nullable=False),
        sa.CheckConstraint("position BETWEEN 1 AND 9", name="ck_message_attachment_position"),
        sa.UniqueConstraint("message_id", "media_id", name="uq_message_attachment_media"),
    )
    op.create_index("ix_message_attachments_media_id", "message_attachments", ["media_id"])


def downgrade():
    raise RuntimeError("Album migration is irreversible; restore a matching pre-migration backup instead")
