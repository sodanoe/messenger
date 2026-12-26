"""Private daily quiet hours in an explicit IANA time zone."""
import sqlalchemy as sa
from alembic import op

revision = "41_scheduled_dnd"
down_revision = "40_temporary_dnd"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("users", sa.Column("dnd_schedule_start", sa.SmallInteger(), nullable=True))
    op.add_column("users", sa.Column("dnd_schedule_end", sa.SmallInteger(), nullable=True))
    op.add_column("users", sa.Column("dnd_schedule_timezone", sa.String(64), nullable=True))
    op.create_check_constraint(
        "ck_user_dnd_schedule", "users",
        "(dnd_schedule_start IS NULL AND dnd_schedule_end IS NULL AND dnd_schedule_timezone IS NULL) OR "
        "(dnd_schedule_start IS NOT NULL AND dnd_schedule_end IS NOT NULL AND dnd_schedule_timezone IS NOT NULL "
        "AND dnd_schedule_start BETWEEN 0 AND 1439 AND dnd_schedule_end BETWEEN 0 AND 1439 "
        "AND dnd_schedule_start <> dnd_schedule_end AND length(dnd_schedule_timezone) > 0)",
    )

def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM users WHERE dnd_schedule_start IS NOT NULL)")):
        raise RuntimeError("Cannot downgrade: configured Do Not Disturb schedules would be lost")
    op.drop_constraint("ck_user_dnd_schedule", "users", type_="check")
    op.drop_column("users", "dnd_schedule_timezone")
    op.drop_column("users", "dnd_schedule_end")
    op.drop_column("users", "dnd_schedule_start")
