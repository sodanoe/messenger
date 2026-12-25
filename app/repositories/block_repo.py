"""Shared privacy predicates; legacy blocked rows remain fail-closed."""
from sqlalchemy import delete, exists, or_, select, union
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contact import Contact, ContactStatus
from app.models.user_block import UserBlock


def block_from(first, second):
    explicit = UserBlock.__table__.alias("explicit_block")
    legacy = Contact.__table__.alias("legacy_block")
    return or_(
        exists(select(explicit.c.blocker_id).where(
            explicit.c.blocker_id == first, explicit.c.blocked_id == second,
        )),
        exists(select(legacy.c.id).where(
            legacy.c.user_id == first, legacy.c.contact_user_id == second,
            legacy.c.status == ContactStatus.blocked,
        )),
    )


def blocked_between(first, second):
    return or_(block_from(first, second), block_from(second, first))


class BlockRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def owned_ids(user_id: int):
        return union(
            select(UserBlock.blocked_id).where(UserBlock.blocker_id == user_id),
            select(Contact.contact_user_id).where(
                Contact.user_id == user_id, Contact.status == ContactStatus.blocked,
            ),
        )

    async def own_ids(self, user_id: int) -> set[int]:
        return set(await self.db.scalars(self.owned_ids(user_id)))

    async def any_between(self, first: int, second: int) -> bool:
        return bool(await self.db.scalar(select(blocked_between(first, second))))

    async def has_from(self, first: int, second: int) -> bool:
        return bool(await self.db.scalar(select(block_from(first, second))))

    async def add(self, blocker_id: int, blocked_id: int) -> bool:
        result = await self.db.execute(insert(UserBlock).values(
            blocker_id=blocker_id, blocked_id=blocked_id,
        ).on_conflict_do_nothing())
        return result.rowcount > 0

    async def remove(self, blocker_id: int, blocked_id: int) -> bool:
        result = await self.db.execute(delete(UserBlock).where(
            UserBlock.blocker_id == blocker_id, UserBlock.blocked_id == blocked_id,
        ))
        return result.rowcount > 0
