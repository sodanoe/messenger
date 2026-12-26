"""Private group mention snapshots. Existing messages remain personal only."""

import sqlalchemy as sa
from alembic import op

revision = "42_group_mentions"
down_revision = "41_scheduled_dnd"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chat_messages", sa.Column("group_mention", sa.String(7), nullable=True))
    op.create_check_constraint("ck_chat_message_group_mention", "chat_messages", "group_mention IS NULL OR group_mention IN ('channel', 'here')")
    op.create_table(
        "group_mention_recipients",
        sa.Column("message_id", sa.Integer(), sa.ForeignKey("chat_messages.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("member_id", sa.Integer(), sa.ForeignKey("chat_members.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_group_mention_member_message", "group_mention_recipients", ["member_id", "message_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM chat_messages WHERE group_mention IS NOT NULL)")):
        raise RuntimeError("Cannot downgrade: recorded group mentions would be lost")
    op.drop_constraint("ck_chat_message_group_mention", "chat_messages", type_="check")
    op.drop_table("group_mention_recipients")
    op.drop_column("chat_messages", "group_mention")
