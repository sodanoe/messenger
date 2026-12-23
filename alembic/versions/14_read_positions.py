"""Persist read positions independently of Redis and message retention."""

import sqlalchemy as sa

from alembic import op

revision = "14_read_positions"
down_revision = "13_delivery"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "chat_members", sa.Column("last_read_message_id", sa.Integer(), nullable=True)
    )


def downgrade():
    op.drop_column("chat_members", "last_read_message_id")
