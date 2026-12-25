"""Private saved messages; revocation cascades with conversation membership."""
import sqlalchemy as sa
from alembic import op

revision = "28_saved_messages"
down_revision = "27_last_seen"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "saved_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("chat_id", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.Integer(), sa.ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "message_id", name="uq_saved_message_user"),
        sa.ForeignKeyConstraint(["chat_id", "user_id"], ["chat_members.chat_id", "chat_members.user_id"],
                                name="fk_saved_message_membership", ondelete="CASCADE"),
    )
    op.create_index("ix_saved_messages_user_cursor", "saved_messages", ["user_id", "id"])
    op.create_index("ix_saved_messages_membership", "saved_messages", ["chat_id", "user_id"])
    op.create_index("ix_saved_messages_message", "saved_messages", ["message_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM saved_messages)")):
        raise RuntimeError("Cannot downgrade: saved messages would be lost")
    op.drop_table("saved_messages")
