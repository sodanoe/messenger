"""Personal offline password recovery codes."""
import sqlalchemy as sa
from alembic import op

revision = "38_personal_recovery"
down_revision = "37_recovery_notices"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "recovery_codes",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM recovery_codes)")):
        raise RuntimeError("Cannot downgrade: personal recovery codes would be lost")
    op.drop_table("recovery_codes")
