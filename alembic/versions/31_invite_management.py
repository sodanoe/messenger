"""Finite new invitations and explicit revocation; legacy expiry stays unknown."""
import sqlalchemy as sa
from alembic import op

revision = "31_invite_management"
down_revision = "30_notification_preferences"
branch_labels = None
depends_on = None


def upgrade():
    # Existing rows do not contain a creation date; do not fabricate one.
    op.add_column("invite_codes", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
    op.alter_column("invite_codes", "created_at", server_default=sa.func.now())
    op.add_column("invite_codes", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("invite_codes", sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint("ck_invite_expiry_after_created", "invite_codes", "expires_at IS NULL OR created_at IS NULL OR expires_at > created_at")
    op.create_check_constraint("ck_invite_revoked_unused", "invite_codes", "revoked_at IS NULL OR (used_at IS NULL AND used_by IS NULL)")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM invite_codes WHERE expires_at IS NOT NULL OR revoked_at IS NOT NULL)")):
        raise RuntimeError("Cannot downgrade: invitation expiry or revocation would be lost")
    op.drop_constraint("ck_invite_revoked_unused", "invite_codes", type_="check")
    op.drop_constraint("ck_invite_expiry_after_created", "invite_codes", type_="check")
    op.drop_column("invite_codes", "revoked_at")
    op.drop_column("invite_codes", "expires_at")
    op.drop_column("invite_codes", "created_at")
