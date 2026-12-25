"""Private synchronized notification preferences, preserving unset legacy choices."""
import sqlalchemy as sa
from alembic import op

revision = "30_notification_preferences"
down_revision = "29_pinned_messages"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("notification_level", sa.String(8), nullable=True))
    op.create_check_constraint("ck_user_notification_level", "users", "notification_level IN ('all', 'mentions', 'off')")
    op.add_column("chat_members", sa.Column("notifications_muted", sa.Boolean(), nullable=True))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM users WHERE notification_level IS NOT NULL) OR EXISTS (SELECT 1 FROM chat_members WHERE notifications_muted IS NOT NULL)")):
        raise RuntimeError("Cannot downgrade: notification preferences would be lost")
    op.drop_column("chat_members", "notifications_muted")
    op.drop_constraint("ck_user_notification_level", "users", type_="check")
    op.drop_column("users", "notification_level")
