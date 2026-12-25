"""Archive groups without deleting or changing existing history."""
import sqlalchemy as sa
from alembic import op

revision = "22_chat_archive"
down_revision = "21_user_blocks"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chats", sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_check_constraint("ck_chat_archive_group", "chats", "type = 'group' OR NOT archived")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM chats WHERE archived)")):
        raise RuntimeError("Cannot downgrade: archived chat protection would be lost")
    op.drop_constraint("ck_chat_archive_group", "chats", type_="check")
    op.drop_column("chats", "archived")
