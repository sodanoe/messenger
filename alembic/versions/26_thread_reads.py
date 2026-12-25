"""Independent read positions for followed threads."""
import sqlalchemy as sa
from alembic import op

revision = "26_thread_reads"
down_revision = "25_thread_follows"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("thread_follows", sa.Column("last_read_reply_id", sa.Integer(), nullable=True))
    # Upgrade existing subscriptions without flooding users with historical unread replies.
    op.execute("""
        UPDATE thread_follows f SET last_read_reply_id = (
            SELECT max(m.id) FROM chat_messages m
            WHERE m.chat_id=f.chat_id AND m.thread_root_id=f.root_id AND NOT m.is_deleted
        ) WHERE f.following
    """)


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM thread_follows WHERE last_read_reply_id IS NOT NULL)")):
        raise RuntimeError("Cannot downgrade: thread read positions would be lost")
    op.drop_column("thread_follows", "last_read_reply_id")
