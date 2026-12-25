"""Personal unread marker independent of monotonic read receipts."""
import sqlalchemy as sa
from alembic import op

revision = "24_manual_unread"
down_revision = "23_chat_favorites"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("chat_members", sa.Column("manual_unread_token", sa.Uuid(), nullable=True))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM chat_members WHERE manual_unread_token IS NOT NULL)")):
        raise RuntimeError("Cannot downgrade: manual unread markers would be lost")
    op.drop_column("chat_members", "manual_unread_token")
