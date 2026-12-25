from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.repositories.block_repo import blocked_between


class UserRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, user_id: int) -> User | None:
        result = await self.db.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()

    async def get_by_username(self, username: str) -> User | None:
        result = await self.db.execute(select(User).where(User.username == username))
        return result.scalar_one_or_none()

    async def get_by_ids(self, user_ids: list[int]) -> list[User]:
        if not user_ids:
            return []
        result = await self.db.execute(select(User).where(User.id.in_(user_ids)))
        return list(result.scalars().all())

    async def active_ids(self, user_ids: list[int], *, lock: bool = False) -> set[int]:
        if not user_ids:
            return set()
        query = select(User.id).where(User.id.in_(user_ids),User.is_active.is_(True)).order_by(User.id)
        if lock:
            query = query.with_for_update(read=True)
        return set(await self.db.scalars(query))

    async def directory(self, me: int, q: str, cursor: str | None, limit: int):
        # Both directions of a block are excluded without materializing a
        # growing list of user IDs in Python or exposing private profile data.
        blocked = blocked_between(me, User.id)
        query = select(User.id, User.username, User.is_bot).where(User.id != me, User.is_active.is_(True), ~blocked)
        if q:
            query = query.where(User.username.icontains(q, autoescape=True))
        if cursor is not None:
            query = query.where(User.username > cursor)
        rows = await self.db.execute(query.order_by(User.username).limit(limit))
        return rows.all()

    async def create(self, username: str, password_hash: str) -> User:
        user = User(username=username, password_hash=password_hash)
        self.db.add(user)
        await self.db.flush()
        await self.db.refresh(user)
        return user
