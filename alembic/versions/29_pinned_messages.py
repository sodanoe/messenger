"""Shared bounded conversation pins."""
import sqlalchemy as sa
from alembic import op

revision = "29_pinned_messages"
down_revision = "28_saved_messages"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "pinned_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("chat_id", sa.Integer(), sa.ForeignKey("chats.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message_id", sa.Integer(), sa.ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("pinned_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("pinned_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("message_id", name="uq_pinned_message"),
    )
    op.create_index("ix_pinned_messages_chat_cursor", "pinned_messages", ["chat_id", "id"])
    op.create_index("ix_pinned_messages_actor", "pinned_messages", ["pinned_by_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM pinned_messages)")):
        raise RuntimeError("Cannot downgrade: shared pins would be lost")
    op.drop_table("pinned_messages")
