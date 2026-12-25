"""Authenticated organization directory and legacy user search."""
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.avatar_repo import UserAvatarRepo
from app.repositories.user_repo import UserRepository


class UserDirectoryService:
    def __init__(self, db: AsyncSession):
        self.users = UserRepository(db)
        self.avatars = UserAvatarRepo(db)

    async def _render(self, rows) -> list[dict]:
        paths = await self.avatars.latest_paths([row.id for row in rows])
        return [
            {"id": row.id, "username": row.username, "avatar_url": paths.get(row.id), **({"is_bot": True} if row.is_bot else {})}
            for row in rows
        ]

    async def search(self, me: int, q: str) -> list[dict]:
        return await self._render(await self.users.directory(me, q, None, 50))

    async def list(self, me: int, q: str, cursor: str | None, limit: int) -> dict:
        rows = await self.users.directory(me, q, cursor, limit + 1)
        return {
            "users": await self._render(rows[:limit]),
            "next_cursor": rows[limit - 1].username if len(rows) > limit else None,
        }
