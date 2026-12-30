import asyncio
import logging
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis_client import get_redis
from app.services.media_policy import max_upload_mb
from app.models.avatar import ChatAvatar, UserAvatar
from app.repositories.media_repo import MediaRepository
from app.repositories.avatar_repo import ChatAvatarRepo, UserAvatarRepo
from app.services.file_cleanup import commit_upload, enforce_media_quota, remove_files, reserve_upload
from app.services.image_processing import AnimationLimitError, GIF_LIMIT_DETAIL, IMAGE_EXECUTOR, process_image_sync, read_image

logger = logging.getLogger(__name__)

# Папка для аватарок — отдельно от обычных медиафайлов
AVATAR_DIR = Path(settings.MEDIA_DIR) / "avatars"

# Аватарки сжимаем сильнее — они маленькие, квадратные
AVATAR_MAX_SIZE = 512  # px
AVATAR_QUALITY = 85


class AvatarService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.user_repo = UserAvatarRepo(db)
        self.chat_repo = ChatAvatarRepo(db)

    async def upload_user_avatar(self, user_id: int, file: UploadFile) -> dict:
        return await self._upload(
            repo=self.user_repo,
            owner_id=user_id,
            file=file,
            subfolder="users",
        )

    async def upload_chat_avatar(self, chat_id: int, file: UploadFile) -> dict:
        return await self._upload(
            repo=self.chat_repo,
            owner_id=chat_id,
            file=file,
            subfolder="chats",
        )

    async def get_current_user_avatar(self, user_id: int) -> UserAvatar | None:
        return await self.user_repo.get_current(user_id)

    async def get_current_chat_avatar(self, chat_id: int) -> ChatAvatar | None:
        return await self.chat_repo.get_current(chat_id)

    async def get_user_avatar_history(self, user_id: int) -> list[UserAvatar]:
        return await self.user_repo.get_history(user_id)

    async def get_chat_avatar_history(self, chat_id: int) -> list[ChatAvatar]:
        return await self.chat_repo.get_history(chat_id)

    async def delete_user_avatar(self, avatar_id: int, user_id: int) -> None:
        """Удаляет аватарку если она принадлежит этому юзеру."""
        avatar = await self.user_repo.get_by_id(avatar_id)
        if avatar is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Avatar not found"
            )
        if avatar.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Not your avatar"
            )
        path = avatar.path
        await self.user_repo.delete(avatar_id)
        await self.db.commit()
        await remove_files([path])

    async def delete_chat_avatar(self, avatar_id: int, chat_id: int) -> None:
        """Удаляет аватарку чата (проверку прав делает роутер/сервис чата)."""
        avatar = await self.chat_repo.get_by_id(avatar_id)
        if avatar is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Avatar not found"
            )
        if avatar.chat_id != chat_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Wrong chat"
            )
        path = avatar.path
        await self.chat_repo.delete(avatar_id)
        await self.db.commit()
        await remove_files([path])

    # ------------------------------------------------------------------
    # internal
    # ------------------------------------------------------------------

    async def _upload(
        self,
        repo: UserAvatarRepo | ChatAvatarRepo,
        owner_id: int,
        file: UploadFile,
        subfolder: str,
    ) -> dict:
        content, mime_type = await read_image(file, await max_upload_mb(get_redis()))

        # Uses the same bounded image processor as regular uploads.
        try:
            loop = asyncio.get_running_loop()
            processed_content, ext = await loop.run_in_executor(
                IMAGE_EXECUTOR,
                process_image_sync,
                content,
                mime_type,
                AVATAR_MAX_SIZE,
                AVATAR_QUALITY,
            )
        except AnimationLimitError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, GIF_LIMIT_DETAIL) from None
        except Exception:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid image") from None

        # Сохраняем в avatars/users/<uuid>.jpg или avatars/chats/<uuid>.jpg
        target_dir = AVATAR_DIR / subfolder
        target_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{uuid.uuid4().hex}{ext}"
        file_path = target_dir / filename
        relative_path = f"/media/avatars/{subfolder}/{filename}"

        await reserve_upload(self.db, target_dir, len(processed_content))
        await enforce_media_quota(MediaRepository(self.db), len(processed_content), owner_id if subfolder == "users" else None)

        avatar = await repo.add(
            owner_id=owner_id,
            path=relative_path,
            original_name=(file.filename or "avatar")[:256],
            size=len(processed_content),
        )
        await commit_upload(self.db, file_path, processed_content)

        return {
            "id": avatar.id,
            "url": relative_path,
            "size": avatar.size,
        }
