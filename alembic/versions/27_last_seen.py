"""Actual presence activity and personal visibility preference."""
import sqlalchemy as sa
from alembic import op

revision = "27_last_seen"
down_revision = "26_thread_reads"
branch_labels = None
depends_on = None


def upgrade():
    # The old last_seen column is a profile modification time, not evidence
    # of presence. Never present it as historical activity.
    op.add_column("users", sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("show_last_seen", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade():
    if op.get_bind().scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM users WHERE NOT show_last_seen OR last_activity_at IS NOT NULL)"
    )):
        raise RuntimeError("Cannot downgrade: presence privacy or activity would be lost")
    op.drop_column("users", "show_last_seen")
    op.drop_column("users", "last_activity_at")
