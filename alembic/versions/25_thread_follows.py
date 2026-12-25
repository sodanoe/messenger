"""Personal thread subscriptions scoped to membership and stable roots."""
import sqlalchemy as sa
from alembic import op

revision = "25_thread_follows"
down_revision = "24_manual_unread"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "thread_follows",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("root_id", sa.Integer(), nullable=False),
        sa.Column("chat_id", sa.Integer(), nullable=False),
        sa.Column("following", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.PrimaryKeyConstraint("user_id", "root_id"),
        sa.ForeignKeyConstraint(["chat_id", "root_id"], ["message_threads.chat_id", "message_threads.root_id"],
                                name="fk_thread_follow_anchor", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["chat_id", "user_id"], ["chat_members.chat_id", "chat_members.user_id"],
                                name="fk_thread_follow_membership", ondelete="CASCADE"),
    )

    op.create_index("ix_thread_follows_membership", "thread_follows", ["chat_id", "user_id"])
    op.create_index("ix_thread_follows_anchor", "thread_follows", ["chat_id", "root_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM thread_follows)")):
        raise RuntimeError("Cannot downgrade: thread subscription preferences would be lost")
    op.drop_table("thread_follows")
