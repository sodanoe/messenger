"""Add encrypted canonical rich-v1 content without rewriting legacy messages."""
import sqlalchemy as sa
from alembic import op

from app.models.rich_constraints import RICH_PAIR_CHECK, RICH_WRITE_FUNCTION, RICH_WRITE_TRIGGER

revision = "48_rich_message_content"
down_revision = "47_factor_session_epoch"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chat_messages", sa.Column("content_format", sa.String(16), nullable=False, server_default="markdown-v1"))
    op.add_column("chat_messages", sa.Column("rich_content_encrypted", sa.Text(), nullable=True))
    op.create_check_constraint("ck_chat_message_rich_pair", "chat_messages", RICH_PAIR_CHECK)
    op.create_index("ix_chat_messages_rich_id", "chat_messages", ["id"], postgresql_where=sa.text("rich_content_encrypted IS NOT NULL"))
    op.execute(RICH_WRITE_FUNCTION)
    op.execute(RICH_WRITE_TRIGGER)


def downgrade():
    raise RuntimeError("Rich-v1 migration is irreversible; restore a matching pre-migration backup instead")
