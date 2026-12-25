from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.channel import Channel
from app.models.media_file import MediaFile
from app.repositories.avatar_repo import UserAvatarRepo
from app.repositories.chat.delivery_repo import DeliveryRepo
from app.repositories.user_repo import UserRepository
from app.services.file_cleanup import remove_files


class UserService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.users = UserRepository(db)
        self.avatars = UserAvatarRepo(db)

    async def delete_account(self, user_id: int) -> None:
        """
        Удаляет аккаунт пользователя.
        CASCADE автоматически удаляет:
          contacts (оба направления), messages, chat members,
          invite_codes (used_by).
        Удаляем файлы только после подтверждения транзакции.
        """

        owns_channel = select(Channel.chat_id).where(Channel.owner_id == user_id).limit(1)
        if await self.db.scalar(owns_channel) is not None:
            raise HTTPException(409, "Transfer ownership or delete your channels before deleting account")

        # Собираем пути медиафайлов
        result = await self.db.execute(
            select(MediaFile).where(MediaFile.uploader_id == user_id)
        )
        user_files = result.scalars().all()
        media_paths = [mf.path for mf in user_files]

        # Собираем пути аватарок
        avatars = await self.avatars.get_history(user_id)
        avatar_paths = [a.path for a in avatars]

        # Удаляем юзера из БД — CASCADE чистит всё связанное
        user = await self.users.get_by_id(user_id)
        if user:
            from app.core.redis_client import get_redis
            from app.services.token_service import revoke_all

            await revoke_all(get_redis(), user_id)
            await DeliveryRepo(self.db).account_removed(user_id)
            await self.db.delete(user)
            try:
                await self.db.commit()
            except IntegrityError:
                await self.db.rollback()
                if await self.db.scalar(owns_channel) is not None:
                    raise HTTPException(409, "Transfer ownership or delete your channels before deleting account") from None
                raise
            await get_redis().delete(f"profile:status:{user_id}")

        await remove_files(media_paths + avatar_paths)
