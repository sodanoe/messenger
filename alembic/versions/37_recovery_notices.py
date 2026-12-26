"""Account-visible password recovery history."""
import sqlalchemy as sa
from alembic import op

revision = "37_recovery_notices"
down_revision = "36_outgoing_webhooks"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("recovery_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("recovery_used_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    if op.get_bind().scalar(sa.text(
        "SELECT EXISTS (SELECT 1 FROM users WHERE recovery_requested_at IS NOT NULL OR recovery_used_at IS NOT NULL)"
    )):
        raise RuntimeError("Cannot downgrade: account recovery security notices would be lost")
    op.drop_column("users", "recovery_used_at")
    op.drop_column("users", "recovery_requested_at")
