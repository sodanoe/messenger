"""Delegated server administrators; the configured primary administrator remains protected."""
import sqlalchemy as sa
from alembic import op

revision = "33_server_roles"
down_revision = "32_account_activation"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users",sa.Column("is_admin",sa.Boolean(),nullable=False,server_default=sa.false()))
    op.create_check_constraint("ck_delegated_admin_active","users","NOT is_admin OR is_active")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM users WHERE is_admin)")):
        raise RuntimeError("Cannot downgrade: delegated administrator roles would be lost")
    op.drop_constraint("ck_delegated_admin_active","users",type_="check")
    op.drop_column("users","is_admin")
