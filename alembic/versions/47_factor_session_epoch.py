"""Durable MFA session revocation, including Redis rollback."""
import sqlalchemy as sa
from alembic import op

revision = "47_factor_session_epoch"
down_revision = "46_totp_management"
branch_labels = None
depends_on = None


def upgrade():
    # Pending proofs are ephemeral, never active credentials. Any unsupported
    # phase-2 recovery proof lacked the parent association, so invalidate it.
    op.execute("DELETE FROM totp_pending")
    op.add_column("totp_pending", sa.Column("parent_login_digest", sa.String(64), nullable=True))
    op.create_unique_constraint("uq_totp_pending_parent_login_digest", "totp_pending", ["parent_login_digest"])
    op.create_check_constraint("ck_totp_pending_parent", "totp_pending", "(purpose = 'recovery') = (parent_login_digest IS NOT NULL)")
    op.add_column("users", sa.Column("factor_session_epoch", sa.BigInteger(), nullable=False, server_default="0"))
    op.create_check_constraint("ck_user_factor_session_epoch", "users", "factor_session_epoch >= 0")
    # Defensive migration if any factor existed before the first supported rollout.
    op.execute("""UPDATE users SET factor_session_epoch=1
        WHERE EXISTS (SELECT 1 FROM user_totp WHERE user_id=users.id)
           OR EXISTS (SELECT 1 FROM totp_audit WHERE user_id=users.id)""")


def downgrade():
    op.execute("LOCK TABLE users IN ACCESS EXCLUSIVE MODE")
    op.execute("LOCK TABLE user_totp IN ACCESS EXCLUSIVE MODE")
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM user_totp) OR EXISTS (SELECT 1 FROM users WHERE factor_session_epoch <> 0) THEN
        RAISE EXCEPTION 'Downgrade would discard durable factor session revocation';
      END IF;
    END $$;""")
    op.execute("DELETE FROM totp_pending")
    op.drop_constraint("ck_totp_pending_parent", "totp_pending", type_="check")
    op.drop_constraint("uq_totp_pending_parent_login_digest", "totp_pending", type_="unique")
    op.drop_column("totp_pending", "parent_login_digest")
    op.drop_constraint("ck_user_factor_session_epoch", "users", type_="check")
    op.drop_column("users", "factor_session_epoch")
