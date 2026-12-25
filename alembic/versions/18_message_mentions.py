"""Persist resolved message mentions; no plaintext search index."""

import sqlalchemy as sa
from alembic import op

revision = "18_message_mentions"
down_revision = "17_message_threads"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "message_mentions",
        sa.Column("message_id", sa.Integer(), sa.ForeignKey("chat_messages.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False),
    )
    op.create_index("ix_message_mentions_user_message", "message_mentions", ["user_id", "message_id"])


def downgrade():
    op.drop_table("message_mentions")
