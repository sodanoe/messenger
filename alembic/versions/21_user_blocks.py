"""Separate personal blocks from legacy accepted contact relationships."""
import sqlalchemy as sa
from alembic import op

revision = "21_user_blocks"
down_revision = "20_direct_visibility"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "user_blocks",
        sa.Column("blocker_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("blocked_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("blocker_id <> blocked_id", name="ck_user_block_not_self"),
    )
    op.create_index("ix_user_blocks_blocked_id", "user_blocks", ["blocked_id"])
    # Preserve the old status for rolling-upgrade compatibility. The new
    # table can also represent blocks of users with no contact at all.
    op.execute(
        """INSERT INTO user_blocks (blocker_id, blocked_id)
           SELECT user_id, contact_user_id FROM contacts
           WHERE status = 'blocked' AND user_id <> contact_user_id
           ON CONFLICT DO NOTHING"""
    )


def downgrade():
    connection = op.get_bind()
    missing = connection.scalar(sa.text(
        """SELECT EXISTS (
               SELECT 1 FROM user_blocks b
               WHERE NOT EXISTS (
                 SELECT 1 FROM contacts c
                 WHERE c.user_id=b.blocker_id AND c.contact_user_id=b.blocked_id
                   AND c.status='blocked'
               )
           )"""
    ))
    if missing:
        raise RuntimeError("Cannot downgrade: independent blocks would be lost")
    op.drop_index("ix_user_blocks_blocked_id", table_name="user_blocks")
    op.drop_table("user_blocks")
