"""Add stable message thread anchors and optional reply linkage."""

import sqlalchemy as sa
from alembic import op

revision = "17_message_threads"
down_revision = "16_channels"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "message_threads",
        sa.Column("root_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("chat_id", sa.Integer(), sa.ForeignKey("chats.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("chat_id", "root_id", name="uq_thread_chat_root"),
    )
    op.add_column("chat_messages", sa.Column("thread_root_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_message_thread_chat_root", "chat_messages", "message_threads",
        ["chat_id", "thread_root_id"], ["chat_id", "root_id"], ondelete="CASCADE",
    )
    op.create_index("ix_messages_chat_thread_id", "chat_messages", ["chat_id", "thread_root_id", "id"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT EXISTS (SELECT 1 FROM message_threads)")).scalar():
        raise RuntimeError("Cannot downgrade populated message threads; use a pre-upgrade backup")
    op.drop_index("ix_messages_chat_thread_id", table_name="chat_messages")
    op.drop_constraint("fk_message_thread_chat_root", "chat_messages", type_="foreignkey")
    op.drop_column("chat_messages", "thread_root_id")
    op.drop_table("message_threads")
