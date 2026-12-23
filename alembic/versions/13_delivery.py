"""Persist request IDs and current per-message change positions."""

import sqlalchemy as sa

from alembic import op

revision = "13_delivery"
down_revision = "12_add_avatars"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "message_delivery",
        sa.Column("version", sa.BigInteger(), primary_key=True),
        sa.Column(
            "chat_id",
            sa.Integer(),
            sa.ForeignKey("chats.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("message_id", sa.Integer(), unique=True, nullable=False),
        sa.Column("sender_id", sa.Integer()),
        sa.Column("client_id", sa.Uuid()),
        sa.UniqueConstraint(
            "chat_id", "sender_id", "client_id", name="uq_delivery_request"
        ),
    )
    op.create_index(
        "ix_delivery_chat_version", "message_delivery", ["chat_id", "version"]
    )


def downgrade() -> None:
    op.drop_table("message_delivery")
