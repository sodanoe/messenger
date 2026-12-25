"""Reversible account deactivation without removing content or membership."""
import sqlalchemy as sa
from alembic import op

revision = "32_account_activation"
down_revision = "31_invite_management"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users",sa.Column("is_active",sa.Boolean(),nullable=False,server_default=sa.true()))
    op.add_column("users",sa.Column("deactivated_at",sa.DateTime(timezone=True),nullable=True))
    op.create_check_constraint("ck_user_activation_state","users","(is_active AND deactivated_at IS NULL) OR (NOT is_active AND deactivated_at IS NOT NULL)")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM users WHERE NOT is_active)")):
        raise RuntimeError("Cannot downgrade: disabled accounts would be reactivated")
    op.drop_constraint("ck_user_activation_state","users",type_="check")
    op.drop_column("users","deactivated_at")
    op.drop_column("users","is_active")
