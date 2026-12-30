"""Add optional encrypted Web Push enrollment records (delivery remains disabled)."""
import sqlalchemy as sa
from alembic import op

revision = "52_web_push_subscriptions"
down_revision = "51_channel_posting_policy"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "push_subscriptions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("endpoint_digest", sa.String(64), unique=True, nullable=False),
        sa.Column("subscription_cipher", sa.Text(), nullable=False),
        sa.Column("session_id", sa.String(128), nullable=False),
        sa.Column("factor_epoch", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_push_subscriptions_user_id", "push_subscriptions", ["user_id"])
    op.create_index("ix_push_subscriptions_expires_at", "push_subscriptions", ["expires_at"])


def downgrade():
    op.drop_table("push_subscriptions")
