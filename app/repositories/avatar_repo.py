from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.avatar import ChatAvatar, UserAvatar


class BaseAvatarRepo:
    """
    Базовый репозиторий для аватарок.
    Наследники определяют model и owner_field — вся логика здесь.
    """

    model: type
    owner_field: str

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(self, owner_id: int, path: str, original_name: str, size: int):
        avatar = self.model(
            **{self.owner_field: owner_id},
            path=path,
            original_name=original_name,
            size=size,
        )
        self.db.add(avatar)
        await self.db.flush()
        await self.db.refresh(avatar)
        return avatar

    async def latest_paths(self, ids: list[int]) -> dict[int, str]:
        if not ids:
            return {}
        owner = getattr(self.model, self.owner_field)
        latest = (
            select(self.model.path)
            .where(owner.in_(ids))
            .order_by(owner, self.model.created_at.desc(), self.model.id.desc())
        )
        # В PostgreSQL DISTINCT ON сохраняет первую строку каждой группы.
        rows = await self.db.execute(latest.add_columns(owner).distinct(owner))
        return {key: path for path, key in rows}

    async def get_current(self, owner_id: int):
        """Последняя аватарка по created_at."""
        result = await self.db.execute(
            select(self.model)
            .where(getattr(self.model, self.owner_field) == owner_id)
            .order_by(self.model.created_at.desc(), self.model.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_history(self, owner_id: int) -> list:
        """Все аватарки, от новых к старым."""
        result = await self.db.execute(
            select(self.model)
            .where(getattr(self.model, self.owner_field) == owner_id)
            .order_by(self.model.created_at.desc(), self.model.id.desc())
        )
        return list(result.scalars().all())

    async def get_by_id(self, avatar_id: int):
        result = await self.db.execute(
            select(self.model).where(self.model.id == avatar_id)
        )
        return result.scalar_one_or_none()

    async def delete(self, avatar_id: int) -> None:
        await self.db.execute(delete(self.model).where(self.model.id == avatar_id))


class UserAvatarRepo(BaseAvatarRepo):
    model = UserAvatar
    owner_field = "user_id"


class ChatAvatarRepo(BaseAvatarRepo):
    model = ChatAvatar
    owner_field = "chat_id"
