from datetime import datetime, timezone

from sqlalchemy import and_, delete, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models.invite_code import InviteCode
from app.models.user import User


def status_predicate(filter_by: str, now: datetime):
    used = or_(InviteCode.used_by.is_not(None), InviteCode.used_at.is_not(None))
    unused = and_(InviteCode.used_by.is_(None), InviteCode.used_at.is_(None))
    revoked = and_(unused, InviteCode.revoked_at.is_not(None))
    expired = and_(unused, InviteCode.revoked_at.is_(None), InviteCode.expires_at <= now)
    if filter_by == "used":
        return used
    if filter_by == "revoked":
        return revoked
    if filter_by == "expired":
        return expired
    if filter_by == "inactive":
        return or_(used, revoked, expired)
    if filter_by == "active":
        return and_(unused, InviteCode.revoked_at.is_(None),
                    or_(InviteCode.expires_at.is_(None), InviteCode.expires_at > now))
    return true()


class InviteRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_unused(self, code: str) -> InviteCode | None:
        result = await self.db.execute(
            select(InviteCode)
            .where(
                InviteCode.code == code,
                InviteCode.used_by.is_(None),
                InviteCode.used_at.is_(None),
                InviteCode.revoked_at.is_(None),
            )
            .with_for_update()
        )
        invite = result.scalar_one_or_none()
        # Check the wall clock after taking the row lock, not the transaction
        # start time. A code can expire while waiting for another transaction.
        if invite and invite.expires_at is not None and invite.expires_at <= datetime.now(timezone.utc):
            return None
        return invite

    async def get_for_update(self,invite_id: int) -> InviteCode | None:
        return (await self.db.execute(select(InviteCode).where(InviteCode.id == invite_id).with_for_update())).scalar_one_or_none()

    async def list(self,filter_by: str,cursor: int | None,limit: int,now: datetime):
        creator = aliased(User)
        used = aliased(User)
        statement = (select(InviteCode,creator.username,used.username)
                     .join(creator,creator.id == InviteCode.created_by)
                     .outerjoin(used,used.id == InviteCode.used_by))
        statement = statement.where(status_predicate(filter_by, now))
        if cursor is not None:
            statement = statement.where(InviteCode.id < cursor)
        return (await self.db.execute(statement.order_by(InviteCode.id.desc()).limit(limit))).all()

    async def delete_inactive(self, filter_by: str, now: datetime) -> int:
        # Never construct a permissive DELETE from a caller-selected filter.
        if filter_by not in ("used", "expired", "revoked", "inactive"):
            raise ValueError("Unsafe invitation cleanup filter")
        result = await self.db.execute(delete(InviteCode).where(status_predicate(filter_by, now)))
        return result.rowcount

    async def create(self, code: str, created_by: int, expires_at: datetime) -> InviteCode:
        invite = InviteCode(code=code, created_by=created_by, expires_at=expires_at)
        self.db.add(invite)
        await self.db.flush()
        await self.db.refresh(invite)
        return invite

    async def mark_used(self, invite: InviteCode, user_id: int) -> None:
        invite.used_by = user_id
        invite.used_at = datetime.now(timezone.utc)
        await self.db.flush()
