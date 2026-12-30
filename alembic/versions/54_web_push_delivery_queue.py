"""Durable, bounded, disabled-by-default Web Push outbox (no provider activation)."""
import sqlalchemy as sa
from alembic import op

revision = "54_web_push_delivery_queue"
# Isolated worker base. Coordinator links this to the actual category 53 head.
down_revision = "53_chat_categories"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("push_subscriptions", sa.Column("generation", sa.BigInteger(), nullable=False, server_default="1"))
    op.create_check_constraint("ck_push_subscription_generation", "push_subscriptions", "generation >= 1")
    op.create_table(
        "push_deliveries",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("subscription_id", sa.Uuid(), sa.ForeignKey("push_subscriptions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subscription_generation", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.Integer(), sa.ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("state", sa.String(12), nullable=False, server_default="pending"),
        sa.UniqueConstraint("subscription_id", "message_id", name="uq_push_delivery_message"),
        sa.CheckConstraint("subscription_generation >= 1", name="ck_push_delivery_generation"),
        sa.CheckConstraint("attempts BETWEEN 0 AND 3", name="ck_push_delivery_attempts"),
        sa.CheckConstraint("state IN ('pending','sending','delivered','failed','cancelled')", name="ck_push_delivery_state"),
    )
    op.create_index("ix_push_delivery_claim", "push_deliveries", ["state", "next_attempt_at", "id"])
    op.create_index("ix_push_delivery_message", "push_deliveries", ["message_id"])


def downgrade():
    op.drop_table("push_deliveries")
    op.drop_constraint("ck_push_subscription_generation", "push_subscriptions", type_="check")
    op.drop_column("push_subscriptions", "generation")
