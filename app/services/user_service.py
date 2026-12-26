from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.channel import Channel
from app.models.media_file import MediaFile
from app.models.user import User
from app.repositories.avatar_repo import UserAvatarRepo
from app.repositories.media_blob_repo import MediaBlobRepository
from app.repositories.chat.delivery_repo import DeliveryRepo
from app.repositories.chat.member_repo import MemberRepo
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

        delivery = DeliveryRepo(self.db)
        # Conversation changes all lock the chat first. Lock all affected
        # chats in sorted order before the user row; then detect memberships
        # created while acquiring the locks rather than risking an orphan.
        locked = await delivery.account_chat_ids(user_id, lock=True)
        if await self.db.scalar(select(User.id).where(User.id == user_id).with_for_update()) is None:
            return
        if not (await delivery.account_chat_ids(user_id)) <= locked:
            raise HTTPException(409, "Членство изменилось. Повторите удаление аккаунта.")
        owns_channel = select(Channel.chat_id).where(Channel.owner_id == user_id).limit(1)
        if await self.db.scalar(owns_channel) is not None:
            raise HTTPException(409, "Transfer ownership or delete your channels before deleting account")
        if await MemberRepo(self.db).last_admin_group(user_id) is not None:
            raise HTTPException(409, "Назначьте другого администратора или удалите свои группы перед удалением аккаунта")

        # Собираем пути медиафайлов
        result = await self.db.execute(
            select(MediaFile).where(MediaFile.uploader_id == user_id)
        )
        user_files = result.scalars().all()
        media_paths = [mf.path for mf in user_files if mf.blob_id is None]
        blobs = MediaBlobRepository(self.db)
        blob_ids = set(await blobs.owner_ids(user_id))
        blob_ids.update(mf.blob_id for mf in user_files if mf.blob_id is not None)

        # Собираем пути аватарок
        avatars = await self.avatars.get_history(user_id)
        avatar_paths = [a.path for a in avatars]

        # Удаляем юзера из БД — CASCADE чистит всё связанное
        user = await self.users.get_by_id(user_id)
        if user:
            from app.core.redis_client import get_redis
            from app.services.token_service import revoke_all

            await revoke_all(get_redis(), user_id)
            await delivery.account_removed(user_id)
            await self.db.delete(user)
            try:
                await self.db.flush()
                media_paths.extend(await blobs.collect_unused(list(blob_ids)))
                await self.db.commit()
            except IntegrityError:
                await self.db.rollback()
                if await self.db.scalar(owns_channel) is not None:
                    raise HTTPException(409, "Transfer ownership or delete your channels before deleting account") from None
                raise
            await get_redis().delete(f"profile:status:{user_id}")

        await remove_files(media_paths + avatar_paths)
